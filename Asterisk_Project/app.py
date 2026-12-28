
from contextlib import asynccontextmanager
import logging
import os
import uuid

import uvicorn
from fastapi import FastAPI

from routers.utils import (
    database_connection,
    validate_configuration,
)
from routers.endpoints.apis import router as api_router
from routers.complex.apis import router as complex_router
from routers.dialplan.apis import router as dialplan_router
from routers.panel_auth import bootstrap_panel_admin
from routers.panel_auth import router as panel_auth_router
from routers.ari.apis import router as ari_router
from services.ami_client import AMIClient
from services.ari_client import ARIClient
from services.ami_event_processor import AMIEventProcessor
from services.ari_event_processor import ARIEventProcessor
from services.call_history_repository import CallHistoryRepository
from services.call_state_manager import CallStateManager

# LOGGING

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)

logger = logging.getLogger(__name__)

# ID hexadecimal reservado para el conjunto interno de la central
INTERNAL_COMPLEX_HEX = "0000"


async def ensure_internal_complex() -> None:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                INSERT INTO conjuntos (id_conjunto, nombre, id_hex)
                VALUES (%s, %s, %s)
                ON CONFLICT (id_hex) DO NOTHING
                RETURNING id_conjunto
                """,
                (uuid.uuid4().hex, "Central interna", INTERNAL_COMPLEX_HEX),
            )

            created = await cursor.fetchone()

    if created:
        logger.info(
            "Conjunto interno creado (id_hex=%s)",
            INTERNAL_COMPLEX_HEX,
        )
    else:
        logger.info(
            "Conjunto interno ya existente (id_hex=%s)",
            INTERNAL_COMPLEX_HEX,
        )


def create_ami_client() -> AMIClient | None:
    """Crea el cliente AMI si existe toda la configuración necesaria."""
    host = os.getenv("AMI_HOST")
    port = os.getenv("AMI_PORT")
    username = os.getenv("AMI_USERNAME")
    secret = os.getenv("AMI_SECRET")

    values = (host, port, username, secret)

    if not all(values):
        logger.warning(
            "AMI no iniciado: falta alguna variable de configuración"
        )
        return None

    try:
        ami_port = int(port)
        if not 1 <= ami_port <= 65535:
            raise ValueError("Puerto fuera de rango")
    except ValueError:
        logger.error("AMI_PORT no es un puerto válido")
        return None

    return AMIClient(
        host=host,
        port=ami_port,
        username=username,
        secret=secret,
    )


def create_ari_client() -> ARIClient | None:
    """Crea el cliente ARI si existe toda la configuración necesaria."""
    host = os.getenv("ARI_HOST")
    port = os.getenv("ARI_PORT")
    username = os.getenv("ARI_USERNAME")
    password = os.getenv("ARI_PASSWORD")
    app_name = os.getenv("ARI_APP")

    values = (host, port, username, password, app_name)

    if not all(values):
        logger.warning(
            "ARI no iniciado: falta alguna variable de configuración"
        )
        return None

    try:
        ari_port = int(port)
        if not 1 <= ari_port <= 65535:
            raise ValueError("Puerto fuera de rango")
    except ValueError:
        logger.error("ARI_PORT no es un puerto válido")
        return None

    return ARIClient(
        host=host,
        port=ari_port,
        username=username,
        password=password,
        app=app_name,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_configuration()
    await ensure_internal_complex()
    await bootstrap_panel_admin()

    ami = create_ami_client()

    ari = None
    try:
        ari = create_ari_client()
    except Exception as error:
        logger.error(
            "No se pudo crear el cliente ARI (%s)",
            type(error).__name__,
        )

    call_manager = CallStateManager(history_limit=100)
    call_history_repository = CallHistoryRepository()

    app.state.ami = ami
    app.state.ari = ari
    app.state.call_manager = call_manager
    app.state.call_history_repository = call_history_repository
    app.state.ami_event_processor = None
    app.state.ari_event_processor = None

    ami_processor = None
    ari_processor = None

    try:
        if ami:
            await ami.start()
            logger.info("Cliente AMI iniciado en segundo plano")

            ami_processor = AMIEventProcessor(
                ami=ami,
                call_manager=call_manager,
                call_history_repository=call_history_repository,
            )

            app.state.ami_event_processor = ami_processor

            await ami_processor.start()

        if ari:
            try:
                await ari.start()
                logger.info("Cliente ARI iniciado en segundo plano")
                ari_processor = ARIEventProcessor(ari=ari)
                app.state.ari_event_processor = ari_processor
                await ari_processor.start()
            except Exception as error:
                logger.error(
                    "No se pudo iniciar el cliente ARI (%s)",
                    type(error).__name__,
                )

        yield

    
    finally:
        async def shutdown_component(name, component):
            if component is None:
                return

            try:
                await component.stop()
                logger.info("%s detenido correctamente", name)
            except Exception as error:
                logger.error(
                    "Error al detener %s (%s)",
                    name,
                    type(error).__name__,
                    exc_info=True,
                )

        # Detener primero los procesadores de eventos.
        await shutdown_component("Procesador ARI", ari_processor)
        await shutdown_component("Procesador AMI", ami_processor)

        # Después cerrar los clientes y sus conexiones.
        await shutdown_component("Cliente ARI", ari)
        await shutdown_component("Cliente AMI", ami)

app = FastAPI(
    title="Asterisk Realtime API",
    description="API for managing Asterisk realtime configuration",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "message": "API Asterisk Project",
        "status": "online",
    }


@app.get("/health")
async def health() -> dict[str, str]:
    async with database_connection() as connection:
        await connection.execute("SELECT 1")

    return {
        "status": "ok",
        "database": "connected",
    }


app.include_router(api_router)
app.include_router(complex_router)
app.include_router(dialplan_router)
app.include_router(ari_router)
app.include_router(panel_auth_router)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info",
    )
