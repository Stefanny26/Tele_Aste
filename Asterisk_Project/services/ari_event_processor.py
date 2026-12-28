import asyncio
import logging
from typing import Any

from services.ari_client import ARIClient, ARIError

logger = logging.getLogger(__name__)

ARI_EVENT_TYPES = {
    "StasisStart": "ari_call",
    "StasisEnd": "ari_call",
    "ChannelCreated": "ari_call",
    "ChannelStateChange": "ari_call",
    "ChannelDestroyed": "ari_call",
    "Dial": "ari_call",
    "BridgeCreated": "ari_bridge",
    "BridgeDestroyed": "ari_bridge",
    "BridgeMerged": "ari_bridge",
    "ChannelEnteredBridge": "ari_bridge",
    "ChannelLeftBridge": "ari_bridge",
    "EndpointStateChange": "ari_endpoint",
    "DeviceStateChanged": "ari_endpoint",
    "ContactStatusChange": "ari_endpoint",
}


class ARIEventProcessor:
    """Consume eventos ARI y los publica a sus suscriptores SSE."""

    def __init__(self, ari: ARIClient):
        self.ari = ari
        self._task: asyncio.Task | None = None
        self._stopping = False
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    async def start(self) -> None:
        if self._task and not self._task.done():
            return

        self._stopping = False
        self._task = asyncio.create_task(
            self._run(),
            name="ari-event-processor",
        )
        logger.info("Procesador de eventos ARI iniciado")

    async def stop(self) -> None:
        self._stopping = True
        task = self._task

        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        self._task = None
        logger.info("Procesador de eventos ARI detenido")

    async def _run(self) -> None:
        while not self._stopping:
            try:
                await self.ari.wait_connected(timeout=30)
                event = await self.ari.next_event(timeout=30)
                self._publish_event(event)
            except asyncio.CancelledError:
                raise
            except ARIError as error:
                if str(error) == "No ARI event received in time":
                    continue
                if not self._stopping:
                    logger.debug(
                        "Esperando conexión ARI: %s",
                        type(error).__name__,
                    )
            except Exception:
                logger.exception("Error procesando evento ARI")
                await asyncio.sleep(2)

    def _publish_event(self, event: dict[str, Any]) -> None:
        event_name = event.get("type")
        event_type = ARI_EVENT_TYPES.get(event_name)
        if not event_type:
            return

        notification = {
            "type": event_type,
            "event": event,
        }
        for subscriber in tuple(self._subscribers):
            try:
                subscriber.put_nowait(notification)
            except asyncio.QueueFull:
                try:
                    subscriber.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                subscriber.put_nowait(notification)
