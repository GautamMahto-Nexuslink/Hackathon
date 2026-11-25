"""Aarogya Saathi - FastAPI app: static UI, Gemini Live voice WebSocket, health and metrics APIs."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import config, hospital, metrics
from .live import LiveBridge

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aarogya")


@asynccontextmanager
async def lifespan(_: FastAPI):
    hospital.ensure_db_async()   # builds data/hospital.db from the CSVs on first start (~15 s)
    yield


app = FastAPI(title="Aarogya Saathi - Hospital Records Voice Assistant", lifespan=lifespan)


@app.middleware("http")
async def no_stale_assets(request, call_next):
    """Browsers must revalidate the UI on every load (cheap 304s via ETag) so code updates are never missed."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/")
async def index():
    html = (config.WEB_DIR / "index.html").read_text(encoding="utf-8")
    ver = int(max((config.WEB_DIR / f).stat().st_mtime for f in ("app.js", "style.css", "worklets.js")))
    for asset in ("/static/app.js", "/static/style.css"):
        html = html.replace(f'"{asset}"', f'"{asset}?v={ver}"')   # versioned URLs: a new build can never hit a stale cache
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


@app.get("/api/health")
async def health():
    return {"ok": True, "model": config.LIVE_MODEL, "credentials": config.has_credentials(),
            "backend": "vertex" if config.USE_VERTEX else "gemini-api", "hospital_db": hospital.status()}


@app.get("/api/metrics")
async def get_metrics():
    return metrics.summary()


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    session_id = "S-" + uuid.uuid4().hex[:8]
    try:
        first = await ws.receive_text()
        opts = json.loads(first) if first else {}
    except (WebSocketDisconnect, json.JSONDecodeError):
        return
    bridge = LiveBridge(ws, session_id, opts)
    log.info("session %s started", session_id)
    await bridge.emit({"type": "hello", "session_id": session_id})
    runner = asyncio.create_task(bridge.run())

    async def reader():
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                return
            if m.get("bytes") is not None:
                bridge.push("audio", m["bytes"])
                continue
            try:
                msg = json.loads(m.get("text") or "{}")
            except json.JSONDecodeError:
                continue
            t = msg.get("type")
            if t == "text" and msg.get("text"):
                await bridge.emit({"type": "transcript", "role": "user", "text": msg["text"], "final": True, "typed": True})
                bridge.push("text", msg["text"])
            elif t == "latency" and isinstance(msg.get("ms"), (int, float)):
                metrics.record(session_id, "response_latency_ms", float(msg["ms"]))
            elif t == "stop":
                return

    try:
        await reader()
    except WebSocketDisconnect:
        pass
    finally:
        bridge.closed = True
        runner.cancel()
        try:
            await runner
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        log.info("session %s closed, cost $%.4f", session_id, bridge.session_cost)
