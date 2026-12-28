import asyncio
import json
import secrets
import string
import logging
from typing import Any

import psycopg

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from services.ami_client import AMIError
from services.endpoint_monitor import EndpointMonitor

from .utils import (
    EndpointBatchCreate,
    EndpointBatchDelete,
    EndpointCreate,
    EndpointStatusUpdate,
    EndpointUpdate,
    EquipmentCreate,
    EquipmentUpdate,
    InternalEndpointCreate,
    ResidentCreate,
    ResidentUpdate,
    TrunkCreate,
    CallOriginate,
    CallHangup,
)
from ..utils import (
    database_connection,
    generate_endpoint_id,
    generate_next_extension,
    verify_api_key,
)
from ..panel_auth import (
    authorize_panel_route,
    get_current_panel_user,
    require_complex_scope,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/endpoints",
    tags=["endpoints"],
    dependencies=[Depends(verify_api_key), Depends(authorize_panel_route)],
)


def _endpoint_matches_complex_id(endpoint: dict[str, Any]) -> bool:
    endpoint_id = endpoint.get("id_cliente")
    id_hex = endpoint.get("id_hex")
    extension = endpoint.get("extension")

    return (
        isinstance(endpoint_id, str)
        and isinstance(id_hex, str)
        and isinstance(extension, str)
        and endpoint_id == f"{id_hex}K{extension}"
    )


async def _insert_client_endpoint(
    cursor,
    *,
    id_conjunto: str,
    extension: str,
    id_cliente: str,
    id_equipo: str | None,
    transport: str,
    context: str,
    password: str,
    max_contacts: int,
    tipo: str = "client",
    id_residente: str | None = None,
    id_unidad_habitacional: str | None = None,
    nombres: str | None = None,
    apellidos: str | None = None,
) -> dict[str, str | None] | None:
    if id_equipo is not None:
        await cursor.execute(
            """
            SELECT id_equipo
            FROM equipos
            WHERE id_equipo = %s AND id_conjunto = %s
            FOR UPDATE
            """,
            (id_equipo, id_conjunto),
        )
        if await cursor.fetchone() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Equipment not found in the selected complex",
            )

        await cursor.execute(
            """
            SELECT id FROM endpoint_info
            WHERE id_equipo = %s AND id_conjunto = %s
            """,
            (id_equipo, id_conjunto),
        )
        if await cursor.fetchone() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Equipment is already assigned to an extension",
            )

    if id_residente is not None:
        if nombres is None and apellidos is None:
            await cursor.execute(
                """
                SELECT id_residente
                FROM residentes
                WHERE id_residente = %s AND id_conjunto = %s
                FOR UPDATE
                """,
                (id_residente, id_conjunto),
            )
            if await cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Resident not found in the selected complex",
                )
        else:
            if not nombres or not apellidos:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Resident names must be provided together",
                )
            await _upsert_resident(
                cursor,
                id_residente=id_residente,
                id_conjunto=id_conjunto,
                nombres=nombres,
                apellidos=apellidos,
                id_unidad_habitacional=id_unidad_habitacional,
            )

    await cursor.execute(
        "SELECT id, auth, aors FROM ps_endpoints WHERE id = %s FOR UPDATE",
        (id_cliente,),
    )
    existing_endpoint = await cursor.fetchone()
    if existing_endpoint is not None:
        await cursor.execute(
            """
            SELECT
                (SELECT username FROM ps_auths WHERE id = %s) AS auth_username,
                EXISTS (SELECT 1 FROM ps_auths WHERE id = %s) AS has_auth,
                EXISTS (SELECT 1 FROM ps_aors WHERE id = %s) AS has_aor
            """,
            (
                existing_endpoint["auth"],
                existing_endpoint["auth"],
                existing_endpoint["aors"],
            ),
        )
        configuration = await cursor.fetchone()
        if not configuration["has_auth"] or not configuration["has_aor"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Existing PJSIP endpoint has an incomplete auth or AOR",
            )

        await _insert_endpoint_info(
            cursor,
            id_cliente=id_cliente,
            id_equipo=id_equipo,
            id_residente=id_residente,
            id_conjunto=id_conjunto,
            extension=extension,
            tipo=tipo,
        )
        return {"auth_username": configuration["auth_username"]}

    is_ws = transport == "ws"
    transport_name = "transport-ws" if is_ws else "transport-udp"
    callerid = f"<{extension}>"

    await cursor.execute(
        """
        INSERT INTO ps_endpoints (
            id, transport, aors, auth, context, callerid,
            disallow, allow, direct_media, dtmf_mode, rtp_symmetric,
            force_rport, rewrite_contact, identify_by, send_rpid, send_pai,
            ice_support, webrtc, use_avpf, dtls_auto_generate_cert,
            media_use_received_transport, rtcp_mux, media_encryption, dtls_verify, dtls_setup
        ) VALUES (
            %s, %s, %s, %s, %s, %s,
            'all', 'ulaw,alaw', 'no', 'rfc4733',
            'yes', 'yes', 'yes', 'username,auth_username', 'yes', 'yes',
            %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        """,
        (
            id_cliente,
            transport_name,
            id_cliente,
            id_cliente,
            context,
            callerid,
            "yes" if is_ws else "no",
            "yes" if is_ws else "no",
            "yes" if is_ws else "no",
            "yes" if is_ws else "no",
            "yes" if is_ws else "no",
            "yes" if is_ws else "no",
            "dtls" if is_ws else None,
            "fingerprint" if is_ws else None,
            "actpass" if is_ws else None,
        ),
    )
    await cursor.execute(
        """
        INSERT INTO ps_aors (id, max_contacts, qualify_frequency, remove_existing)
        VALUES (%s, %s, 60, 'yes')
        """,
        (id_cliente, max_contacts),
    )
    await cursor.execute(
        """
        INSERT INTO ps_auths (id, auth_type, username, password)
        VALUES (%s, 'userpass', %s, %s)
        """,
        (id_cliente, id_cliente, password),
    )
    await _insert_endpoint_info(
        cursor,
        id_cliente=id_cliente,
        id_equipo=id_equipo,
        id_residente=id_residente,
        id_conjunto=id_conjunto,
        extension=extension,
        tipo=tipo,
    )
    return None


async def _insert_endpoint_info(
    cursor,
    *,
    id_cliente: str,
    id_equipo: str | None,
    id_residente: str | None,
    id_conjunto: str,
    extension: str,
    tipo: str,
) -> None:
    await cursor.execute(
        """
        INSERT INTO endpoint_info (
            id_cliente, id_equipo, id_residente, id_conjunto, extension
        )
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (id_cliente, id_equipo, id_residente, id_conjunto, extension),
    )
    endpoint_info_id = (await cursor.fetchone())["id"]
    await cursor.execute(
        """
        INSERT INTO endpoint_status (id, tipo, estado)
        VALUES (%s, %s, TRUE)
        """,
        (endpoint_info_id, tipo),
    )


async def _upsert_resident(
    cursor,
    *,
    id_residente: str,
    id_conjunto: str,
    nombres: str,
    apellidos: str,
    id_unidad_habitacional: str | None,
) -> None:
    await cursor.execute(
        """
        INSERT INTO residentes (
            id_residente, nombres, apellidos, id_conjunto,
            id_unidad_habitacional
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (id_residente, id_conjunto) DO UPDATE
        SET nombres = EXCLUDED.nombres,
            apellidos = EXCLUDED.apellidos,
            id_unidad_habitacional = EXCLUDED.id_unidad_habitacional
        RETURNING id_residente
        """,
        (
            id_residente,
            nombres,
            apellidos,
            id_conjunto,
            id_unidad_habitacional,
        ),
    )
    if await cursor.fetchone() is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Resident is already assigned to another complex",
        )


async def _delete_endpoint_sip_config(cursor, id_clientes: list[str]) -> None:
    if not id_clientes:
        return

    # Eliminar contactos asociados a los endpoints administrados.
    await cursor.execute(
        """
        DELETE FROM ps_contacts
        WHERE endpoint = ANY(%s)
        """,
        (id_clientes,),
    )

    # Eliminar autenticaciones que ya no estén siendo utilizadas.
    await cursor.execute(
        """
        DELETE FROM ps_auths AS pa
        WHERE pa.id IN (
            SELECT pe.auth
            FROM ps_endpoints AS pe
            WHERE pe.id = ANY(%s)
              AND pe.auth IS NOT NULL
            UNION
            SELECT pe.outbound_auth
            FROM ps_endpoints AS pe
            WHERE pe.id = ANY(%s)
              AND pe.outbound_auth IS NOT NULL
        )
        AND NOT EXISTS (
            SELECT 1
            FROM ps_endpoints AS other
            WHERE other.id <> ALL(%s)
              AND (
                  other.auth = pa.id
                  OR other.outbound_auth = pa.id
              )
        )
        """,
        (id_clientes, id_clientes, id_clientes),
    )

    # Eliminar AOR que ya no estén siendo utilizados.
    await cursor.execute(
        """
        DELETE FROM ps_aors AS pa
        WHERE pa.id IN (
            SELECT pe.aors
            FROM ps_endpoints AS pe
            WHERE pe.id = ANY(%s)
              AND pe.aors IS NOT NULL
        )
        AND NOT EXISTS (
            SELECT 1
            FROM ps_endpoints AS other
            WHERE other.id <> ALL(%s)
              AND other.aors = pa.id
        )
        """,
        (id_clientes, id_clientes),
    )

    # Finalmente eliminar las definiciones de los endpoints.
    await cursor.execute(
        """
        DELETE FROM ps_endpoints
        WHERE id = ANY(%s)
        """,
        (id_clientes,),
    )

@router.get("/list")
async def list_endpoints() -> list[dict[str, object]]:
    async with database_connection() as connection:
        result = await connection.execute("""
            SELECT id, transport, aors, auth, outbound_auth, context, callerid,
                   webrtc, media_encryption
            FROM ps_endpoints
            ORDER BY id
            """)
        return await result.fetchall()


@router.get("/residentes")
async def list_residents(
    id_conjunto: str | None = Query(default=None, min_length=1, max_length=40),
) -> list[dict[str, object]]:
    async with database_connection() as connection:
        if id_conjunto is None:
            result = await connection.execute(
                """
                SELECT r.id_residente, r.nombres, r.apellidos,
                       r.id_conjunto, c.nombre AS nombre_conjunto,
                       r.id_unidad_habitacional,
                       COUNT(ei.id)::INTEGER AS extensiones_asociadas
                FROM residentes AS r
                JOIN conjuntos AS c ON c.id_conjunto = r.id_conjunto
                LEFT JOIN endpoint_info AS ei
                    ON ei.id_residente = r.id_residente
                    AND ei.id_conjunto = r.id_conjunto
                GROUP BY r.id, c.nombre
                ORDER BY c.nombre, r.apellidos, r.nombres, r.id_residente
                """
            )
        else:
            result = await connection.execute(
                """
                SELECT r.id_residente, r.nombres, r.apellidos,
                       r.id_conjunto, c.nombre AS nombre_conjunto,
                       r.id_unidad_habitacional,
                       COUNT(ei.id)::INTEGER AS extensiones_asociadas
                FROM residentes AS r
                JOIN conjuntos AS c ON c.id_conjunto = r.id_conjunto
                LEFT JOIN endpoint_info AS ei
                    ON ei.id_residente = r.id_residente
                    AND ei.id_conjunto = r.id_conjunto
                WHERE r.id_conjunto = %s
                GROUP BY r.id, c.nombre
                ORDER BY r.apellidos, r.nombres, r.id_residente
                """,
                (id_conjunto,),
            )
        return await result.fetchall()


@router.post("/residentes", status_code=status.HTTP_201_CREATED)
async def create_resident(
    payload: ResidentCreate,
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT id FROM conjuntos WHERE id_conjunto = %s FOR UPDATE",
                (payload.id_conjunto,),
            )
            if await cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Complex not found",
                )
            await cursor.execute(
                """
                INSERT INTO residentes (
                    id_residente, nombres, apellidos, id_conjunto,
                    id_unidad_habitacional
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id_residente, nombres, apellidos, id_conjunto,
                          id_unidad_habitacional
                """,
                (
                    payload.id_residente,
                    payload.nombres,
                    payload.apellidos,
                    payload.id_conjunto,
                    payload.id_unidad_habitacional,
                ),
            )
            return await cursor.fetchone()


@router.patch("/residentes/{id_residente}")
async def update_resident(
    id_residente: str,
    payload: ResidentUpdate,
    id_conjunto: str = Query(..., min_length=1, max_length=40),
) -> dict[str, object]:
    updates = payload.model_dump(exclude_unset=True)
    assignments = ", ".join(f"{field} = %s" for field in updates)
    async with database_connection() as connection:
        result = await connection.execute(
            f"""
            UPDATE residentes
            SET {assignments}
            WHERE id_residente = %s AND id_conjunto = %s
            RETURNING id_residente, nombres, apellidos, id_conjunto,
                      id_unidad_habitacional
            """,
            list(updates.values()) + [id_residente, id_conjunto],
        )
        resident = await result.fetchone()
        if resident is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Resident not found",
            )
        return resident


@router.delete("/residentes/{id_residente}")
async def delete_resident(
    id_residente: str,
    id_conjunto: str = Query(..., min_length=1, max_length=40),
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT id_residente
                FROM residentes
                WHERE id_residente = %s AND id_conjunto = %s
                FOR UPDATE
                """,
                (id_residente, id_conjunto),
            )
            resident = await cursor.fetchone()
            if resident is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Resident not found",
                )
            await cursor.execute(
                """
                SELECT id FROM endpoint_info
                WHERE id_residente = %s AND id_conjunto = %s
                """,
                (id_residente, id_conjunto),
            )
            if await cursor.fetchone() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Resident is assigned to an extension",
                )
            await cursor.execute(
                """
                DELETE FROM residentes
                WHERE id_residente = %s AND id_conjunto = %s
                """,
                (id_residente, id_conjunto),
            )
    return {
        "deleted": True,
        "id_residente": id_residente,
        "id_conjunto": id_conjunto,
    }


@router.get("/equipos")
async def list_equipment(
    id_conjunto: str | None = Query(default=None, min_length=1, max_length=40),
    current_user: dict[str, object] = Depends(get_current_panel_user),
) -> list[dict[str, object]]:
    if current_user["role"] == "equipos":
        assigned_complex = current_user["id_conjunto"]
        if id_conjunto is not None:
            require_complex_scope(current_user, id_conjunto)
        id_conjunto = str(assigned_complex)

    async with database_connection() as connection:
        if id_conjunto is None:
            result = await connection.execute(
                """
                SELECT e.id_equipo, e.nombre, e.detalle, e.id_conjunto,
                       c.nombre AS nombre_conjunto,
                       (ei.id IS NOT NULL) AS asignado,
                       ei.id_cliente
                FROM equipos AS e
                JOIN conjuntos AS c ON c.id_conjunto = e.id_conjunto
                LEFT JOIN endpoint_info AS ei
                    ON ei.id_equipo = e.id_equipo
                    AND ei.id_conjunto = e.id_conjunto
                ORDER BY c.nombre, e.nombre, e.id_equipo
                """
            )
        else:
            result = await connection.execute(
                """
                SELECT e.id_equipo, e.nombre, e.detalle, e.id_conjunto,
                       c.nombre AS nombre_conjunto,
                       (ei.id IS NOT NULL) AS asignado,
                       ei.id_cliente
                FROM equipos AS e
                JOIN conjuntos AS c ON c.id_conjunto = e.id_conjunto
                LEFT JOIN endpoint_info AS ei
                    ON ei.id_equipo = e.id_equipo
                    AND ei.id_conjunto = e.id_conjunto
                WHERE e.id_conjunto = %s
                ORDER BY e.nombre, e.id_equipo
                """,
                (id_conjunto,),
            )
        return await result.fetchall()


@router.post("/equipos", status_code=status.HTTP_201_CREATED)
async def create_equipment(
    payload: EquipmentCreate,
    current_user: dict[str, object] = Depends(get_current_panel_user),
) -> dict[str, object]:
    require_complex_scope(current_user, payload.id_conjunto)

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT id FROM conjuntos WHERE id_conjunto = %s FOR UPDATE",
                (payload.id_conjunto,),
            )
            if await cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Complex not found",
                )
            await cursor.execute(
                """
                INSERT INTO equipos (id_equipo, nombre, detalle, id_conjunto)
                VALUES (%s, %s, %s, %s)
                RETURNING id_equipo, nombre, detalle, id_conjunto
                """,
                (
                    payload.id_equipo,
                    payload.nombre,
                    payload.detalle,
                    payload.id_conjunto,
                ),
            )
            return await cursor.fetchone()


@router.patch("/equipos/{id_equipo}")
async def update_equipment(
    id_equipo: str,
    payload: EquipmentUpdate,
    id_conjunto: str = Query(..., min_length=1, max_length=40),
    current_user: dict[str, object] = Depends(get_current_panel_user),
) -> dict[str, object]:
    require_complex_scope(current_user, id_conjunto)
    updates = payload.model_dump(exclude_unset=True)
    columns = {"nombre": "nombre", "detalle": "detalle"}
    assignments = ", ".join(f"{columns[field]} = %s" for field in updates)

    async with database_connection() as connection:
        result = await connection.execute(
            f"""
            UPDATE equipos
            SET {assignments}
            WHERE id_equipo = %s AND id_conjunto = %s
            RETURNING id_equipo, nombre, detalle, id_conjunto
            """,
            list(updates.values()) + [id_equipo, id_conjunto],
        )
        equipment = await result.fetchone()
        if equipment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Equipment not found",
            )
        return equipment


@router.delete("/equipos/{id_equipo}")
async def delete_equipment(
    id_equipo: str,
    id_conjunto: str = Query(..., min_length=1, max_length=40),
    current_user: dict[str, object] = Depends(get_current_panel_user),
) -> dict[str, object]:
    require_complex_scope(current_user, id_conjunto)

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT id_equipo FROM equipos
                WHERE id_equipo = %s AND id_conjunto = %s
                FOR UPDATE
                """,
                (id_equipo, id_conjunto),
            )
            if await cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Equipment not found",
                )
            await cursor.execute(
                """
                SELECT id FROM endpoint_info
                WHERE id_equipo = %s AND id_conjunto = %s
                """,
                (id_equipo, id_conjunto),
            )
            if await cursor.fetchone() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Equipment is assigned to an extension",
                )
            await cursor.execute(
                """
                DELETE FROM equipos
                WHERE id_equipo = %s AND id_conjunto = %s
                """,
                (id_equipo, id_conjunto),
            )
    return {
        "deleted": True,
        "id_equipo": id_equipo,
        "id_conjunto": id_conjunto,
    }


@router.get("/trunks")
async def list_trunks() -> list[dict[str, object]]:
    async with database_connection() as connection:
        result = await connection.execute("""
            SELECT pe.id, pe.transport, pe.context, pe.from_user,
                   pe.trust_id_outbound, pa.username, pa.auth_type,
                   aor.max_contacts
            FROM ps_endpoints AS pe
            LEFT JOIN ps_auths AS pa ON pa.id = pe.auth
            LEFT JOIN ps_aors AS aor ON aor.id = pe.aors
            WHERE pe.trust_id_outbound = 'yes'
            ORDER BY pe.id
            """)
        return await result.fetchall()
    

@router.get("/monitor")
async def monitor_endpoints(request: Request) -> dict[str, object]:
    """
    Devuelve el estado administrativo de los endpoints,
    su estado SIP informado por Asterisk y los canales activos.

    Utiliza la conexión AMI persistente de FastAPI.
    No modifica configuraciones.
    """

    # 1. Comprobar la conexión AMI persistente.
    ami = getattr(request.app.state, "ami", None)

    if ami is None or not ami.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AMI no está conectado",
        )

    # 2. Obtener el snapshot de Asterisk.
    try:
        monitor = EndpointMonitor(ami)
        snapshot = await monitor.get_snapshot()

    except AMIError:
        logger.exception("Error consultando el monitor AMI")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible obtener el estado de Asterisk mediante AMI",
        )

    # 3. Consultar información administrativa y configuración SIP.
    async with database_connection() as connection:
        result = await connection.execute(
            """
            SELECT
                ei.id AS endpoint_info_id,
                ei.id_conjunto,
                ic.id_hex,
                ic.nombre AS nombre_conjunto,
                ei.extension,
                ei.id_cliente,
                ei.id_equipo,
                eq.nombre AS nombre_equipo,
                eq.detalle AS detalle_equipo,
                ei.id_residente,
                re.nombres,
                re.apellidos,
                re.id_unidad_habitacional,
                es.tipo,
                es.estado AS estado_administrativo,
                es.fecha_actualizacion,
                ep.transport,
                ep.context,
                ep.allow,
                ep.callerid,
                ep.webrtc,
                ep.media_encryption,
                au.username AS sip_username,
                au.auth_type,
                ar.max_contacts,
                ar.remove_existing
            FROM endpoint_info AS ei
            LEFT JOIN conjuntos AS ic
                ON ic.id_conjunto = ei.id_conjunto
            LEFT JOIN residentes AS re
                ON re.id_residente = ei.id_residente
                AND re.id_conjunto = ei.id_conjunto
            LEFT JOIN equipos AS eq
                ON eq.id_equipo = ei.id_equipo
                AND eq.id_conjunto = ei.id_conjunto
            LEFT JOIN endpoint_status AS es
                ON es.id = ei.id
            LEFT JOIN ps_endpoints AS ep
                ON ep.id = ei.id_cliente
            LEFT JOIN ps_auths AS au
                ON au.id = ep.auth
            LEFT JOIN ps_aors AS ar
                ON ar.id = ep.aors
            ORDER BY ei.id
            """
        )

        database_endpoints = await result.fetchall()

    # 4. Indexar los resultados AMI por identificador PJSIP.
    ami_endpoints = {
        endpoint.get("ObjectName"): endpoint
        for endpoint in snapshot["endpoints"]
        if endpoint.get("ObjectName")
    }

    contacts_by_endpoint: dict[str, list[dict[str, str]]] = {}

    for contact in snapshot["contacts"]:
        endpoint_id = contact.get("Endpoint")

        if endpoint_id:
            contacts_by_endpoint.setdefault(endpoint_id, []).append(contact)

    # 5. Combinar PostgreSQL y AMI.
    # La unión permite mostrar endpoints administrativos y endpoints
    # configurados directamente en Asterisk.

    database_by_endpoint = {
        row["id_cliente"]: row
        for row in database_endpoints
        if row["id_cliente"]
    }

    all_endpoint_ids = (
        set(database_by_endpoint.keys())
        | set(ami_endpoints.keys())
    )

    endpoints = []

    for endpoint_id in sorted(all_endpoint_ids):

        database_endpoint = database_by_endpoint.get(endpoint_id)
        ami_endpoint = ami_endpoints.get(endpoint_id)
        contacts = contacts_by_endpoint.get(endpoint_id, [])

        # Estado de registro SIP basado en los contactos AMI.
        
        # Separar registro SIP de alcanzabilidad del contacto.
        if ami_endpoint is None:
            registration_status = "not_found"
            reachability_status = "unknown"

        elif not contacts:
            registration_status = "unregistered"
            reachability_status = "no_contact"

        else:
            registration_status = "registered"

            contact_statuses = {
                contact.get("Status", "").strip().lower()
                for contact in contacts
            }

            if contact_statuses.intersection({"reachable", "avail"}):
                reachability_status = "reachable"
            elif "unreachable" in contact_statuses:
                reachability_status = "unreachable"
            else:
                reachability_status = "unknown"


        # Información administrativa.
        administrative = None
        sip_configuration = None

        if database_endpoint is not None:
            administrative = {
                "id": database_endpoint["endpoint_info_id"],
                "id_conjunto": database_endpoint["id_conjunto"],
                "id_hex": database_endpoint["id_hex"],
                "nombre_conjunto": database_endpoint["nombre_conjunto"],
                "extension": database_endpoint["extension"],
                "id_cliente": endpoint_id,
                "id_equipo": database_endpoint["id_equipo"],
                "nombre_equipo": database_endpoint["nombre_equipo"],
                "detalle_equipo": database_endpoint["detalle_equipo"],
                "id_residente": database_endpoint["id_residente"],
                "nombres": database_endpoint["nombres"],
                "apellidos": database_endpoint["apellidos"],
                "id_unidad_habitacional": (
                    database_endpoint["id_unidad_habitacional"]
                ),
                "tipo": database_endpoint["tipo"],
                "enabled": database_endpoint["estado_administrativo"],
                "fecha_actualizacion": (
                    database_endpoint["fecha_actualizacion"]
                ),
            }

            sip_configuration = {
                "transport": database_endpoint["transport"],
                "context": database_endpoint["context"],
                "allow": database_endpoint["allow"],
                "callerid": database_endpoint["callerid"],
                "webrtc": database_endpoint["webrtc"],
                "media_encryption": (
                    database_endpoint["media_encryption"]
                ),
                "username": database_endpoint["sip_username"],
                "auth_type": database_endpoint["auth_type"],
                "max_contacts": database_endpoint["max_contacts"],
                "remove_existing": (
                    database_endpoint["remove_existing"]
                ),
            }

        endpoints.append({
            "endpoint_id": endpoint_id,
            "administrative": administrative,
            "sip_configuration": sip_configuration,
            "asterisk": {
                "found": ami_endpoint is not None,
                "reachability_status": reachability_status,
                "registration_status": registration_status,
                "device_state": (
                    ami_endpoint.get("DeviceState")
                    if ami_endpoint else None
                ),
                "active_channels": (
                    ami_endpoint.get("ActiveChannels")
                    if ami_endpoint else None
                ),
            },
            "contacts": contacts,
        })

    # 6. Respuesta consolidada.
    return {
        "ami_connected": snapshot["ami_connected"],
        "summary": {
            "total_endpoints_database": len(database_endpoints),
            "total_endpoints_ami": snapshot["summary"]["total_endpoints"],
            "total_endpoints_combined": len(endpoints),
            "total_contacts": snapshot["summary"]["total_contacts"],
            "active_channels": snapshot["summary"]["active_channels"],
            "total_calls": snapshot["summary"]["total_calls"],
        },

        "endpoints": endpoints,
        "channels": snapshot["channels"],
        "calls": snapshot["calls"],
    }

@router.get("/events")
async def stream_ami_events(request: Request) -> StreamingResponse:
    processors = [
        processor
        for processor in (
            getattr(request.app.state, "ami_event_processor", None),
            getattr(request.app.state, "ari_event_processor", None),
        )
        if processor is not None
    ]
    if not processors:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No hay procesadores de eventos AMI o ARI disponibles",
        )

    subscriptions = [
        (processor, processor.subscribe())
        for processor in processors
    ]

    async def event_stream():
        try:
            yield "event: ready\ndata: {}\n\n"
            while not await request.is_disconnected():
                waiters = {
                    asyncio.create_task(queue.get()): queue
                    for _, queue in subscriptions
                }
                try:
                    await asyncio.wait(
                        waiters,
                        timeout=20,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    for task in waiters:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(
                        *waiters,
                        return_exceptions=True,
                    )
                done = {
                    task
                    for task in waiters
                    if task.done() and not task.cancelled()
                }

                if await request.is_disconnected():
                    break

                if not done:
                    yield ": keep-alive\n\n"
                    continue

                for task in done:
                    event = task.result()
                    yield (
                        f"event: {event['type']}\n"
                        f"data: {json.dumps(event)}\n\n"
                    )
        finally:
            for processor, queue in subscriptions:
                processor.unsubscribe(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

@router.delete("/trunks/{id_cliente}")
async def delete_trunk(id_cliente: str) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT id
                FROM ps_endpoints
                WHERE id = %s AND trust_id_outbound = 'yes'
                FOR UPDATE
                """,
                (id_cliente,),
            )
            trunk = await cursor.fetchone()

            if trunk is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Trunk not found",
                )

            await _delete_endpoint_sip_config(cursor, [id_cliente])

    return {"deleted": True, "id_cliente": trunk["id"]}

@router.delete("/batch")
async def delete_endpoint_batch(
    payload: EndpointBatchDelete,
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT ei.id_cliente, ei.id_conjunto, ei.extension
                FROM endpoint_info AS ei
                JOIN endpoint_status AS es ON es.id = ei.id
                WHERE ei.id_cliente = ANY(%s) AND es.tipo = 'client'
                ORDER BY ei.id
                FOR UPDATE OF ei
                """,
                (payload.id_clientes,),
            )
            endpoints = await cursor.fetchall()
            found_ids = {endpoint["id_cliente"] for endpoint in endpoints}
            missing_ids = [
                id_cliente
                for id_cliente in payload.id_clientes
                if id_cliente not in found_ids
            ]
            if missing_ids:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "message": "Some client endpoints were not found",
                        "id_clientes": missing_ids,
                    },
                )

            await _delete_endpoint_sip_config(cursor, payload.id_clientes)

            await cursor.execute(
                "DELETE FROM endpoint_info WHERE id_cliente = ANY(%s)",
                (payload.id_clientes,),
            )

    return {
        "deleted": len(endpoints),
        "endpoints": endpoints,
    }


@router.delete("/{id_cliente}")
async def delete_endpoint(id_cliente: str) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT ei.id, ei.id_conjunto, ei.extension, es.tipo
                FROM endpoint_info AS ei
                JOIN endpoint_status AS es ON es.id = ei.id
                WHERE ei.id_cliente = %s
                  AND es.tipo IN ('client', 'internal')
                FOR UPDATE OF ei
                """,
                (id_cliente,),
            )
            endpoint = await cursor.fetchone()
            if endpoint is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Endpoint not found",
                )


            await _delete_endpoint_sip_config(cursor, [id_cliente])

            await cursor.execute(
                "DELETE FROM endpoint_info WHERE id_cliente = %s",
                (id_cliente,),
            )

    return {
        "deleted": True,
        "id_cliente": id_cliente,
        "id_conjunto": endpoint["id_conjunto"],
        "extension": endpoint["extension"],
    }


@router.patch("/{id_cliente}/status")
async def update_endpoint_status(
    id_cliente: str,
    payload: EndpointStatusUpdate,
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                UPDATE endpoint_status AS es
                SET estado = %s, fecha_actualizacion = NOW()
                FROM endpoint_info AS ei
                WHERE es.id = ei.id AND ei.id_cliente = %s
                RETURNING ei.id_cliente, es.tipo, es.estado, es.fecha_actualizacion
                """,
                (payload.estado, id_cliente),
            )
            row = await cursor.fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Endpoint status not found",
                )
            return row


@router.patch("/{id_cliente}")
async def update_endpoint(
    id_cliente: str,
    payload: EndpointUpdate,
) -> dict[str, object]:
    updates = payload.model_dump(exclude_unset=True)

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT ei.id, ei.id_conjunto, ei.extension, ei.id_equipo,
                       ei.id_residente
                FROM endpoint_info AS ei
                JOIN endpoint_status AS es ON es.id = ei.id
                WHERE ei.id_cliente = %s
                FOR UPDATE OF ei, es
                """,
                (id_cliente,),
            )
            endpoint = await cursor.fetchone()
            if endpoint is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Endpoint not found",
                )

            await cursor.execute(
                """
                SELECT pe.id, pe.auth, pe.aors
                FROM ps_endpoints AS pe
                WHERE pe.id = %s
                """,
                (id_cliente,),
            )
            sip_endpoint = await cursor.fetchone()
            if sip_endpoint is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Client endpoint has an incomplete PJSIP configuration",
                )

            resident_id = updates.get(
                "id_residente",
                endpoint["id_residente"],
            )
            if "id_residente" in updates and resident_id is not None:
                await cursor.execute(
                    """
                    SELECT id_residente, nombres, apellidos
                    FROM residentes
                    WHERE id_residente = %s AND id_conjunto = %s
                    FOR UPDATE
                    """,
                    (resident_id, endpoint["id_conjunto"]),
                )
                resident = await cursor.fetchone()
                if resident is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Resident not found in the selected complex",
                    )

            if "id_equipo" in updates and updates["id_equipo"] is not None:
                await cursor.execute(
                    """
                    SELECT id_equipo
                    FROM equipos
                    WHERE id_equipo = %s AND id_conjunto = %s
                    FOR UPDATE
                    """,
                    (updates["id_equipo"], endpoint["id_conjunto"]),
                )
                if await cursor.fetchone() is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Equipment not found in the selected complex",
                    )
                await cursor.execute(
                    """
                    SELECT id
                    FROM endpoint_info
                    WHERE id_equipo = %s
                      AND id_conjunto = %s
                      AND id <> %s
                    """,
                    (
                        updates["id_equipo"],
                        endpoint["id_conjunto"],
                        endpoint["id"],
                    ),
                )
                if await cursor.fetchone() is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Equipment is already assigned to another extension",
                    )

            if "id_equipo" in updates or "id_residente" in updates:
                await cursor.execute(
                    """
                    UPDATE endpoint_info
                    SET id_equipo = %s, id_residente = %s
                    WHERE id = %s
                    """,
                    (
                        updates.get("id_equipo", endpoint["id_equipo"]),
                        resident_id,
                        endpoint["id"],
                    ),
                )

            endpoint_updates: dict[str, object] = {}
            if "context" in updates:
                endpoint_updates["context"] = updates["context"]
            if "transport" in updates:
                is_ws = updates["transport"] == "ws"
                endpoint_updates.update(
                    {
                        "transport": (
                            "transport-ws" if is_ws else "transport-udp"
                        ),
                        "ice_support": "yes" if is_ws else "no",
                        "webrtc": "yes" if is_ws else "no",
                        "use_avpf": "yes" if is_ws else "no",
                        "dtls_auto_generate_cert": "yes" if is_ws else "no",
                        "media_use_received_transport": (
                            "yes" if is_ws else "no"
                        ),
                        "rtcp_mux": "yes" if is_ws else "no",
                        "media_encryption": "dtls" if is_ws else None,
                        "dtls_verify": "fingerprint" if is_ws else None,
                        "dtls_setup": "actpass" if is_ws else None,
                    }
                )
            if endpoint_updates:
                assignments = ", ".join(
                    f"{column} = %s" for column in endpoint_updates
                )
                await cursor.execute(
                    f"UPDATE ps_endpoints SET {assignments} WHERE id = %s",
                    list(endpoint_updates.values()) + [id_cliente],
                )

            if "max_contacts" in updates:
                if not sip_endpoint["aors"]:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Client endpoint has no AOR configured",
                    )
                await cursor.execute(
                    "UPDATE ps_aors SET max_contacts = %s WHERE id = %s",
                    (updates["max_contacts"], sip_endpoint["aors"]),
                )

            await cursor.execute(
                """
                SELECT ei.id_cliente, ei.id_conjunto, ei.extension,
                       ei.id_equipo, eq.nombre AS nombre_equipo,
                       ei.id_residente, re.nombres, re.apellidos,
                       re.id_unidad_habitacional, pe.transport, pe.context,
                       pe.callerid, ar.max_contacts
                FROM endpoint_info AS ei
                JOIN ps_endpoints AS pe ON pe.id = ei.id_cliente
                JOIN equipos AS eq
                    ON eq.id_equipo = ei.id_equipo
                    AND eq.id_conjunto = ei.id_conjunto
                LEFT JOIN residentes AS re
                    ON re.id_residente = ei.id_residente
                    AND re.id_conjunto = ei.id_conjunto
                LEFT JOIN ps_aors AS ar ON ar.id = pe.aors
                WHERE ei.id_cliente = %s
                """,
                (id_cliente,),
            )
            updated_endpoint = await cursor.fetchone()

    return {
        "id_cliente": updated_endpoint["id_cliente"],
        "id_conjunto": updated_endpoint["id_conjunto"],
        "extension": updated_endpoint["extension"],
        "administrative": {
            "nombres": updated_endpoint["nombres"],
            "apellidos": updated_endpoint["apellidos"],
            "id_unidad_habitacional": updated_endpoint[
                "id_unidad_habitacional"
            ],
            "id_residente": updated_endpoint["id_residente"],
            "id_equipo": updated_endpoint["id_equipo"],
            "nombre_equipo": updated_endpoint["nombre_equipo"],
        },
        "sip_configuration": {
            "transport": (
                "ws"
                if updated_endpoint["transport"] == "transport-ws"
                else "udp"
            ),
            "context": updated_endpoint["context"],
            "max_contacts": updated_endpoint["max_contacts"],
        },
        "updated": sorted(updates),
    }


@router.post("/create/internal", status_code=201)
async def create_internal_endpoint(
    payload: InternalEndpointCreate,
) -> dict[str, object]:
    password = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT id_conjunto FROM conjuntos WHERE id_hex = %s FOR UPDATE",
                ("0000",),
            )
            internal_complex = await cursor.fetchone()
            if internal_complex is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Internal complex (id_hex=0000) is not configured",
                )

            id_cliente = await generate_endpoint_id(
                cursor,
                internal_complex["id_conjunto"],
                payload.extension,
                "K",
            )
            existing_config = await _insert_client_endpoint(
                cursor,
                id_conjunto=internal_complex["id_conjunto"],
                extension=payload.extension,
                id_cliente=id_cliente,
                id_equipo=payload.id_equipo,
                transport=payload.transport,
                context=payload.context,
                password=password,
                max_contacts=payload.max_contacts,
                tipo="internal",
            )

    result: dict[str, object] = {
        "id": id_cliente,
        "id_cliente": id_cliente,
        "id_conjunto": internal_complex["id_conjunto"],
        "extension": payload.extension,
        "transport": payload.transport,
        "context": payload.context,
        "username": (
            existing_config["auth_username"]
            if existing_config is not None
            else id_cliente
        ),
        "status": "existing" if existing_config is not None else "created",
    }
    if existing_config is None:
        result["password"] = password
    return result


@router.post("/create/batch", status_code=201)
async def create_endpoint_batch(
    payload: EndpointBatchCreate,
) -> dict[str, object]:
    alphabet = string.ascii_letters + string.digits
    created_endpoints: list[dict[str, object]] = []
    errors: list[dict[str, str]] = []

    resident_ids = [person.id_residente for person in payload.id_personas]

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            # Bloquear el conjunto para serializar la asignación de extensiones.
            await cursor.execute(
                """
                SELECT id_hex
                FROM conjuntos
                WHERE id_conjunto = %s
                FOR UPDATE
                """,
                (payload.id_conjunto,),
            )
            complex_row = await cursor.fetchone()

            if complex_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Complex not found",
                )

            # Bloqueo por combinación conjunto + residente.
            # El orden estable evita bloqueos cruzados entre lotes.
            for resident_id in sorted(set(resident_ids)):
                await cursor.execute(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtext(%s),
                        hashtext(%s)
                    )
                    """,
                    (payload.id_conjunto, resident_id),
                )

            # Buscar únicamente residentes del conjunto solicitado.
            await cursor.execute(
                """                                
                SELECT
                    ei.id_residente,
                    ei.id_conjunto,
                    ei.id_cliente,
                    ei.extension,
                    ei.id_equipo,
                    re.nombres,
                    re.apellidos,
                    (pe.id IS NOT NULL) AS tiene_endpoint,
                    (pa.id IS NOT NULL) AS tiene_auth,
                    (pso.id IS NOT NULL) AS tiene_aor
                FROM endpoint_info AS ei
                LEFT JOIN residentes AS re
                    ON re.id_residente = ei.id_residente
                    AND re.id_conjunto = ei.id_conjunto
                LEFT JOIN ps_endpoints AS pe
                    ON pe.id = ei.id_cliente
                LEFT JOIN ps_auths AS pa
                    ON pa.id = ei.id_cliente
                LEFT JOIN ps_aors AS pso
                    ON pso.id = ei.id_cliente
                WHERE ei.id_conjunto = %s
                AND ei.id_residente = ANY(%s)

                """,
                (payload.id_conjunto, resident_ids),
            )

            existing_by_resident = {
                row["id_residente"]: row
                for row in await cursor.fetchall()
            }

            # Calcular la siguiente extensión disponible en este conjunto.
            await cursor.execute(
                """
                SELECT extension
                FROM endpoint_info
                WHERE id_conjunto = %s
                  AND extension ~ '^[0-9]+$'
                """,
                (payload.id_conjunto,),
            )

            current_extensions = [
                int(row["extension"])
                for row in await cursor.fetchall()
            ]
            next_extension = max(current_extensions, default=0) + 1

            for person in payload.id_personas:
                existing = existing_by_resident.get(person.id_residente)

                # El residente ya tiene endpoint en ESTE conjunto.
                if existing is not None:

                    if not (
                        existing["tiene_endpoint"]
                        and existing["tiene_auth"]
                        and existing["tiene_aor"]
                    ):
                        errors.append(
                            {
                                "id_residente": person.id_residente,
                                "error": (
                                    "El endpoint existente está incompleto. "
                                    "Requiere revisión administrativa."
                                ),
                            }
                        )
                        continue

                    created_endpoints.append(
                        {
                            "id_residente": person.id_residente,
                            "name": existing["nombres"] or person.name,
                            "last_name": existing["apellidos"] or person.last_name,
                            "id": existing["id_cliente"],
                            "id_conjunto": existing["id_conjunto"],
                            "extension": existing["extension"],
                            "id_equipo": existing["id_equipo"],
                            "username": existing["id_cliente"],
                            "status": "existing",
                        }
                    )
                    continue

                if next_extension > 9999:
                    errors.append(
                        {
                            "id_residente": person.id_residente,
                            "error": (
                                "No quedan extensiones de cuatro dígitos "
                                "disponibles en este conjunto"
                            ),
                        }
                    )
                    continue

                extension = f"{next_extension:04d}"

                id_cliente = (
                    f"{complex_row['id_hex']}"
                    f"{payload.separator}{extension}"
                )

                password = "".join(
                    secrets.choice(alphabet) for _ in range(10)
                )

                try:
                    # Savepoint: permite revertir solo el endpoint que falla.
                    async with connection.transaction():
                        existing_config = await _insert_client_endpoint(
                            cursor,
                            id_conjunto=payload.id_conjunto,
                            extension=extension,
                            id_cliente=id_cliente,
                            id_equipo=person.id_equipo,
                            transport=payload.transport,
                            context=payload.context,
                            password=password,
                            max_contacts=payload.max_contacts,
                            id_residente=person.id_residente,
                            nombres=person.name,
                            apellidos=person.last_name,
                        )

                except HTTPException as error:
                    errors.append(
                        {
                            "id_residente": person.id_residente,
                            "error": str(error.detail),
                        }
                    )
                    continue

                except psycopg.Error as error:
                    logger.exception(
                        "Error creando endpoint en lote. "
                        "Conjunto=%s, tipo=%s",
                        payload.id_conjunto,
                        type(error).__name__,
                    )
                    errors.append(
                        {
                            "id_residente": person.id_residente,
                            "error": "No se pudo crear el endpoint",
                        }
                    )
                    continue

                created_endpoint = {
                    "id_residente": person.id_residente,
                    "name": person.name,
                    "last_name": person.last_name,
                    "id": id_cliente,
                    "id_conjunto": payload.id_conjunto,
                    "extension": extension,
                    "id_equipo": person.id_equipo,
                    "username": (
                        existing_config["auth_username"]
                        if existing_config is not None
                        else id_cliente
                    ),
                    "status": (
                        "existing" if existing_config is not None else "created"
                    ),
                }
                if existing_config is None:
                    created_endpoint["password"] = password
                created_endpoints.append(created_endpoint)

                # Actualizar solo después de crear correctamente.
                next_extension += 1

    return {
        "id_conjunto": payload.id_conjunto,
        "transport": payload.transport,
        "endpoints": created_endpoints,
        "errors": errors,
    }


@router.post("/create/endpoint", status_code=201)
async def create_endpoint(
    payload: EndpointCreate,
) -> dict[str, object]:

    async with database_connection() as connection:
        async with connection.cursor() as cursor:

            # Valida el conjunto y bloquea su fila.
            extension = await generate_next_extension(
                cursor,
                payload.id_conjunto,
            )
            id_cliente = await generate_endpoint_id(
                cursor,
                payload.id_conjunto,
                extension,
                payload.separator,
            )

            # Generar contraseña únicamente para un endpoint nuevo.
            password = "".join(
                secrets.choice(
                    string.ascii_letters + string.digits
                )
                for _ in range(10)
            )

            existing_config = await _insert_client_endpoint(
                cursor,
                id_conjunto=payload.id_conjunto,
                extension=extension,
                id_cliente=id_cliente,
                id_equipo=payload.id_equipo,
                transport=payload.transport,
                context=payload.context,
                password=password,
                max_contacts=payload.max_contacts,
                id_residente=payload.id_residente,
            )

    result: dict[str, object] = {
        "id": id_cliente,
        "id_conjunto": payload.id_conjunto,
        "extension": extension,
        "transport": payload.transport,
        "context": payload.context,
        "auth_username": (
            existing_config["auth_username"]
            if existing_config is not None
            else id_cliente
        ),
        "status": "existing" if existing_config is not None else "created",
    }
    if existing_config is None:
        result["password"] = password
    return result

@router.post("/create/trunk", status_code=201)
async def create_trunk(
    payload: TrunkCreate,
) -> dict[str, object]:
    trunk_id = payload.name
    password = "".join(
        secrets.choice(string.ascii_letters + string.digits)
        for _ in range(10)
    )

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                INSERT INTO ps_endpoints (
                    id, transport, aors, auth, outbound_auth, context, callerid,
                    disallow, allow, direct_media, dtmf_mode, rtp_symmetric,
                    force_rport, rewrite_contact, identify_by, media_encryption,
                    send_rpid, send_pai, trust_id_outbound, from_user
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    'all', 'ulaw,alaw', 'no', 'rfc4733', 'yes',
                    'yes', 'yes', 'username,auth_username', 'no',
                    'yes', 'yes', 'yes', %s
                )
                """,
                (
                    trunk_id,
                    "transport-udp",
                    trunk_id,
                    trunk_id,
                    trunk_id,
                    payload.context,
                    None,
                    trunk_id,
                ),
            )
            await cursor.execute(
                """
                INSERT INTO ps_auths (id, auth_type, username, password)
                VALUES (%s, 'userpass', %s, %s)
                """,
                (trunk_id, trunk_id, password),
            )
            await cursor.execute(
                """
                INSERT INTO ps_aors (id, max_contacts, qualify_frequency, remove_existing)
                VALUES (%s, %s, 60, 'yes')
                """,
                (trunk_id, payload.max_contacts),
            )

    return {
        "id": trunk_id,
        "context": payload.context,
        "username": trunk_id,
        "password": password,
    }
    
@router.get("/calls/active")
async def get_active_calls(request: Request) -> dict[str, object]:
    """
    Devuelve las llamadas activas calculadas a partir de eventos AMI.
    """

    ami = getattr(request.app.state, "ami", None)
    call_manager = getattr(request.app.state, "call_manager", None)

    if ami is None or not ami.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AMI no está conectado",
        )

    if call_manager is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="El gestor de llamadas no está disponible",
        )

    calls = call_manager.get_active_calls()

    return {
        "ami_connected": True,
        "total_calls": len(calls),
        "calls": calls,
    }

@router.get("/calls/history")
async def get_calls_history(request: Request) -> dict[str, object]:
    history_repository = getattr(
        request.app.state,
        "call_history_repository",
        None,
    )

    if history_repository is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="El repositorio del historial de llamadas no está disponible",
        )

    history = await history_repository.list_recent()

    return {
        "total_calls": len(history),
        "calls": history,
    }

@router.post("/originate", status_code=status.HTTP_202_ACCEPTED)
async def originate_call(
    payload: CallOriginate,
    request: Request,
) -> dict[str, object]:
    """
    Origina una llamada:
    1. Asterisk llama a la extensión de origen.
    2. Cuando contesta, ejecuta Dial hacia el destino
       mediante el contexto internal.
    """

    ami = getattr(request.app.state, "ami", None)

    if ami is None or not ami.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AMI no está conectado",
        )

    try:
        # Comprobar que ambas extensiones existan en Asterisk.
        snapshot = await EndpointMonitor(ami).get_snapshot()

        available_endpoints = {
            endpoint.get("ObjectName")
            for endpoint in snapshot["endpoints"]
        }

        if payload.origen not in available_endpoints:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La extensión de origen no existe en Asterisk",
            )

        if payload.destino not in available_endpoints:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La extensión de destino no existe en Asterisk",
            )

        async with database_connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    """
                    SELECT
                        ei.id_cliente,
                        ei.extension,
                        c.id_hex,
                        es.estado
                    FROM endpoint_info ei
                    JOIN conjuntos c ON c.id_conjunto = ei.id_conjunto
                    JOIN endpoint_status es ON es.id = ei.id
                    JOIN ps_endpoints pe ON pe.id = ei.id_cliente
                    WHERE ei.id_cliente IN (%s, %s)
                      AND es.tipo IN ('client', 'internal')
                    """,
                    (payload.origen, payload.destino),
                )
                endpoint_rows = {
                    row["id_cliente"]: row
                    for row in await cursor.fetchall()
                }

        origin = endpoint_rows.get(payload.origen)
        destination = endpoint_rows.get(payload.destino)
        if origin is None or destination is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ambos extremos deben ser extensiones administradas",
            )

        if not (
            _endpoint_matches_complex_id(origin)
            and _endpoint_matches_complex_id(destination)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Las extensiones deben usar el formato id_conjuntoKextension",
            )

        if origin["id_hex"] != destination["id_hex"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No se permiten llamadas entre conjuntos diferentes",
            )

        if not origin["estado"] or not destination["estado"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No se puede llamar desde o hacia una extensión deshabilitada",
            )

        # Comprobar que el origen tenga al menos un contacto SIP.
        origin_contacts = [
            contact
            for contact in snapshot["contacts"]
            if contact.get("Endpoint") == payload.origen
        ]

        if not origin_contacts:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La extensión de origen no está registrada",
            )

        # Originate asíncrono: Success confirma aceptación,
        # no que la llamada haya sido contestada.
        result = await ami.send_action(
            {
                "Action": "Originate",
                "Channel": f"PJSIP/{payload.origen}",
                "Context": "internal",
                "Exten": destination["extension"],
                "Priority": 1,
                "Timeout": payload.timeout * 1000,
                "Async": "true",
            },
            timeout=10,
        )

        response = result[0]

        return {
            "accepted": True,
            "message": "Asterisk aceptó la solicitud de llamada",
            "origen": payload.origen,
            "destino": payload.destino,
            "action_id": response.get("ActionID"),
        }

    except HTTPException:
        raise

    except AMIError:
        logger.exception("Error AMI al originar llamada")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Asterisk no pudo aceptar la solicitud de llamada",
        )

@router.post("/hangup")
async def hangup_call(
    payload: CallHangup,
    request: Request,
) -> dict[str, object]:
    """
    Cuelga un canal PJSIP que figure actualmente
    en la lista de canales activos de Asterisk.
    """

    ami = getattr(request.app.state, "ami", None)

    if ami is None or not ami.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AMI no está conectado",
        )

    try:
        # Verificar que el canal siga activo.
        snapshot = await EndpointMonitor(ami).get_snapshot()

        active_channels = {
            channel.get("Channel")
            for channel in snapshot["channels"]
        }

        if payload.channel not in active_channels:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El canal no existe o la llamada ya terminó",
            )

        result = await ami.send_action(
            {
                "Action": "Hangup",
                "Channel": payload.channel,
            },
            timeout=10,
        )

        response = result[0]

        return {
            "accepted": True,
            "message": "Asterisk aceptó la solicitud para colgar el canal",
            "channel": payload.channel,
            "action_id": response.get("ActionID"),
        }

    except HTTPException:
        raise

    except AMIError:
        logger.exception("Error AMI al colgar canal")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Asterisk no pudo ejecutar la solicitud de colgado",
        )