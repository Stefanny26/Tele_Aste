import asyncio
import base64
import json
import logging
from typing import Any
from urllib.parse import urlencode

import httpx
from websockets.asyncio.client import connect

logger = logging.getLogger(__name__)


class ARIError(Exception):
    """Error general de comunicación con Asterisk ARI."""


class ARIClient:
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        app: str,
        reconnect_delay: int = 5,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.app = app
        self.reconnect_delay = reconnect_delay

        self.base_url = f"http://{host}:{port}/ari/"

        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            auth=(username, password),
            timeout=httpx.Timeout(10.0),
        )

        self._events: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._connection_task: asyncio.Task | None = None
        self._connected = asyncio.Event()
        self._stopping = False
        self._closed = False

    @property
    def connected(self) -> bool:
        """Indica si el WebSocket de eventos está conectado."""
        return self._connected.is_set()

    async def start(self) -> None:
        """Inicia la recepción de eventos ARI en segundo plano."""
        if self._closed:
            raise ARIError("ARI client has already been closed")

        if self._connection_task and not self._connection_task.done():
            return

        self._stopping = False
        self._connection_task = asyncio.create_task(
            self._connection_loop(),
            name="ari-connection-loop",
        )

    async def stop(self) -> None:
        """Detiene el WebSocket y cierra definitivamente el cliente HTTP."""
        if self._closed:
            return

        self._closed = True
        self._stopping = True
        self._connected.clear()

        task = self._connection_task

        if task and not task.done():
            task.cancel()

        if task:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Error stopping ARI task")

        self._connection_task = None
        await self._http.aclose()

    async def wait_connected(self, timeout: float = 10) -> None:
        try:
            await asyncio.wait_for(
                self._connected.wait(),
                timeout=timeout,
            )
        except asyncio.TimeoutError as error:
            raise ARIError(
                "Asterisk ARI WebSocket connection timeout"
            ) from error

    async def _connection_loop(self) -> None:
        while not self._stopping:
            try:
                await self._receive_events()

            except asyncio.CancelledError:
                raise

            except Exception as error:
                logger.warning(
                    "ARI WebSocket disconnected (%s); reconnecting",
                    type(error).__name__,
                )

            finally:
                self._connected.clear()

            if not self._stopping:
                await asyncio.sleep(self.reconnect_delay)

    async def _receive_events(self) -> None:
        query = urlencode({"app": self.app})
        uri = f"ws://{self.host}:{self.port}/ari/events?{query}"

        credentials = base64.b64encode(
            f"{self.username}:{self.password}".encode("utf-8")
        ).decode("ascii")

        async with connect(
            uri,
            additional_headers={
                "Authorization": f"Basic {credentials}"
            },
            open_timeout=10,
            close_timeout=5,
            ping_interval=20,
            ping_timeout=20,
            max_size=1024 * 1024,
        ) as websocket:
            self._connected.set()
            logger.info("ARI WebSocket connection established")

            async for raw_message in websocket:
                try:
                    event = json.loads(raw_message)
                except (json.JSONDecodeError, TypeError):
                    logger.warning("Invalid JSON received from ARI")
                    continue

                if not isinstance(event, dict):
                    continue

                self._enqueue_event(event)


    def _enqueue_event(self, event: dict[str, Any]) -> None:
        try:
            self._events.put_nowait(event)
        except asyncio.QueueFull:
            try:
                self._events.get_nowait()
            except asyncio.QueueEmpty:
                pass

            self._events.put_nowait(event)
            logger.warning(
                "ARI event queue full; oldest event discarded"
            )

    async def next_event(
        self,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Obtiene el siguiente evento recibido por WebSocket."""
        try:
            if timeout is None:
                return await self._events.get()

            return await asyncio.wait_for(
                self._events.get(),
                timeout=timeout,
            )
        except asyncio.TimeoutError as error:
            raise ARIError("No ARI event received in time") from error

    async def _get(self, path: str) -> Any:
        """Ejecuta una consulta GET a la API REST de ARI."""
        try:
            response = await self._http.get(path.lstrip("/"))
            response.raise_for_status()
            return response.json()

        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            raise ARIError(
                f"ARI returned HTTP status {status}"
            ) from error

        except httpx.RequestError as error:
            raise ARIError(
                "Could not communicate with Asterisk ARI"
            ) from error

        except ValueError as error:
            raise ARIError(
                "ARI returned an invalid JSON response"
            ) from error

    async def get_info(self) -> dict[str, Any]:
        """Consulta la información general de Asterisk."""
        return await self._get("/asterisk/info")

    async def get_channels(self) -> list[dict[str, Any]]:
        """Consulta los canales activos."""
        return await self._get("/channels")

    async def get_bridges(self) -> list[dict[str, Any]]:
        """Consulta los bridges existentes."""
        return await self._get("/bridges")

    async def get_endpoints(self) -> list[dict[str, Any]]:
        """Consulta los endpoints SIP disponibles."""
        return await self._get("/endpoints")

    async def get_device_states(self) -> list[dict[str, Any]]:
        """Consulta los estados de dispositivos."""
        return await self._get("/deviceStates")
