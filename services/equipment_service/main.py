
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from messaging.publisher import publish_event
from services.equipment_service.database import db, init_db, rows
from services.equipment_service.models import EquipmentCreate, EquipmentUpdate


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Equipment Microservice",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
def health():
    return {"status": "healthy", "service": "equipment"}


@app.get("/equipment")
def list_equipment(limit: int | None = Query(default=None, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    """List active equipment; optional pagination preserves existing clients."""
    sql = """
        SELECT id, name, description FROM equipment
        WHERE status='active' ORDER BY id
    """
    params = ()
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params = (limit, offset)
    elif offset:
        sql += " LIMIT -1 OFFSET ?"
        params = (offset,)
    return rows(sql, params)


@app.get("/equipment/{equipment_id}")
def get_equipment(equipment_id: int):
    result = rows(
        """
        SELECT id, name, description
        FROM equipment
        WHERE id=? AND status='active'
        """,
        (equipment_id,),
    )

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Equipment not found",
        )

    return result[0]


@app.post("/equipment", status_code=201)
def add_equipment(item: EquipmentCreate):
    if not item.name.strip():
        raise HTTPException(
            status_code=400,
            detail="Equipment name cannot be empty",
        )

    with db() as conn:
        cursor = conn.execute(
        "INSERT INTO equipment(name, description) VALUES (?, ?)",
        (item.name.strip(), item.description.strip()),
          )

        result = dict(
        conn.execute(
            "SELECT id, name, description FROM equipment WHERE id=?",
            (cursor.lastrowid,),
        ).fetchone()
      )
        
    publish_event("equipment.created", result)

    return result


@app.patch("/equipment/{equipment_id}")
def update_equipment(equipment_id: int, item: EquipmentUpdate):
    existing = get_equipment(equipment_id)

    name = item.name if item.name is not None else existing["name"]
    description = (
        item.description
        if item.description is not None
        else existing["description"]
    )

    if not name.strip():
        raise HTTPException(
            status_code=400,
            detail="Equipment name cannot be empty",
        )

    with db() as conn:
        conn.execute(
            """
            UPDATE equipment
            SET name=?, description=?
            WHERE id=?
            """,
            (name.strip(), description.strip(), equipment_id),
        )

    updated = get_equipment(equipment_id)
    publish_event("equipment.updated", updated)
    return updated
