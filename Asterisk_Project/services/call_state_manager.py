
from datetime import datetime, timezone
import time
from typing import Any


class CallStateManager:
    """
    Mantiene el estado de llamadas a partir de eventos AMI.

    No ejecuta acciones sobre Asterisk ni modifica PostgreSQL.
    Las llamadas se agrupan por Linkedid y los canales por Uniqueid.
    """

    def __init__(self, history_limit: int = 100):
        self.calls: dict[str, dict[str, Any]] = {}
        self.channels: dict[str, dict[str, Any]] = {}
        self.bridges: dict[str, set[str]] = {}
        self.history: list[dict[str, Any]] = []
        self.history_limit = history_limit

    def process_event(self, event: dict[str, Any]) -> dict[str, Any] | None:
        event_name = event.get("Event")

        handlers = {
            "Newchannel": self._new_channel,
            "Newstate": self._new_state,
            "DialBegin": self._dial_begin,
            "DialEnd": self._dial_end,
            "BridgeCreate": self._bridge_create,
            "BridgeEnter": self._bridge_enter,
            "BridgeLeave": self._bridge_leave,
            "BridgeDestroy": self._bridge_destroy,
            "Hangup": self._hangup,
        }

        handler = handlers.get(event_name)

        if handler:
            completed_call = handler(event)
            if isinstance(completed_call, dict):
                return completed_call

        return None

    def sync_active_channels(
        self,
        active_channels: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        completed_calls = []
        active_uniqueids = {
            channel.get("Uniqueid")
            for channel in active_channels
            if channel.get("Uniqueid") and channel.get("Channel")
        }

        for uniqueid in set(self.channels) - active_uniqueids:
            completed_call = self._hangup({"Uniqueid": uniqueid})
            if completed_call:
                completed_calls.append(completed_call)

        for channel in active_channels:
            if not channel.get("Uniqueid") or not channel.get("Channel"):
                continue

            event = {
                "Uniqueid": channel.get("Uniqueid"),
                "Linkedid": channel.get("Linkedid"),
                "Channel": channel.get("Channel"),
                "ChannelStateDesc": channel.get("ChannelStateDesc"),
                "CallerIDNum": channel.get("CallerIDNum"),
                "ConnectedLineNum": channel.get("ConnectedLineNum"),
                "Exten": channel.get("Exten"),
            }
            self._new_channel(event)
            self._new_state(event)

            duration_parts = channel.get("Duration", "").split(":")
            if len(duration_parts) == 3 and all(
                part.isdigit() for part in duration_parts
            ):
                hours, minutes, seconds = map(int, duration_parts)
                elapsed = hours * 3600 + minutes * 60 + seconds
                call_id = channel.get("Linkedid") or channel.get("Uniqueid")
                call = self.calls.get(call_id)
                if call:
                    call["started_at"] = min(
                        call["started_at"],
                        time.monotonic() - elapsed,
                    )
                    call["started_at_epoch"] = min(
                        call["started_at_epoch"],
                        time.time() - elapsed,
                    )

        return completed_calls

    def _get_call(
        self,
        linkedid: str | None,
        uniqueid: str | None = None,
    ) -> dict[str, Any] | None:
        call_id = linkedid or uniqueid

        if not call_id:
            return None

        if call_id not in self.calls:
            now = time.monotonic()

            self.calls[call_id] = {
                "linkedid": call_id,
                "caller": None,
                "destination": None,
                "status": "ringing",
                "started_at": now,
                "started_at_epoch": time.time(),
                "answered_at": None,
                "ended_at": None,
                "bridge_ids": set(),
                "channels": set(),
                "channel_names": set(),
                "dial_status": None,
                "hangup_cause": None,
                "hangup_cause_txt": None,
            }

        return self.calls[call_id]

    def _new_channel(self, event: dict[str, Any]) -> None:
        uniqueid = event.get("Uniqueid")
        channel_name = event.get("Channel")

        if not uniqueid or not channel_name:
            return

        linkedid = event.get("Linkedid") or uniqueid
        call = self._get_call(linkedid, uniqueid)

        if call is None:
            return

        self.channels[uniqueid] = {
            "uniqueid": uniqueid,
            "linkedid": linkedid,
            "channel": channel_name,
            "state": event.get("ChannelStateDesc", "Unknown"),
            "caller": event.get("CallerIDNum"),
            "connected_line": event.get("ConnectedLineNum"),
            "bridge_id": None,
        }

        call["channels"].add(uniqueid)
        call["channel_names"].add(channel_name)

        if not call["caller"] and event.get("CallerIDNum"):
            call["caller"] = event.get("CallerIDNum")

        exten = event.get("Exten")
        if exten not in (None, "", "s") and not call["destination"]:
            call["destination"] = exten

    def _new_state(self, event: dict[str, Any]) -> None:
        uniqueid = event.get("Uniqueid")
        channel = self.channels.get(uniqueid)

        if not channel:
            return

        state = event.get("ChannelStateDesc", "Unknown")
        channel["state"] = state

        call = self.calls.get(channel["linkedid"])

        if not call:
            return

        if state.lower() == "up":
            self._mark_answered(call)

    @staticmethod
    def _endpoint_from_channel(channel_name: str | None) -> str | None:
        if not channel_name or "/" not in channel_name:
            return None

        technology, resource = channel_name.split("/", 1)

        if technology.upper() != "PJSIP" or not resource:
            return None

        endpoint, separator, _uniqueid = resource.rpartition("-")

        return endpoint if separator and endpoint else resource

    def _dial_begin(self, event: dict[str, Any]) -> None:
        linkedid = event.get("Linkedid")
        uniqueid = event.get("Uniqueid")
        call = self._get_call(linkedid, uniqueid)

        if not call:
            return

        call["caller"] = event.get("CallerIDNum") or call["caller"]

        source_channel = event.get("Channel")
        dest_channel = event.get("DestChannel")
        dest_uniqueid = event.get("DestUniqueid")

        source_endpoint = self._endpoint_from_channel(source_channel)
        dest_endpoint = self._endpoint_from_channel(dest_channel)
        dial_string = str(event.get("DialString") or "").strip()

        same_channel = (
            bool(uniqueid and dest_uniqueid and uniqueid == dest_uniqueid)
            or bool(source_channel and dest_channel and source_channel == dest_channel)
        )

        source_identity = source_endpoint or dial_string

        if not same_channel:
            if dest_endpoint and dest_endpoint != source_identity:
                call["destination"] = dest_endpoint
            elif (
                dial_string
                and dial_string != source_identity
                and dial_string != "s"
            ):
                call["destination"] = dial_string

        self._register_dial_channel(
            call,
            uniqueid,
            source_channel,
            event.get("ChannelStateDesc"),
        )

        self._register_dial_channel(
            call,
            dest_uniqueid,
            dest_channel,
            event.get("DestChannelStateDesc"),
        )

    def _register_dial_channel(
        self,
        call: dict[str, Any],
        uniqueid: str | None,
        channel_name: str | None,
        state: str | None,
    ) -> None:
        if not uniqueid or not channel_name:
            return

        channel = self.channels.get(uniqueid)

        if channel is None:
            channel = {
                "uniqueid": uniqueid,
                "linkedid": call["linkedid"],
                "channel": channel_name,
                "state": state or "Unknown",
                "caller": None,
                "connected_line": None,
                "bridge_id": None,
            }
            self.channels[uniqueid] = channel

        call["channels"].add(uniqueid)
        call["channel_names"].add(channel_name)

    def _dial_end(self, event: dict[str, Any]) -> None:
        linkedid = event.get("Linkedid")
        call = self.calls.get(linkedid)

        if not call:
            return

        dial_status = event.get("DialStatus")
        call["dial_status"] = dial_status

        if dial_status == "ANSWER":
            self._mark_answered(call)

    def _mark_answered(self, call: dict[str, Any]) -> None:
        if call["status"] != "answered":
            call["status"] = "answered"
            call["answered_at"] = time.monotonic()

    def _bridge_create(self, event: dict[str, Any]) -> None:
        bridge_id = event.get("BridgeUniqueid")

        if bridge_id:
            self.bridges.setdefault(bridge_id, set())

    def _bridge_enter(self, event: dict[str, Any]) -> None:
        bridge_id = event.get("BridgeUniqueid")
        uniqueid = event.get("Uniqueid")

        if not bridge_id or not uniqueid:
            return

        self.bridges.setdefault(bridge_id, set()).add(uniqueid)

        channel = self.channels.get(uniqueid)

        if not channel:
            return

        channel["bridge_id"] = bridge_id

        call = self.calls.get(channel["linkedid"])

        if call:
            call["bridge_ids"].add(bridge_id)
            self._mark_answered(call)

    def _bridge_leave(self, event: dict[str, Any]) -> None:
        bridge_id = event.get("BridgeUniqueid")
        uniqueid = event.get("Uniqueid")

        if bridge_id:
            self.bridges.get(bridge_id, set()).discard(uniqueid)

        channel = self.channels.get(uniqueid)

        if channel and channel.get("bridge_id") == bridge_id:
            channel["bridge_id"] = None

    def _bridge_destroy(self, event: dict[str, Any]) -> None:
        bridge_id = event.get("BridgeUniqueid")

        if not bridge_id:
            return

        self.bridges.pop(bridge_id, None)

        for channel in self.channels.values():
            if channel.get("bridge_id") == bridge_id:
                channel["bridge_id"] = None

    def _hangup(self, event: dict[str, Any]) -> dict[str, Any] | None:
        uniqueid = event.get("Uniqueid")
        channel = self.channels.pop(uniqueid, None)

        if not channel:
            return None

        call = self.calls.get(channel["linkedid"])

        if not call:
            return None

        call["channels"].discard(uniqueid)

        call["hangup_cause"] = event.get("Cause")
        call["hangup_cause_txt"] = event.get("Cause-txt")

        for bridge_id in list(call["bridge_ids"]):
            self.bridges.get(bridge_id, set()).discard(uniqueid)

        if call["channels"]:
            return None

        call["status"] = "ended"
        call["ended_at"] = time.monotonic()

        completed_call = self._serialize_call(call)
        self.history.append(completed_call)

        if len(self.history) > self.history_limit:
            self.history = self.history[-self.history_limit:]

        self.calls.pop(channel["linkedid"], None)
        return completed_call

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)

        return f"{hours:02}:{minutes:02}:{seconds:02}"

    def _serialize_call(
        self,
        call: dict[str, Any],
    ) -> dict[str, Any]:
        now = time.monotonic()
        start = call["started_at"]
        end = call["ended_at"] or now

        answered_at = call["answered_at"]

        bridge_ids = sorted(call["bridge_ids"])

        return {
            "linkedid": call["linkedid"],
            "caller": call["caller"],
            "destination": call["destination"],
            "started_at": datetime.fromtimestamp(
                call["started_at_epoch"],
                tz=timezone.utc,
            ).isoformat(timespec="seconds"),
            "status": call["status"],
            "duration": self._format_duration(end - start),
            "duration_seconds": round(end - start, 2),
            "talk_duration": (
                self._format_duration(end - answered_at)
                if answered_at is not None
                else "00:00:00"
            ),
            "bridge_ids": bridge_ids,
            "bridge_id": bridge_ids[0] if len(bridge_ids) == 1 else None,
            "channels": sorted(call["channel_names"]),
            "channel_count": len(call["channel_names"]),
            "dial_status": call["dial_status"],
            "hangup_cause": call["hangup_cause"],
            "hangup_cause_txt": call["hangup_cause_txt"],
        }

    def get_active_calls(self) -> list[dict[str, Any]]:
        active_calls = []
        for call in self.calls.values():
            serialized = self._serialize_call(call)
            channels = sorted(
                self.channels[uniqueid]["channel"]
                for uniqueid in call["channels"]
                if uniqueid in self.channels
            )
            serialized["channels"] = channels
            serialized["channel_count"] = len(channels)
            active_calls.append(serialized)
        return active_calls

    def get_history(self) -> list[dict[str, Any]]:
        return list(reversed(self.history))
