"""
Taller 5 - Conexión IoT
Backend: FastAPI + MongoDB (histórico) + Redis (segunda BD: clave-valor, caché y tiempo real)

Flujo:
  ESP32 -> POST /sensor-data -> valida -> Mongo (guarda) + Redis (último valor, últimos 10,
  alertas) -> WebSocket /ws (empuja al frontend) -> Frontend React
"""
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError

MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
TEMP_MAX = float(os.getenv("TEMP_MAX", "30"))      # alerta si temperatura > TEMP_MAX
NIVEL_MIN = int(os.getenv("NIVEL_MIN", "1"))       # alerta si nivelAgua <= NIVEL_MIN
TZ_LOCAL = os.getenv("TZ_LOCAL", "America/Santiago")

NIVEL_PCT = {0: 0, 1: 25, 2: 50, 3: 75, 4: 100}


class SensorData(BaseModel):
    """JSON que envía el ESP32. Pydantic convierte "23.5" -> 23.5 si llega como texto."""
    model_config = ConfigDict(coerce_numbers_to_str=True)  # deviceId numérico -> texto
    deviceId: str
    temperatura: float
    humedad: float
    nivelAgua: int = Field(ge=0, le=4)


class ConnectionManager:
    def __init__(self):
        self.active: set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket):
        self.active.discard(ws)

    async def broadcast(self, message: dict):
        for ws in list(self.active):
            try:
                await ws.send_json(message)
            except Exception:
                self.active.discard(ws)


manager = ConnectionManager()
mongo_client: AsyncIOMotorClient = None
db = None
rds: aioredis.Redis = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global mongo_client, db, rds
    mongo_client = AsyncIOMotorClient(MONGO_URL)
    db = mongo_client["taller5"]
    await db.lecturas.create_index("timestamp")
    rds = aioredis.from_url(REDIS_URL, decode_responses=True)
    yield
    mongo_client.close()
    await rds.aclose()


app = FastAPI(title="Taller 5 - IoT ESP32", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------- utilidadesss ----------
def iso(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def calcular_alertas(d: SensorData) -> list[str]:
    alertas = []
    if d.temperatura > TEMP_MAX:
        alertas.append(f"Temperatura alta: {d.temperatura:.2f} °C (límite {TEMP_MAX:g})")
    if d.nivelAgua <= NIVEL_MIN:
        alertas.append(f"Nivel de agua bajo: {NIVEL_PCT[d.nivelAgua]}%")
    return alertas


def calcular_tendencia(recientes: list[dict]) -> str:
    """recientes viene del más nuevo al más antiguo. Compara el promedio de las
    últimas 3 lecturas con el de las 3 anteriores."""
    if len(recientes) < 4:
        return "sin datos suficientes"
    temps = [r["temperatura"] for r in recientes]
    nuevas = temps[:3]
    viejas = temps[3:6] or temps[3:]
    diff = sum(nuevas) / len(nuevas) - sum(viejas) / len(viejas)
    if diff > 0.3:
        return "subiendo"
    if diff < -0.3:
        return "bajando"
    return "estable"


# ---------- endpoint obligatorioo ----------
@app.post("/sensor-data", status_code=201)
@app.post("/sensor-data/", status_code=201, include_in_schema=False)
async def sensor_data(request: Request):
    # Lee el cuerpo "crudo" para aceptar el JSON aunque el dispositivo no envíe
    # Content-Type: application/json (un ESP32 con HTTPClient a veces no lo envía).
    raw = await request.body()
    print(f"[sensor-data] content-type={request.headers.get('content-type')} body={raw[:300]!r}", flush=True)
    try:
        d = SensorData.model_validate_json(raw)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=json.loads(e.json(include_url=False, include_context=False)))
    ahora = datetime.now(timezone.utc)
    alertas = calcular_alertas(d)

    doc = {
        "deviceId": d.deviceId,
        "temperatura": round(d.temperatura, 2),
        "humedad": round(d.humedad, 2),
        "nivelAgua": d.nivelAgua,
        "timestamp": ahora,
    }
    # 1) MongoDB: histórico permanente
    await db.lecturas.insert_one(dict(doc))

    # 2) Redis: último valor + últimos 10 + alertas (lectura ultra rápida pq redis trabaja en ram)
    payload = {
        "deviceId": d.deviceId,
        "temperatura": doc["temperatura"],
        "humedad": doc["humedad"],
        "nivelAgua": d.nivelAgua,
        "nivelPct": NIVEL_PCT[d.nivelAgua],
        "timestamp": iso(ahora),
        "alertas": alertas,
    }
    texto = json.dumps(payload)
    pipe = rds.pipeline()
    pipe.set("latest", texto)
    pipe.lpush("recent", texto)
    pipe.ltrim("recent", 0, 9)
    for a in alertas:
        pipe.lpush("alerts", json.dumps({"mensaje": a, "timestamp": payload["timestamp"],
                                         "deviceId": d.deviceId}))
    pipe.ltrim("alerts", 0, 19)
    pipe.delete("cache:hourly")  # invalida el caché de promedios
    await pipe.execute()

    # 3) Tiempo real: empuja al frontend
    await manager.broadcast({"type": "reading", "data": payload})
    return {"ok": True, "alertas": alertas}


# ---------- endpoints para el frontend (lo que vee el profe o el usuario) ----------
@app.get("/")
async def root():
    return {"servicio": "Taller 5 - IoT ESP32", "endpoint": "POST /sensor-data", "estado": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/latest")
async def latest():
    raw = await rds.get("latest")
    return json.loads(raw) if raw else None


@app.get("/api/history")
async def history(limit: int = 10):
    """Últimos N datos. Los últimos 10 salen de Redis; si piden más, de Mongo."""
    if limit <= 10:
        items = [json.loads(x) for x in await rds.lrange("recent", 0, limit - 1)]
        return {"source": "redis", "items": items}
    cursor = db.lecturas.find({}, {"_id": 0}).sort("timestamp", -1).limit(min(limit, 500))
    items = []
    async for r in cursor:
        r["timestamp"] = iso(r["timestamp"])
        items.append(r)
    return {"source": "mongo", "items": items}


@app.get("/api/stats/hourly")
async def hourly():
    """Promedio de temperatura y humedad por hora (últimas 24 h), con caché en Redis 30 s."""
    cached = await rds.get("cache:hourly")
    if cached:
        return {"cached": True, "items": json.loads(cached)}
    desde = datetime.now(timezone.utc) - timedelta(hours=24)
    pipeline = [
        {"$match": {"timestamp": {"$gte": desde}}},
        {"$group": {
            "_id": {"$dateTrunc": {"date": "$timestamp", "unit": "hour", "timezone": TZ_LOCAL}},
            "tempProm": {"$avg": "$temperatura"},
            "humProm": {"$avg": "$humedad"},
            "lecturas": {"$sum": 1},
        }},
        {"$sort": {"_id": 1}},
    ]
    items = []
    async for r in db.lecturas.aggregate(pipeline):
        items.append({
            "hora": iso(r["_id"]),
            "tempProm": round(r["tempProm"], 2),
            "humProm": round(r["humProm"], 2),
            "lecturas": r["lecturas"],
        })
    await rds.set("cache:hourly", json.dumps(items), ex=30)
    return {"cached": False, "items": items}



@app.get("/api/summary")
async def summary():
    """Todo lo que necesita el frontend al cargar la página."""
    raw_latest = await rds.get("latest")
    recientes = [json.loads(x) for x in await rds.lrange("recent", 0, 9)]
    alertas = [json.loads(x) for x in await rds.lrange("alerts", 0, 9)]
    total = await db.lecturas.estimated_document_count()
    return {
        "latest": json.loads(raw_latest) if raw_latest else None,
        "recent": recientes,
        "tendencia": calcular_tendencia(recientes),
        "alerts": alertas,
        "totalLecturas": total,
        "config": {"tempMax": TEMP_MAX, "nivelMin": NIVEL_MIN},
    }


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        while True:
            await ws.receive_text()  # mantiene la conexión abierta
    except WebSocketDisconnect:
        manager.disconnect(ws)

