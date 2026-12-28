import asyncio
from types import SimpleNamespace
import unittest

from routers.endpoints.apis import stream_ami_events


class FakeEventProcessor:
    def __init__(self, notification):
        self.queue = asyncio.Queue()
        self.queue.put_nowait(notification)
        self.unsubscribed = False

    def subscribe(self):
        return self.queue

    def unsubscribe(self, queue):
        self.unsubscribed = queue is self.queue


class FakeRequest:
    def __init__(self, ami_processor, ari_processor):
        self.app = SimpleNamespace(
            state=SimpleNamespace(
                ami_event_processor=ami_processor,
                ari_event_processor=ari_processor,
            ),
        )

    async def is_disconnected(self):
        return False


class EventStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_sse_stream_merges_ami_and_ari_and_unsubscribes(self):
        ami_processor = FakeEventProcessor(
            {"type": "call", "event": "Hangup"},
        )
        ari_processor = FakeEventProcessor(
            {"type": "ari_bridge", "event": {"type": "BridgeCreated"}},
        )
        response = await stream_ami_events(
            FakeRequest(ami_processor, ari_processor),
        )
        stream = response.body_iterator

        self.assertIn("event: ready", await anext(stream))
        messages = {
            await anext(stream),
            await anext(stream),
        }
        await stream.aclose()

        self.assertTrue(any("event: call" in message for message in messages))
        self.assertTrue(
            any("event: ari_bridge" in message for message in messages)
        )
        self.assertTrue(ami_processor.unsubscribed)
        self.assertTrue(ari_processor.unsubscribed)


if __name__ == "__main__":
    unittest.main()
