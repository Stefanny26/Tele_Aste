import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from services.ari_client import ARIClient, ARIError
from ..utils import verify_api_key
from ..panel_auth import require_admin


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/ari",
    tags=["ARI"],
    dependencies=[Depends(verify_api_key), Depends(require_admin)],
)


def _get_ari_client(request: Request) -> ARIClient:
    """Obtiene el cliente ARI disponible en el estado de FastAPI."""
    ari = getattr(request.app.state, "ari", None)

    if ari is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ARI no está configurado",
        )

    return ari


async def _execute_ari_query(
    request: Request,
    operation: str,
) -> Any:
    """Ejecuta una consulta ARI y controla sus errores."""
    ari = _get_ari_client(request)

    try:
        method = getattr(ari, operation)
        return await method()

    except ARIError as error:
        logger.warning(
            "Error en consulta ARI (%s): %s",
            operation,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible consultar Asterisk ARI",
        ) from error

    except Exception as error:
        logger.exception("Error inesperado en consulta ARI (%s)", operation)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al consultar ARI",
        ) from error


@router.get("/status")
async def ari_status(request: Request) -> dict[str, bool]:
    """Informa si ARI está configurado y conectado."""
    ari = getattr(request.app.state, "ari", None)

    return {
        "configured": ari is not None,
        "connected": ari.connected if ari is not None else False,
    }


@router.get("/info")
async def ari_info(request: Request) -> dict[str, Any]:
    """Obtiene información general de Asterisk."""
    return await _execute_ari_query(request, "get_info")


@router.get("/channels")
async def ari_channels(request: Request) -> list[dict[str, Any]]:
    """Obtiene los canales activos."""
    return await _execute_ari_query(request, "get_channels")


@router.get("/bridges")
async def ari_bridges(request: Request) -> list[dict[str, Any]]:
    """Obtiene los bridges existentes."""
    return await _execute_ari_query(request, "get_bridges")


@router.get("/endpoints")
async def ari_endpoints(request: Request) -> list[dict[str, Any]]:
    """Obtiene los endpoints disponibles en Asterisk."""
    return await _execute_ari_query(request, "get_endpoints")


@router.get("/device-states")
async def ari_device_states(request: Request) -> list[dict[str, Any]]:
    """Obtiene los estados de dispositivos."""
    return await _execute_ari_query(request, "get_device_states")
