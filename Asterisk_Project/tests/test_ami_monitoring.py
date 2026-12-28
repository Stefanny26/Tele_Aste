import asyncio
from datetime import datetime
import unittest

from services.ami_client import AMIError
from services.ami_event_processor import AMIEventProcessor
from services.ari_client import ARIClient
from services.ari_event_processor import ARIEventProcessor
from services.call_state_manager import CallStateManager
from services.endpoint_monitor import EndpointMonitor


class FakeCallHistoryRepository:
    def __init__(self):
        self.saved_calls = []

    async def save_call(self, call):
        self.saved_calls.append(call)


class FakeARIClient(ARIClient):
    def __init__(self):
        pass

    async def wait_connected(self, timeout=10):
        return None

    async def next_event(self, timeout=None):
        return {}


class AMIMonitoringTests(unittest.TestCase):
    def test_registration_and_call_events_are_published_to_subscribers(self):
        manager = CallStateManager()
        processor = AMIEventProcessor(
            ami=None,
            call_manager=manager,
            call_history_repository=FakeCallHistoryRepository(),
        )
        subscriber = processor.subscribe()

        processor._process_event({"Event": "ContactStatus"})
        processor._process_event({"Event": "DialBegin"})

        self.assertEqual(
            subscriber.get_nowait(),
            {"type": "registration", "event": "ContactStatus"},
        )
        self.assertEqual(
            subscriber.get_nowait(),
            {"type": "call", "event": "DialBegin"},
        )

    def test_ari_events_are_published_as_frontend_event_types(self):
        processor = ARIEventProcessor(ari=FakeARIClient())
        subscriber = processor.subscribe()

        processor._publish_event(
            {
                "type": "ChannelStateChange",
                "channel": {"id": "channel-1", "state": "Up"},
            },
        )
        processor._publish_event(
            {
                "type": "ChannelEnteredBridge",
                "bridge": {"id": "bridge-1"},
            },
        )
        processor._publish_event(
            {
                "type": "EndpointStateChange",
                "endpoint": {"resource": "100", "state": "online"},
            },
        )

        self.assertEqual(subscriber.get_nowait()["type"], "ari_call")
        self.assertEqual(subscriber.get_nowait()["type"], "ari_bridge")
        self.assertEqual(subscriber.get_nowait()["type"], "ari_endpoint")
        self.assertTrue(subscriber.empty())

    def test_snapshot_sync_restores_active_channels_and_closes_stale_calls(self):
        manager = CallStateManager()
        manager.sync_active_channels(
            [
                {
                    "Uniqueid": "call-1.1",
                    "Linkedid": "call-1",
                    "Channel": "PJSIP/100-abcd",
                    "ChannelStateDesc": "Up",
                    "CallerIDNum": "100",
                    "ConnectedLineNum": "200",
                    "Exten": "200",
                    "Duration": "00:00:05",
                },
                {
                    "Uniqueid": "call-1.2",
                    "Linkedid": "call-1",
                    "Channel": "PJSIP/200-ef01",
                    "ChannelStateDesc": "Up",
                    "CallerIDNum": "100",
                    "ConnectedLineNum": "200",
                    "Exten": "200",
                },
            ],
        )

        active_call = manager.get_active_calls()[0]
        self.assertEqual(active_call["status"], "answered")
        self.assertEqual(active_call["channel_count"], 2)
        self.assertGreaterEqual(active_call["duration_seconds"], 5)

        manager.sync_active_channels([])

        self.assertEqual(manager.get_active_calls(), [])
        history_call = manager.get_history()[0]
        self.assertEqual(history_call["channels"], [
            "PJSIP/100-abcd",
            "PJSIP/200-ef01",
        ])
        self.assertIsNotNone(datetime.fromisoformat(history_call["started_at"]).tzinfo)


class EndpointMonitorTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_registered_contacts_is_an_empty_snapshot_result(self):
        class FakeAMI:
            connected = True

            async def send_action(
                self,
                action,
                complete_event=None,
                timeout=10,
            ):
                if action["Action"] == "PJSIPShowEndpoints":
                    return [
                        {"Response": "Success"},
                        {"Event": "EndpointList", "ObjectName": "100"},
                        {"Event": "EndpointListComplete"},
                    ]
                if action["Action"] == "PJSIPShowContacts":
                    raise AMIError("No Contacts found")
                if action["Action"] == "CoreShowChannels":
                    return [
                        {"Response": "Success"},
                        {"Event": "CoreShowChannelsComplete"},
                    ]
                raise AssertionError(f"Unexpected AMI action: {action}")

        snapshot = await EndpointMonitor(FakeAMI()).get_snapshot()

        self.assertTrue(snapshot["ami_connected"])
        self.assertEqual(snapshot["contacts"], [])
        self.assertEqual(
            snapshot["endpoints"],
            [{"Event": "EndpointList", "ObjectName": "100"}],
        )
        self.assertEqual(snapshot["channels"], [])


class CallHistoryPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_completed_call_is_written_to_history_repository(self):
        repository = FakeCallHistoryRepository()
        processor = AMIEventProcessor(
            ami=None,
            call_manager=CallStateManager(),
            call_history_repository=repository,
        )
        history_task = asyncio.create_task(processor._persist_call_history())

        processor._process_event(
            {
                "Event": "Newchannel",
                "Uniqueid": "call-1",
                "Linkedid": "call-1",
                "Channel": "PJSIP/0002K0002-abcd",
                "CallerIDNum": "0002K0002",
                "Exten": "0001K9903",
            },
        )
        processor._process_event(
            {
                "Event": "Hangup",
                "Uniqueid": "call-1",
                "Cause": "16",
            },
        )
        await asyncio.wait_for(processor._history_queue.join(), timeout=1)

        history_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await history_task

        self.assertEqual(len(repository.saved_calls), 1)
        self.assertEqual(repository.saved_calls[0]["caller"], "0002K0002")
        self.assertEqual(repository.saved_calls[0]["destination"], "0001K9903")
        self.assertEqual(repository.saved_calls[0]["duration"], "00:00:00")


    async def test_dial_begin_uses_full_destination_endpoint_identity(self):
        repository = FakeCallHistoryRepository()
        processor = AMIEventProcessor(
            ami=None,
            call_manager=CallStateManager(),
            call_history_repository=repository,
        )
        history_task = asyncio.create_task(processor._persist_call_history())

        # Canal de origen.
        processor._process_event({
            "Event": "Newchannel",
            "Uniqueid": "1798477833.3",
            "Linkedid": "1798477833.3",
            "Channel": "PJSIP/0001K9904-00000003",
            "CallerIDNum": "0001K9904",
            "Exten": "s",
        })

        # Primer DialBegin: todavía corresponde al canal de origen.
        processor._process_event({
            "Event": "DialBegin",
            "Linkedid": "1798477833.3",
            "DestChannel": "PJSIP/0001K9904-00000003",
            "DestUniqueid": "1798477833.3",
            "DestCallerIDNum": "0001K9904",
            "DialString": "0001K9904",
        })

        # Canal destino: Asterisk inicialmente informa el alias 9905.
        processor._process_event({
            "Event": "Newchannel",
            "Uniqueid": "1798477843.4",
            "Linkedid": "1798477833.3",
            "Channel": "PJSIP/0001K9905-00000004",
            "CallerIDNum": "9905",
            "Exten": "9905",
        })

        # Segundo DialBegin: contiene la identidad completa del destino.
        processor._process_event({
            "Event": "DialBegin",
            "Linkedid": "1798477833.3",
            "Uniqueid": "1798477833.3",
            "Channel": "PJSIP/0001K9904-00000003",
            "CallerIDNum": "0001K9904",
            "DestChannel": "PJSIP/0001K9905-00000004",
            "DestUniqueid": "1798477843.4",
            "DestCallerIDNum": "9905",
            "DestExten": "9905",
            "DialString": "0001K9905",
        })

        # Cierre de ambos canales.
        processor._process_event({
            "Event": "Hangup",
            "Uniqueid": "1798477833.3",
            "Cause": "16",
        })
        processor._process_event({
            "Event": "Hangup",
            "Uniqueid": "1798477843.4",
            "Cause": "16",
        })

        await asyncio.wait_for(processor._history_queue.join(), timeout=1)

        history_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await history_task

        self.assertEqual(len(repository.saved_calls), 1)
        saved_call = repository.saved_calls[0]
        self.assertEqual(saved_call["caller"], "0001K9904")
        self.assertEqual(saved_call["destination"], "0001K9905")


if __name__ == "__main__":
    unittest.main()
