
import logging
from typing import Any

from services.ami_client import AMIClient, AMIError

logger = logging.getLogger(__name__)


class EndpointMonitor:
    """
    Obtiene información de monitoreo desde Asterisk AMI.

    No modifica configuraciones ni ejecuta operaciones de control.
    """

    def __init__(self, ami: AMIClient):
        self.ami = ami

    async def get_snapshot(self) -> dict[str, Any]:
        """
        Obtiene una fotografía del estado de Asterisk:
        endpoints PJSIP, contactos SIP, canales activos
        y llamadas lógicas agrupadas.
        """

        if not self.ami.connected:
            raise AMIError("AMI is not connected")

        endpoints_result, contacts_result, channels_result = (
            await self._execute_snapshot_queries()
        )

        endpoints = self._extract_events(
            endpoints_result,
            "EndpointList",
        )

        contacts = self._extract_events(
            contacts_result,
            "ContactList",
        )

        channels = self._extract_events(
            channels_result,
            "CoreShowChannel",
        )

        calls = self._group_calls(channels)

        return {
            "ami_connected": True,
            "endpoints": endpoints,
            "contacts": contacts,
            "channels": channels,
            "calls": calls,
            "summary": {
                "total_endpoints": len(endpoints),
                "total_contacts": len(contacts),
                "active_channels": len(channels),
                "total_calls": len(calls),
            },
        }

    async def _execute_snapshot_queries(
        self,
    ) -> tuple[
        list[dict[str, str]],
        list[dict[str, str]],
        list[dict[str, str]],
    ]:
        """
        Ejecuta las consultas AMI secuencialmente.

        Se utiliza una sola conexión AMI para evitar competir
        con otras acciones del cliente.
        """

        endpoints = await self.ami.send_action(
            {"Action": "PJSIPShowEndpoints"},
            complete_event="EndpointListComplete",
            timeout=15,
        )

        try:
            contacts = await self.ami.send_action(
                {"Action": "PJSIPShowContacts"},
                complete_event="ContactListComplete",
                timeout=15,
            )
        except AMIError as error:
            if str(error).casefold() != "no contacts found":
                raise
            logger.debug("AMI has no registered PJSIP contacts")
            contacts = []

        channels = await self.ami.send_action(
            {"Action": "CoreShowChannels"},
            complete_event="CoreShowChannelsComplete",
            timeout=15,
        )

        return endpoints, contacts, channels

    @staticmethod
    def _extract_events(
        result: list[dict[str, str]],
        event_name: str,
    ) -> list[dict[str, str]]:
        """
        Extrae únicamente los eventos de datos,
        excluyendo la respuesta inicial y el evento final.
        """

        return [
            dict(message)
            for message in result
            if message.get("Event") == event_name
        ]

    @staticmethod
    def _group_calls(
        channels: list[dict[str, str]],
    ) -> list[dict[str, Any]]:
        """
        Agrupa los canales que pertenecen a una misma llamada
        utilizando Linkedid.

        Si Linkedid no está disponible, utiliza Uniqueid
        y, como último recurso, Channel.
        """

        grouped: dict[str, list[dict[str, str]]] = {}

        for channel in channels:
            linkedid = (
                channel.get("Linkedid")
                or channel.get("Uniqueid")
                or channel.get("Channel")
            )

            if not linkedid:
                logger.warning(
                    "Canal AMI sin Linkedid, Uniqueid ni Channel; "
                    "se omite del agrupamiento"
                )
                continue

            grouped.setdefault(linkedid, []).append(channel)

        calls = []

        for linkedid, call_channels in grouped.items():
            states = [
                channel.get("ChannelStateDesc", "").lower()
                for channel in call_channels
            ]

            if "up" in states:
                status = "answered"
            elif any(state in ("ring", "ringing") for state in states):
                status = "ringing"
            else:
                status = "other"

            # El canal que ejecuta Dial normalmente representa
            # el extremo que inició la llamada.
            originating_channel = next(
                (
                    channel
                    for channel in call_channels
                    if channel.get("Application", "").lower() == "dial"
                ),
                call_channels[0],
            )

            caller = originating_channel.get("CallerIDNum")
            destination = originating_channel.get("ConnectedLineNum")

            # En algunos escenarios ConnectedLineNum puede estar vacío.
            if not destination:
                destination = originating_channel.get("Exten")

            bridge_ids = {
                channel.get("BridgeId")
                for channel in call_channels
                if channel.get("BridgeId")
            }

            durations = [
                channel.get("Duration", "00:00:00")
                for channel in call_channels
            ]

            duration = max(durations, default="00:00:00")

            calls.append({
                "linkedid": linkedid,
                "caller": caller,
                "destination": destination,
                "status": status,
                "duration": duration,
                "bridge_id": (
                    next(iter(bridge_ids))
                    if len(bridge_ids) == 1
                    else None
                ),
                "channels": [
                    channel.get("Channel")
                    for channel in call_channels
                    if channel.get("Channel")
                ],
                "channel_count": len(call_channels),
            })

        return calls
