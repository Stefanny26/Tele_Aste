from datetime import datetime
from typing import Any

from routers.utils import database_connection


class CallHistoryRepository:
    async def save_call(self, call: dict[str, Any]) -> None:
        async with database_connection() as connection:
            await connection.execute(
                """
                INSERT INTO call_history (
                    linkedid,
                    caller,
                    destination,
                    started_at,
                    duration,
                    duration_seconds
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (linkedid) DO UPDATE SET
                    caller = EXCLUDED.caller,
                    destination = EXCLUDED.destination,
                    started_at = EXCLUDED.started_at,
                    duration = EXCLUDED.duration,
                    duration_seconds = EXCLUDED.duration_seconds
                """,
                (
                    call["linkedid"],
                    call["caller"],
                    call["destination"],
                    datetime.fromisoformat(call["started_at"]),
                    call["duration"],
                    call["duration_seconds"],
                ),
            )

    async def list_recent(self, limit: int = 100) -> list[dict[str, Any]]:
        async with database_connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    """
                    SELECT linkedid, caller, destination, started_at, duration
                    FROM call_history
                    ORDER BY started_at DESC, linkedid DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return await cursor.fetchall()
