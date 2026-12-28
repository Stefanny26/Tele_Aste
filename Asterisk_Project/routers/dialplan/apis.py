import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from firebase_admin import exceptions as firebase_exceptions

from ..utils import database_connection, verify_api_key
from ..panel_auth import require_admin
from ..firebase import find_admin_call_token, send_incoming_call
from .utils import DialplanRuleCreate, DialplanRuleUpdate

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/dialplan",
    tags=["dialplan"],
    dependencies=[Depends(verify_api_key), Depends(require_admin)],
)


async def _lock_dialplan_key(
    cursor,
    context: str,
    exten: str,
    priority: int,
) -> None:
    await cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
        (context, f"{exten}:{priority}"),
    )


async def _find_dialplan_conflict(
    cursor,
    context: str,
    exten: str,
    priority: int,
    rule_id: int | None = None,
) -> bool:
    if rule_id is None:
        await cursor.execute(
            """
            SELECT id
            FROM extensions
            WHERE context = %s AND exten = %s AND priority = %s
            LIMIT 1
            """,
            (context, exten, priority),
        )
    else:
        await cursor.execute(
            """
            SELECT id
            FROM extensions
            WHERE context = %s AND exten = %s AND priority = %s
              AND id <> %s
            LIMIT 1
            """,
            (context, exten, priority, rule_id),
        )
    return await cursor.fetchone() is not None


@router.get("/rules")
async def list_dialplan_rules(
    context: str | None = Query(
        default=None,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
) -> list[dict[str, object]]:
    async with database_connection() as connection:
        if context is None:
            result = await connection.execute(
                """
                SELECT id, context, exten, priority, app, appdata
                FROM extensions
                ORDER BY context, exten, priority, id
                """
            )
        else:
            result = await connection.execute(
                """
                SELECT id, context, exten, priority, app, appdata
                FROM extensions
                WHERE context = %s
                ORDER BY context, exten, priority, id
                """,
                (context,),
            )
        return await result.fetchall()


@router.post("/rules", status_code=status.HTTP_201_CREATED)
async def create_dialplan_rule(
    payload: DialplanRuleCreate,
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await _lock_dialplan_key(
                cursor, payload.context, payload.exten, payload.priority
            )
            if await _find_dialplan_conflict(
                cursor, payload.context, payload.exten, payload.priority
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A dialplan rule already exists at this priority",
                )

            await cursor.execute(
                """
                INSERT INTO extensions (context, exten, priority, app, appdata)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, context, exten, priority, app, appdata
                """,
                (
                    payload.context,
                    payload.exten,
                    payload.priority,
                    payload.app,
                    payload.appdata,
                ),
            )
            rule = await cursor.fetchone()

    return rule


@router.patch("/rules/{rule_id}")
async def update_dialplan_rule(
    rule_id: int,
    payload: DialplanRuleUpdate,
) -> dict[str, object]:
    updates = payload.model_dump(exclude_unset=True)
    columns = {
        "context": "context",
        "exten": "exten",
        "priority": "priority",
        "app": "app",
        "appdata": "appdata",
    }

    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT id, context, exten, priority
                FROM extensions
                WHERE id = %s
                FOR UPDATE
                """,
                (rule_id,),
            )
            current_rule = await cursor.fetchone()
            if current_rule is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Dialplan rule not found",
                )

            context = updates.get("context", current_rule["context"])
            exten = updates.get("exten", current_rule["exten"])
            priority = updates.get("priority", current_rule["priority"])
            await _lock_dialplan_key(cursor, context, exten, priority)
            if await _find_dialplan_conflict(
                cursor, context, exten, priority, rule_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A dialplan rule already exists at this priority",
                )

            assignments = ", ".join(
                f"{columns[field]} = %s" for field in updates
            )
            await cursor.execute(
                f"""
                UPDATE extensions
                SET {assignments}
                WHERE id = %s
                RETURNING id, context, exten, priority, app, appdata
                """,
                list(updates.values()) + [rule_id],
            )
            rule = await cursor.fetchone()

    return rule


@router.delete("/rules/{rule_id}")
async def delete_dialplan_rule(rule_id: int) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                DELETE FROM extensions
                WHERE id = %s
                RETURNING id, context, exten, priority, app, appdata
                """,
                (rule_id,),
            )
            rule = await cursor.fetchone()
            if rule is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Dialplan rule not found",
                )

    return {"deleted": True, "rule": rule}


@router.post("/push/{extension}")
async def push_by_extension(extension: str) -> dict[str, object]:
    async with database_connection() as connection:
        result = await connection.execute(
            """
            SELECT ei.id_residente, ei.id_cliente, ei.extension,
                   re.nombres, re.apellidos
            FROM endpoint_info AS ei
            LEFT JOIN residentes AS re
                ON re.id_residente = ei.id_residente
                AND re.id_conjunto = ei.id_conjunto
            WHERE ei.extension = %s OR ei.id_cliente = %s
            ORDER BY ei.id
            LIMIT 2
            """,
            (extension, extension),
        )
        rows = await result.fetchall()

    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Extension not found")
    if len(rows) > 1:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Extension is ambiguous across complexes; send the full id_cliente",
        )
    id_residente = rows[0]["id_residente"]
    if not id_residente:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Endpoint has no id_residente"
        )

    caller_id = rows[0]["extension"]
    caller_name = " ".join(
        part for part in (rows[0]["nombres"], rows[0]["apellidos"]) if part
    )
    room_id = uuid.uuid4().hex

    token = await asyncio.to_thread(find_admin_call_token, id_residente)
    if not token:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Resident has no adminCall token"
        )

    try:
        message_id = await asyncio.to_thread(
            send_incoming_call, token, caller_id, caller_name, room_id
        )
    except firebase_exceptions.FirebaseError as error:
        logger.exception("Push delivery failed")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Push delivery failed"
        ) from error

    return {
        "sent": True,
        "id_residente": id_residente,
        "id_cliente": rows[0]["id_cliente"],
        "room_id": room_id,
        "message_id": message_id,
    }
