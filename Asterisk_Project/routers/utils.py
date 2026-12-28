from contextlib import asynccontextmanager
import logging
import os
import psycopg
from psycopg.rows import dict_row
from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict
import hmac


DATABASE_URL = os.getenv("DATABASE_URL")
API_TOKEN = os.getenv("API_TOKEN")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def database_connection():
    if not DATABASE_URL:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    try:
        async with await psycopg.AsyncConnection.connect(
            DATABASE_URL,
            connect_timeout=5,
            row_factory=dict_row,
        ) as connection:
            yield connection
    except psycopg.errors.UniqueViolation as error:
        if error.diag.constraint_name == "uq_residentes_id_conjunto":
            raise HTTPException(
                status_code=409,
                detail=(
                    "Este ID de residente ya está registrado "
                    "en el conjunto seleccionado."
                ),
            ) from error
        if error.diag.constraint_name == "uq_equipos_id_conjunto":
            raise HTTPException(
                status_code=409,
                detail="Este ID de equipo ya está registrado en el conjunto seleccionado.",
            ) from error
        if error.diag.constraint_name == "uq_endpoint_info_equipo_conjunto":
            raise HTTPException(
                status_code=409,
                detail="Este equipo ya está asignado a una extensión del conjunto.",
            ) from error
        raise HTTPException(
            status_code=409, detail="A record with this id already exists"
        ) from error
    except (psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedTable) as error:
        raise HTTPException(
            status_code=503,
            detail="Database schema is incomplete or incompatible",
        ) from error
    except psycopg.errors.InsufficientPrivilege as error:
        raise HTTPException(
            status_code=503,
            detail="The PostgreSQL role lacks privileges for the realtime tables",
        ) from error
    except psycopg.errors.StringDataRightTruncation as error:
        logger.warning(
            "Realtime PostgreSQL value exceeds a column limit (SQLSTATE %s)",
            error.sqlstate,
        )
        raise HTTPException(
            status_code=422,
            detail="A value exceeds the maximum length allowed by the database",
        ) from error
    except psycopg.Error as error:
        logger.exception("Realtime PostgreSQL operation failed")
        raise HTTPException(
            status_code=503, detail="PostgreSQL is unavailable"
        ) from error

def verify_api_key(key: str | None = Security(api_key_header)) -> None:
    if (
        not API_TOKEN
        or not key
        or not hmac.compare_digest(key, API_TOKEN)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key inválida o ausente",
        )

class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def validate_configuration() -> None:
    if not DATABASE_URL or "CAMBIAR_PASSWORD" in DATABASE_URL:
        raise RuntimeError("DATABASE_URL no está configurada correctamente")

    if (
        not API_TOKEN
        or API_TOKEN == "CAMBIAR_POR_UN_TOKEN_ALEATORIO_LARGO"
    ):
        raise RuntimeError("API_TOKEN no está configurado correctamente")
    
async def generate_endpoint_id(
    cursor,
    id_conjunto: str,
    extension: str,
    separator: str,
) -> str:
    if separator != "K":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Endpoint IDs must use K as the separator",
        )
    if len(extension) != 4 or not extension.isascii() or not extension.isdigit():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Extensions must contain exactly four digits",
        )

    await cursor.execute(
        "SELECT id_hex FROM conjuntos WHERE id_conjunto = %s FOR UPDATE",
        (id_conjunto,),
    )
    complex_row = await cursor.fetchone()

    if complex_row is None:
        raise HTTPException(status_code=404, detail="Complex not found")

    return f"{complex_row['id_hex']}{separator}{extension}"


async def generate_next_extension(
    cursor,
    id_conjunto: str,
) -> str:
    await cursor.execute(
        "SELECT id_hex FROM conjuntos WHERE id_conjunto = %s FOR UPDATE",
        (id_conjunto,),
    )
    complex_row = await cursor.fetchone()
    if complex_row is None:
        raise HTTPException(status_code=404, detail="Complex not found")

    id_hex = complex_row["id_hex"]
    pattern = rf"^{id_hex}K([0-9]+)$"
    await cursor.execute(
        """
        SELECT COALESCE(MAX(extension), 0) AS max_extension
        FROM (
            SELECT substring(id FROM %s)::NUMERIC AS extension
            FROM ps_endpoints
            WHERE id ~ %s
            UNION ALL
            SELECT substring(id_cliente FROM %s)::NUMERIC AS extension
            FROM endpoint_info
            WHERE id_conjunto = %s AND id_cliente ~ %s
            UNION ALL
            SELECT extension::NUMERIC
            FROM endpoint_info
            WHERE id_conjunto = %s AND extension ~ '^[0-9]+$'
        ) AS existing_extensions
        """,
        (
            pattern,
            pattern,
            pattern,
            id_conjunto,
            pattern,
            id_conjunto,
        ),
    )
    next_extension = int((await cursor.fetchone())["max_extension"]) + 1
    if next_extension > 9999:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No quedan extensiones de cuatro dígitos disponibles",
        )
    return f"{next_extension:04d}"