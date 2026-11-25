"""Saathi - FastAPI app: static UI, Live voice WebSocket, and enterprise-system APIs."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import config, systems
from . import hospital
from .knowledge import KB
from .live import LiveBridge
from .tools import execute_confirmed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("saathi")


@asynccontextmanager
async def lifespan(_: FastAPI):
    systems.init_db()
    await asyncio.to_thread(KB.load)
    hospital.ensure_db_async()
    yield


app = FastAPI(title="Saathi - Voice Knowledge & Action Agent", lifespan=lifespan)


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
            "backend": "vertex" if config.USE_VERTEX else "gemini-api", "chunks": len(KB.chunks),
            "dense_retrieval": KB.dense_ok, "strict_confirm": config.STRICT_CONFIRM, "hospital_db": hospital.status()}


@app.get("/api/state")
async def state():
    return systems.list_state()


@app.get("/api/metrics")
async def metrics():
    return systems.metrics_summary()


@app.get("/api/search")
async def search(q: str, q_en: str = "", asset: str | None = None, k: int = 5):
    return await asyncio.to_thread(KB.search, q, q_en, asset, None, k)


@app.post("/api/reset")
async def reset():
    """Reset mock systems to the seeded demo state."""
    systems.init_db(reset=True)
    await asyncio.to_thread(KB.load)
    return {"ok": True}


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
    domain = "hospital" if opts.get("domain") == "hospital" else "plant"
    log.info("session %s started: assistant=%s", session_id, domain)
    await bridge.emit({"type": "hello", "session_id": session_id, "domain": domain})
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
                bridge.ctx.user_utterances.append((time.time(), msg["text"]))
                bridge.push("text", msg["text"])
            elif t == "confirm" and msg.get("draft_id"):
                did = msg["draft_id"]
                bridge.ctx.ui_confirmed.add(did)
                res = await execute_confirmed(bridge.ctx, did, "screen_tap")
                await bridge.notify_model(
                    f"(System: the user tapped CONFIRM on screen for draft {did}. It has been executed: "
                    f"{json.dumps(res, ensure_ascii=False)}. Tell them the reference number in one short sentence in their language.)"
                )
            elif t == "cancel" and msg.get("draft_id"):
                d = bridge.ctx.drafts.get(msg["draft_id"])
                if d and d.status == "pending":
                    d.status = "cancelled"
                    await bridge.emit({"type": "action_cancelled", "draft_id": d.draft_id})
                    await bridge.notify_model(f"(System: the user tapped CANCEL on screen for draft {d.draft_id}. Acknowledge briefly.)")
            elif t == "latency" and isinstance(msg.get("ms"), (int, float)):
                systems.record_metric(session_id, "response_latency_ms", float(msg["ms"]), {"noise": msg.get("noise")})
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
