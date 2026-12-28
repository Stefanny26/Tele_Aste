import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .utils import API_TOKEN, database_connection, verify_api_key


SESSION_COOKIE_NAME = "asterisk_panel_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
PASSWORD_HASH_ITERATIONS = 600_000
USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,64}$"
EQUIPMENT_PROFILE_ROUTES = {
    ("GET", "/complex/list"),
    ("GET", "/endpoints/equipos"),
    ("POST", "/endpoints/equipos"),
    ("PATCH", "/endpoints/equipos/{id_equipo}"),
    ("DELETE", "/endpoints/equipos/{id_equipo}"),
}

router = APIRouter(
    prefix="/auth",
    tags=["panel authentication"],
    dependencies=[Depends(verify_api_key)],
)


class PanelLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=USERNAME_PATTERN)
    password: str = Field(min_length=1, max_length=128)


class PanelUserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=USERNAME_PATTERN)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["admin", "equipos"]
    id_conjunto: str | None = Field(
        default=None,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )

    @model_validator(mode="after")
    def validate_profile_scope(self):
        self.username = self.username.lower()
        if self.role == "admin" and self.id_conjunto is not None:
            raise ValueError("Admin users cannot be assigned to a complex")
        if self.role == "equipos" and self.id_conjunto is None:
            raise ValueError("Equipment users must be assigned to a complex")
        return self


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
    )
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_HASH_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, rounds, encoded_salt, encoded_digest = password_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(rounds)
        if not PASSWORD_HASH_ITERATIONS <= iterations <= 2_000_000:
            return False
        salt = base64.urlsafe_b64decode(encoded_salt)
        expected_digest = base64.urlsafe_b64decode(encoded_digest)
    except (ValueError, TypeError):
        return False

    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def _session_signing_key() -> bytes:
    if not API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Panel authentication is not configured",
        )
    return hashlib.sha256(
        f"asterisk-panel-session:{API_TOKEN}".encode("utf-8")
    ).digest()


def create_session_token(user_id: int, *, now: int | None = None) -> str:
    expires_at = (int(time.time()) if now is None else now) + SESSION_TTL_SECONDS
    payload = f"{user_id}:{expires_at}".encode("ascii")
    encoded_payload = base64.urlsafe_b64encode(payload).rstrip(b"=")
    signature = hmac.new(
        _session_signing_key(),
        encoded_payload,
        hashlib.sha256,
    ).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=")
    return f"{encoded_payload.decode('ascii')}.{encoded_signature.decode('ascii')}"


def read_session_user_id(token: str, *, now: int | None = None) -> int | None:
    try:
        encoded_payload, encoded_signature = token.split(".", maxsplit=1)
        expected_signature = hmac.new(
            _session_signing_key(),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        supplied_signature = base64.urlsafe_b64decode(
            encoded_signature + "=" * (-len(encoded_signature) % 4)
        )
        if not hmac.compare_digest(expected_signature, supplied_signature):
            return None

        payload = base64.urlsafe_b64decode(
            encoded_payload + "=" * (-len(encoded_payload) % 4)
        ).decode("ascii")
        user_id, expires_at = (int(value) for value in payload.split(":"))
    except (ValueError, UnicodeDecodeError, HTTPException):
        return None

    current_time = int(time.time()) if now is None else now
    if user_id <= 0 or expires_at <= current_time:
        return None
    return user_id




async def get_current_panel_user(request: Request) -> dict[str, object]:
    """
    Modo temporal sin inicio de sesión.
    El acceso administrativo está protegido por API_TOKEN.
    """
    return {
        "id": 0,
        "username": "Administrador local",
        "role": "admin",
        "id_conjunto": None,
        "nombre_conjunto": None,
    }




def can_access_panel_route(role: str, method: str, route_path: str) -> bool:
    return role == "admin" or (
        role == "equipos" and (method.upper(), route_path) in EQUIPMENT_PROFILE_ROUTES
    )


async def authorize_panel_route(
    request: Request,
    user: dict[str, object] = Depends(get_current_panel_user),
) -> None:
    route = request.scope.get("route")
    route_path = getattr(route, "path", request.url.path)
    if not can_access_panel_route(
        str(user["role"]),
        request.method,
        route_path,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tu perfil no tiene permiso para esta operación",
        )


async def require_admin(
    user: dict[str, object] = Depends(get_current_panel_user),
) -> dict[str, object]:
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta operación requiere el perfil Admin",
        )
    return user


def require_complex_scope(
    user: dict[str, object],
    id_conjunto: str,
) -> None:
    if user["role"] == "admin":
        return
    if user["role"] != "equipos" or user["id_conjunto"] != id_conjunto:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo puedes administrar equipos de tu conjunto asignado",
        )


def _public_user(user: dict[str, object]) -> dict[str, object]:
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "id_conjunto": user["id_conjunto"],
        "nombre_conjunto": user.get("nombre_conjunto"),
    }


@router.post("/login")
async def login(
    payload: PanelLogin,
    request: Request,
    response: Response,
) -> dict[str, object]:
    username = payload.username.lower()
    async with database_connection() as connection:
        result = await connection.execute(
            """
            SELECT u.id, u.username, u.password_hash, u.role, u.id_conjunto,
                   c.nombre AS nombre_conjunto
            FROM panel_users AS u
            LEFT JOIN conjuntos AS c ON c.id_conjunto = u.id_conjunto
            WHERE LOWER(u.username) = %s AND u.active = TRUE
            """,
            (username,),
        )
        user = await result.fetchone()

    if user is None or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
        )

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=create_session_token(user["id"]),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=request.headers.get("x-forwarded-proto", "http") == "https",
        samesite="lax",
        path="/",
    )
    return _public_user(user)


@router.get("/me")
async def current_user(
    user: dict[str, object] = Depends(get_current_panel_user),
) -> dict[str, object]:
    return _public_user(user)


@router.post("/logout")
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"logged_out": True}


@router.get("/users")
async def list_panel_users(
    _: dict[str, object] = Depends(require_admin),
) -> list[dict[str, object]]:
    async with database_connection() as connection:
        result = await connection.execute(
            """
            SELECT u.id, u.username, u.role, u.id_conjunto,
                   c.nombre AS nombre_conjunto, u.active, u.created_at
            FROM panel_users AS u
            LEFT JOIN conjuntos AS c ON c.id_conjunto = u.id_conjunto
            ORDER BY u.username
            """
        )
        return await result.fetchall()


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_panel_user(
    payload: PanelUserCreate,
    _: dict[str, object] = Depends(require_admin),
) -> dict[str, object]:
    async with database_connection() as connection:
        if payload.role == "equipos":
            result = await connection.execute(
                """
                SELECT id_conjunto
                FROM conjuntos
                WHERE id_conjunto = %s
                FOR KEY SHARE
                """,
                (payload.id_conjunto,),
            )
            if await result.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="El conjunto seleccionado no existe",
                )

        result = await connection.execute(
            """
            INSERT INTO panel_users (username, password_hash, role, id_conjunto)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            RETURNING id, username, role, id_conjunto, active, created_at
            """,
            (
                payload.username,
                hash_password(payload.password),
                payload.role,
                payload.id_conjunto,
            ),
        )
        user = await result.fetchone()
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ese nombre de usuario ya está registrado",
            )
    return user


@router.delete("/users/{user_id}")
async def deactivate_panel_user(
    user_id: int,
    current_user: dict[str, object] = Depends(require_admin),
) -> dict[str, object]:
    if current_user["id"] == user_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No puedes desactivar tu propia cuenta",
        )

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT id, role FROM panel_users WHERE id = %s FOR UPDATE",
                (user_id,),
            )
            target = await cursor.fetchone()
            if target is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Usuario no encontrado",
                )

            if target["role"] == "admin":
                await cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s)",
                    (73248901,),
                )
                await cursor.execute(
                    """
                    SELECT COUNT(*) AS active_admins
                    FROM panel_users
                    WHERE role = 'admin' AND active = TRUE
                    """
                )
                if (await cursor.fetchone())["active_admins"] <= 1:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Debe quedar al menos una cuenta Admin activa",
                    )

            await cursor.execute(
                """
                UPDATE panel_users
                SET active = FALSE
                WHERE id = %s
                RETURNING id, username
                """,
                (user_id,),
            )
            deactivated = await cursor.fetchone()

    return {"deactivated": True, **deactivated}


async def bootstrap_panel_admin() -> None:
    username = os.getenv("PANEL_ADMIN_USERNAME", "").strip().lower()
    password = os.getenv("PANEL_ADMIN_PASSWORD", "")
    if not password:
        return
    if not re.fullmatch(USERNAME_PATTERN, username) or len(password) < 12:
        raise RuntimeError(
            "PANEL_ADMIN_USERNAME and a PANEL_ADMIN_PASSWORD of at least "
            "12 characters are required to bootstrap the initial admin"
        )

    async with database_connection() as connection:
        result = await connection.execute(
            """
            INSERT INTO panel_users (username, password_hash, role)
            VALUES (%s, %s, 'admin')
            ON CONFLICT DO NOTHING
            RETURNING id
            """,
            (username, hash_password(password)),
        )
        created = await result.fetchone()
        if created is not None:
            return

        result = await connection.execute(
            """
            SELECT role FROM panel_users
            WHERE LOWER(username) = %s
            """,
            (username,),
        )
        existing = await result.fetchone()
        if existing is None or existing["role"] != "admin":
            raise RuntimeError(
                "PANEL_ADMIN_USERNAME is already used by a non-admin account"
            )
