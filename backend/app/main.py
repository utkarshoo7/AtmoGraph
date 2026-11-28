"""HTTP API for the dashboard.

Start from the project root:

    .\\.venv\\Scripts\\python -m uvicorn backend.app.main:app --reload --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.atmograph.config import cors_origins
from backend.atmograph.neo4j_client import configured
from backend.atmograph.nlp_engine import fetch_rss, load_sample_news
from backend.atmograph.service import get_engine


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, socket: WebSocket) -> None:
        await socket.accept()
        self.clients.add(socket)

    def drop(self, socket: WebSocket) -> None:
        self.clients.discard(socket)

    async def broadcast(self, message: dict) -> None:
        dead = []
        for socket in self.clients:
            try:
                await socket.send_json(message)
            except Exception:
                dead.append(socket)
        for socket in dead:
            self.clients.discard(socket)


hub = Hub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_engine()
    yield


app = FastAPI(
    title="AtmoGraph",
    version="1.0.0",
    description="Synthetic supply-chain ripple predictor. Not for live logistics decisions.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ShockRequest(BaseModel):
    node_id: str
    severity: float = Field(0.8, ge=0, le=1)
    event_type: str = "disruption"


class IngestRequest(BaseModel):
    text: str | None = None
    sample_id: str | None = None
    title: str = ""


class RssRequest(BaseModel):
    url: str = "http://feeds.bbci.co.uk/news/world/rss.xml"
    limit: int = Field(5, ge=1, le=10)


class PredictRequest(BaseModel):
    horizon: int = 90
    model: str = "simulation"


def _check_horizon(horizon: int) -> None:
    if horizon not in {30, 60, 90}:
        raise HTTPException(400, "horizon must be 30, 60, or 90")


@app.get("/")
def root():
    return {
        "project": "AtmoGraph",
        "synthetic": True,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health")
def health():
    engine = get_engine()
    return {
        "status": "ok",
        "synthetic": True,
        "nodes": engine.stats["nodes"],
        "edges": engine.stats["edges"],
        "model_loaded": engine.model is not None,
        "model_warning": engine.model_warning,
        "neo4j_configured": configured(),
    }


@app.get("/graph")
def graph():
    return get_engine().graph_payload()


@app.get("/nodes")
def nodes():
    return {"nodes": get_engine().graph_payload()["nodes"]}


@app.get("/edges")
def edges():
    return {"edges": get_engine().graph_payload()["edges"]}


@app.get("/nodes/{node_id}")
def node_detail(node_id: str):
    try:
        return get_engine().node_detail(node_id)
    except KeyError:
        raise HTTPException(404, "No facility with that id") from None


@app.get("/metrics")
def metrics():
    engine = get_engine()
    if engine.metrics is None:
        return {"status": "not_trained", "hint": "Run python -m backend.scripts.train_model"}
    return engine.metrics


@app.get("/precomputed")
def precomputed():
    return get_engine().precomputed_demo()


@app.get("/state")
def state():
    return get_engine().snapshot()


@app.get("/news/sample")
def sample_news():
    return {"items": load_sample_news()}


@app.post("/reset")
async def reset():
    snapshot = get_engine().reset()
    await hub.broadcast({"type": "state", "payload": snapshot})
    return snapshot


@app.post("/simulate-ripple")
async def simulate_ripple(body: ShockRequest):
    engine = get_engine()
    try:
        snapshot = engine.apply_shocks(
            {body.node_id: body.severity},
            {
                "title": f"{body.event_type} at {body.node_id}",
                "source": "manual",
                "event_type": body.event_type,
                "severity": body.severity,
                "method": "manual",
                "match_reason": "node id",
                "spacy_entities": [],
                "matches": [{"id": body.node_id, "severity": body.severity}],
                "text": "",
            },
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    await hub.broadcast({"type": "state", "payload": snapshot})
    return snapshot


@app.post("/ingest")
async def ingest(body: IngestRequest):
    engine = get_engine()
    try:
        if body.sample_id:
            snapshot = engine.apply_sample(body.sample_id)
        elif body.text and body.text.strip():
            snapshot = engine.apply_text(body.text.strip(), title=body.title, source="pasted")
        else:
            raise HTTPException(400, "Provide text or sample_id")
    except KeyError:
        raise HTTPException(404, "Unknown sample_id") from None
    await hub.broadcast({"type": "state", "payload": snapshot})
    return snapshot


@app.post("/ingest-rss")
async def ingest_rss(body: RssRequest):
    try:
        articles = fetch_rss(body.url, body.limit)
    except Exception as exc:
        raise HTTPException(502, f"RSS fetch failed: {exc}") from None
    engine = get_engine()
    parsed = []
    chosen = None
    for article in articles:
        # Parse against the graph without committing, then apply the best hit.
        from backend.atmograph.nlp_engine import match_news

        match = match_news(article["text"], engine.nodes)
        parsed.append({"title": article["title"], "link": article.get("link", ""), "matches": match["matches"]})
        if match["matches"] and chosen is None:
            chosen = article
    if chosen is None:
        return {
            "applied": False,
            "note": "Fetched headlines, but none named a facility or city in the synthetic graph.",
            "articles": parsed,
            "state": engine.snapshot(),
        }
    snapshot = engine.apply_text(chosen["text"], title=chosen["title"], source=body.url)
    await hub.broadcast({"type": "state", "payload": snapshot})
    return {"applied": True, "articles": parsed, "state": snapshot}


@app.post("/predict")
def predict(body: PredictRequest):
    _check_horizon(body.horizon)
    engine = get_engine()
    snapshot = engine.snapshot()
    horizon = snapshot["horizons"][str(body.horizon)]
    if body.model == "gnn":
        if "gnn" not in horizon:
            raise HTTPException(409, engine.model_warning or "GNN weights are not loaded")
        values = horizon["gnn"]
    elif body.model == "simulation":
        values = horizon["simulated"]
    else:
        raise HTTPException(400, "model must be 'gnn' or 'simulation'")
    ranked = sorted(values.items(), key=lambda item: item[1], reverse=True)[:15]
    return {
        "synthetic": True,
        "horizon": body.horizon,
        "model": body.model,
        "top": [{"id": node_id, "delay_days": delay} for node_id, delay in ranked],
    }


@app.websocket("/ws")
async def live(socket: WebSocket):
    await hub.connect(socket)
    try:
        await socket.send_json({"type": "state", "payload": get_engine().snapshot()})
        while True:
            # The browser may ping; we do not require client messages.
            await socket.receive_text()
    except WebSocketDisconnect:
        hub.drop(socket)
    except Exception:
        hub.drop(socket)
