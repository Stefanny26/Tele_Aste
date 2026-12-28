
import asyncio
import logging
from typing import Any

from services.ami_client import AMIClient, AMIError
from services.call_history_repository import CallHistoryRepository
from services.call_state_manager import CallStateManager
from services.endpoint_monitor import EndpointMonitor

logger = logging.getLogger(__name__)

REGISTRATION_EVENTS = {
    "ContactStatus",
    "ContactStatusDetail",
    "EndpointStatus",
    "DeviceStateChange",
    "PeerStatus",
    "Registry",
    "RegistryState",
}

CALL_EVENTS = {
    "Newchannel",
    "Newstate",
    "DialBegin",
    "DialEnd",
    "BridgeCreate",
    "BridgeEnter",
    "BridgeLeave",
    "BridgeDestroy",
    "Hangup",
    "HangupRequest",
    "OriginateResponse",
}


class AMIEventProcessor:
    """
    Consume eventos AMI y actualiza el estado de las llamadas.
    """

    def __init__(
        self,
        ami: AMIClient,
        call_manager: CallStateManager,
        call_history_repository: CallHistoryRepository,
    ):
        self.ami = ami
        self.call_manager = call_manager
        self.call_history_repository = call_history_repository
        self._task: asyncio.Task | None = None
        self._history_task: asyncio.Task | None = None
        self._history_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._stopping = False
        self._subscribers: set[asyncio.Queue[dict[str, str]]] = set()
        self._needs_sync = True

    def subscribe(self) -> asyncio.Queue[dict[str, str]]:
        queue: asyncio.Queue[dict[str, str]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, str]]) -> None:
        self._subscribers.discard(queue)

    async def start(self) -> None:
        if self._task and not self._task.done():
            return

        self._stopping = False
        if not self._history_task or self._history_task.done():
            self._history_task = asyncio.create_task(
                self._persist_call_history(),
                name="call-history-writer",
            )
        self._task = asyncio.create_task(
            self._run(),
            name="ami-event-processor",
        )

        logger.info("Procesador de eventos AMI iniciado")

    async def stop(self) -> None:
        self._stopping = True

        if self._task and not self._task.done():
            self._task.cancel()

            try:
                await self._task
            except asyncio.CancelledError:
                pass

        self._task = None

        if self._history_task and not self._history_task.done():
            try:
                await asyncio.wait_for(self._history_queue.join(), timeout=5)
            except TimeoutError:
                logger.error(
                    "No se pudo guardar todo el historial antes de detener la API"
                )

            self._history_task.cancel()

            try:
                await self._history_task
            except asyncio.CancelledError:
                pass

        self._history_task = None
        logger.info("Procesador de eventos AMI detenido")

    async def _run(self) -> None:
        while not self._stopping:
            try:
                await self.ami.wait_connected(timeout=30)

                if self._needs_sync:
                    snapshot = await EndpointMonitor(self.ami).get_snapshot()
                    completed_calls = self.call_manager.sync_active_channels(
                        snapshot["channels"]
                    )
                    for call in completed_calls:
                        self._history_queue.put_nowait(call)
                    self._needs_sync = False

                event = await self.ami.next_event(timeout=30)
                self._process_event(event)

            except asyncio.CancelledError:
                raise

            except AMIError as error:
                if not self.ami.connected:
                    self._needs_sync = True

                if str(error) == "No AMI event received in time":
                    continue

                if not self._stopping:
                    logger.warning("Esperando conexión AMI: %s", error)

                await asyncio.sleep(2)

            except Exception:
                if not self.ami.connected:
                    self._needs_sync = True
                logger.exception("Error procesando evento AMI")
                await asyncio.sleep(2)

    def _process_event(self, event: dict[str, Any]) -> None:
        event_name = event.get("Event", "Unknown")

        try:
            completed_call = self.call_manager.process_event(event)
        except Exception:
            logger.exception(
                "Error actualizando estado de llamada con evento %s",
                event_name,
            )
            return

        if completed_call:
            self._history_queue.put_nowait(completed_call)

        if event_name in CALL_EVENTS:
            logger.debug(
                "AMI EVENT %s | Linkedid=%s | Uniqueid=%s",
                event_name,
                event.get("Linkedid"),
                event.get("Uniqueid"),
            )

        if event_name in REGISTRATION_EVENTS:
            event_type = "registration"
        elif event_name in CALL_EVENTS:
            event_type = "call"
        else:
            return

        notification = {"type": event_type, "event": event_name}
        for subscriber in tuple(self._subscribers):
            try:
                subscriber.put_nowait(notification)
            except asyncio.QueueFull:
                try:
                    subscriber.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                subscriber.put_nowait(notification)

    async def _persist_call_history(self) -> None:
        while True:
            call = await self._history_queue.get()

            try:
                await self.call_history_repository.save_call(call)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "No se pudo guardar la llamada %s en PostgreSQL; se reintentará",
                    call["linkedid"],
                )
                await self._history_queue.put(call)
                await asyncio.sleep(2)
            finally:
                self._history_queue.task_done()
