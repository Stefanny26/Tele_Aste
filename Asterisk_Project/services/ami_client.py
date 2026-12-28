
import asyncio
import itertools
import logging
import uuid
from typing import Any

logger = logging.getLogger(__name__)


class AMIError(Exception):
    """Error general de comunicación con Asterisk AMI."""


class AMIClient:
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        secret: str,
        reconnect_delay: int = 5,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.secret = secret
        self.reconnect_delay = reconnect_delay

        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

        self._connection_task: asyncio.Task | None = None
        self._reader_task: asyncio.Task | None = None

        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Queue] = {}

        # Eventos generales para el sistema de monitoreo.
        self._events: asyncio.Queue = asyncio.Queue(maxsize=1000)

        self._counter = itertools.count(1)
        self._connected = asyncio.Event()
        self._stopping = False

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    async def start(self) -> None:
        """Inicia el proceso de conexión y reconexión."""
        if self._connection_task and not self._connection_task.done():
            return

        self._stopping = False
        self._connection_task = asyncio.create_task(
            self._connection_loop(),
            name="ami-connection-loop",
        )

    async def stop(self) -> None:
        """Detiene el cliente y cierra sus conexiones."""
        self._stopping = True
        self._connected.clear()

        tasks = [self._connection_task, self._reader_task]

        for task in tasks:
            if task and not task.done():
                task.cancel()

        for task in tasks:
            if task:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("Error stopping AMI task")

        try:
            await self._close_connection()
        except Exception:
            logger.exception("Error closing AMI connection during shutdown")

        try:
            self._fail_pending(AMIError("AMI client stopped"))
        except Exception:
            logger.exception("Error notifying pending AMI actions during shutdown")

        self._connection_task = None
        self._reader_task = None

    async def wait_connected(self, timeout: float = 10) -> None:
        try:
            await asyncio.wait_for(
                self._connected.wait(),
                timeout=timeout,
            )
        except asyncio.TimeoutError as error:
            raise AMIError("Asterisk AMI connection timeout") from error

    async def _connection_loop(self) -> None:
        while not self._stopping:
            try:
                await self._connect()

                self._connected.set()
                logger.info("AMI connection ready")

                self._reader_task = asyncio.create_task(
                    self._read_loop(),
                    name="ami-reader",
                )

                # Espera hasta que termine el lector.
                await self._reader_task

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception("AMI connection failed")

            finally:
                self._connected.clear()

                try:
                    await self._close_connection()
                except Exception:
                    logger.exception("Error closing AMI connection")

                try:
                    self._fail_pending(AMIError("AMI connection lost"))
                except Exception:
                    logger.exception("Error notifying pending AMI actions")

                self._reader_task = None

            if not self._stopping:
                await asyncio.sleep(self.reconnect_delay)

    async def _connect(self) -> None:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=10,
        )

        banner = await asyncio.wait_for(
            self.reader.readline(),
            timeout=5,
        )

        if not banner.startswith(b"Asterisk Call Manager"):
            raise AMIError("Invalid AMI server banner")

        logger.info("AMI TCP connection established")

        response = await self._login()

        if response.get("Response") != "Success":
            raise AMIError(
                response.get("Message", "AMI authentication failed")
            )

        logger.info("AMI authentication successful")

    async def _login(self) -> dict[str, str]:
        action_id = f"login-{uuid.uuid4().hex}"

        payload = {
            "Action": "Login",
            "Username": self.username,
            "Secret": self.secret,
            "Events": "on",
            "ActionID": action_id,
        }

        async with self._send_lock:
            if not self.writer:
                raise AMIError("AMI writer unavailable")

            self.writer.write(self._encode_action(payload))
            await self.writer.drain()

        return await self._read_frame(timeout=10)

    async def _read_frame(
        self,
        timeout: float | None = None,
    ) -> dict[str, str]:
        if not self.reader:
            raise AMIError("AMI reader unavailable")

        async def read_message() -> dict[str, str]:
            frame: dict[str, str] = {}

            while True:
                line = await self.reader.readline()

                if not line:
                    raise AMIError("AMI connection closed")

                decoded = line.decode(
                    "utf-8",
                    errors="replace",
                ).rstrip("\r\n")

                if not decoded:
                    if frame:
                        return frame
                    continue

                if ": " in decoded:
                    key, value = decoded.split(": ", 1)
                    frame[key] = value

        if timeout is None:
            return await read_message()

        return await asyncio.wait_for(
            read_message(),
            timeout=timeout,
        )

    async def _read_loop(self) -> None:
        while not self._stopping:
            frame = await self._read_frame()
            self._dispatch_frame(frame)

    def _dispatch_frame(self, frame: dict[str, str]) -> None:
        """
        Distribuye cada mensaje a su acción correspondiente
        y conserva los eventos para el monitoreo general.
        """
        action_id = frame.get("ActionID")

        if action_id:
            action_queue = self._pending.get(action_id)

            if action_queue:
                action_queue.put_nowait(frame)

        if "Event" in frame:
            try:
                self._events.put_nowait(frame)
            except asyncio.QueueFull:
                # Evita bloquear el lector AMI por una cola saturada.
                try:
                    self._events.get_nowait()
                except asyncio.QueueEmpty:
                    pass

                self._events.put_nowait(frame)
                logger.warning(
                    "AMI event queue full; oldest event discarded"
                )

    async def send_action(
        self,
        action: dict[str, Any],
        complete_event: str | None = None,
        timeout: float = 10,
    ) -> list[dict[str, str]]:
        """
        Ejecuta una acción AMI y correlaciona sus respuestas
        y eventos mediante ActionID.
        """
        await self.wait_connected()

        action_id = f"action-{next(self._counter)}"

        payload = dict(action)
        payload["ActionID"] = action_id

        action_queue: asyncio.Queue = asyncio.Queue()
        self._pending[action_id] = action_queue

        results: list[dict[str, str]] = []

        async def receive_message() -> dict[str, str]:
            try:
                message = await asyncio.wait_for(
                    action_queue.get(),
                    timeout=timeout,
                )
            except asyncio.TimeoutError as error:
                raise AMIError(
                    f"Timeout waiting for AMI action {action_id}"
                ) from error

            if "_AMI_ERROR" in message:
                raise AMIError(message["_AMI_ERROR"])

            return message

        try:
            async with self._send_lock:
                if not self.connected:
                    raise AMIError("AMI connection is unavailable")

                if not self.writer or self.writer.is_closing():
                    raise AMIError("AMI writer unavailable")

                self.writer.write(self._encode_action(payload))
                await self.writer.drain()

            response = await receive_message()
            results.append(response)

            if response.get("Response") != "Success":
                raise AMIError(
                    response.get("Message", "AMI action failed")
                )

            if complete_event:
                while True:
                    message = await receive_message()
                    results.append(message)

                    if message.get("Event") == complete_event:
                        break

            return results

        finally:
            self._pending.pop(action_id, None)

    async def next_event(
        self,
        timeout: float | None = None,
    ) -> dict[str, str]:
        """Obtiene el siguiente evento general de Asterisk."""
        try:
            if timeout is None:
                return await self._events.get()

            return await asyncio.wait_for(
                self._events.get(),
                timeout=timeout,
            )
        except asyncio.TimeoutError as error:
            raise AMIError("No AMI event received in time") from error

    async def _close_connection(self) -> None:
        writer = self.writer

        self.reader = None
        self.writer = None

        if writer:
            writer.close()

            try:
                await writer.wait_closed()
            except Exception:
                logger.debug("AMI writer already closed")

    def _fail_pending(self, error: Exception) -> None:
        for action_queue in tuple(self._pending.values()):
            try:
                action_queue.put_nowait({
                    "_AMI_ERROR": str(error)
                })
            except asyncio.QueueFull:
                logger.warning(
                    "No se pudo notificar una acción AMI pendiente"
                )

    @staticmethod
    def _encode_action(action: dict[str, Any]) -> bytes:
        lines = []

        for key, value in action.items():
            if value is None:
                continue

            text = str(value)

            if "\r" in text or "\n" in text:
                raise ValueError(f"Invalid AMI value for {key}")

            lines.append(f"{key}: {text}")

        return (
            "\r\n".join(lines) + "\r\n\r\n"
        ).encode("utf-8")
