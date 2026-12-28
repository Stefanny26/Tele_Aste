from .utils import ComplexCreate
from ..utils import database_connection, verify_api_key
from ..panel_auth import authorize_panel_route, get_current_panel_user
from fastapi import APIRouter, Depends, HTTPException, status

router = APIRouter(
    prefix="/complex",
    tags=["complex"],
    dependencies=[Depends(verify_api_key), Depends(authorize_panel_route)],
)


@router.get("/list")
async def list_complex(
    current_user: dict[str, object] = Depends(get_current_panel_user),
) -> list[dict[str, object]]:
    async with database_connection() as connection:
        if current_user["role"] == "equipos":
            result = await connection.execute(
                """
                SELECT id, id_conjunto, nombre, id_hex
                FROM conjuntos
                WHERE id_conjunto = %s
                """,
                (current_user["id_conjunto"],),
            )
            return await result.fetchall()

        result = await connection.execute("""
            SELECT id, id_conjunto, nombre, id_hex
            FROM conjuntos
            ORDER BY id
            """)
        return await result.fetchall()


@router.post("/create", status_code=201)
async def create_complex(
    payload: ComplexCreate,
) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("SELECT pg_advisory_xact_lock(%s)", (4815162342,))
            await cursor.execute("SELECT id_hex FROM conjuntos")
            used_ids = {row["id_hex"] for row in await cursor.fetchall()}
            candidate = 1
            while f"{candidate:04X}" in used_ids:
                candidate += 1
            id_hex = f"{candidate:04X}"

            await cursor.execute(
                """
                INSERT INTO conjuntos (id_conjunto, nombre, id_hex)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (payload.id_conjunto, payload.nombre, id_hex),
            )
            row = await cursor.fetchone()

    return {
        "id": row["id"],
        "id_conjunto": payload.id_conjunto,
        "nombre": payload.nombre,
        "id_hex": id_hex,
    }


@router.delete("/{id_conjunto}")
async def delete_complex(id_conjunto: str) -> dict[str, object]:
    async with database_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT id_hex FROM conjuntos WHERE id_conjunto = %s FOR UPDATE",
                (id_conjunto,),
            )
            complex_row = await cursor.fetchone()
            if complex_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Complex not found",
                )
            if complex_row["id_hex"] == "0000":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The internal complex cannot be deleted",
                )

            await cursor.execute(
                """
                SELECT
                    EXISTS (
                        SELECT 1 FROM residentes WHERE id_conjunto = %s
                    )
                    OR EXISTS (
                        SELECT 1 FROM equipos WHERE id_conjunto = %s
                    )
                    OR EXISTS (
                        SELECT 1 FROM endpoint_info WHERE id_conjunto = %s
                    ) AS has_assignments
                """,
                (id_conjunto, id_conjunto, id_conjunto),
            )
            if (await cursor.fetchone())["has_assignments"]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Complex has residents, equipment, or extensions assigned",
                )

            await cursor.execute(
                """
                DELETE FROM ps_contacts
                WHERE endpoint IN (
                    SELECT id_cliente
                    FROM endpoint_info
                    WHERE id_conjunto = %s
                )
                """,
                (id_conjunto,),
            )
            await cursor.execute(
                "DELETE FROM conjuntos WHERE id_conjunto = %s",
                (id_conjunto,),
            )

    return {
        "deleted": True,
        "id_conjunto": id_conjunto,
        "id_hex": complex_row["id_hex"],
    }
