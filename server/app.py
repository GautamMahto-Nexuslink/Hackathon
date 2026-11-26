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

import threading

from . import api, config, hospital, metrics
from .live import LiveBridge

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aarogya")


@asynccontextmanager
async def lifespan(_: FastAPI):
    hospital.ensure_db_async()   # builds data/hospital.db from the CSVs on first start (about 1 minute)
    threading.Thread(target=_warm_up, daemon=True, name="warm-up").start()
    yield


def _warm_up():
    """Add any missing indexes and pre-compute the unfiltered dashboard/analytics so first page loads are instant."""
    import time
    from . import analytics
    while not hospital.status()["ready"]:
        time.sleep(2)
    try:
        hospital.ensure_indexes()
        t0 = time.time()
        api.dashboard()
        for name in analytics.SECTIONS:
            analytics.section(name, {})
        api.operations()
        log.info("analytics cache warmed in %.1fs", time.time() - t0)
    except Exception:  # noqa: BLE001
        log.exception("warm-up failed")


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
    ver = int(max(p.stat().st_mtime for p in config.WEB_DIR.rglob("*") if p.is_file()))
    html = html.replace("__V__", str(ver))   # versioned asset URLs: a new build can never hit a stale cache
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")
app.include_router(api.router)


@app.get("/api/health")
async def health():
    return {"ok": True, "model": config.LIVE_MODEL, "credentials": config.has_credentials(),
            "backend": "vertex" if config.USE_VERTEX else "gemini-api", "hospital_db": hospital.status(),
            "admin_token_required": bool(config.ADMIN_TOKEN), "voice": config.VOICE_NAME}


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
    api.SESSIONS[session_id] = bridge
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
            elif t == "stop_response":
                bridge.drop_audio = True          # silence the rest of the current answer
                await bridge.emit({"type": "response_stopped"})
            elif t == "set_language" and msg.get("language"):
                bridge.push("text", f"(System: from now on reply only in {msg['language']}.)" if msg["language"] != "Auto"
                            else "(System: from now on reply in the same language the user speaks.)")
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
        api.SESSIONS.pop(session_id, None)
        runner.cancel()
        try:
            await runner
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        log.info("session %s closed, cost $%.4f", session_id, bridge.session_cost)
