"""Browser <-> Gemini Live API bridge.

Browser streams 16 kHz PCM16 mic audio over a WebSocket; we relay it to a Gemini
Live session (native audio-to-audio), stream 24 kHz PCM16 model audio back, and
execute the model's function calls against the enterprise systems.

Field resilience:
  * server-side VAD tuned per environment (plant-floor profile = low start
    sensitivity so machine noise does not trigger false barge-ins)
  * context-window compression so long shifts do not hit the session limit
  * session resumption: on GoAway / network drop we reconnect with the last
    resumption handle and keep the conversation state; mic audio is buffered.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from fastapi import WebSocket
from google.genai import types

from . import config, systems
from . import hospital
from .prompts import HOSPITAL_SYSTEM_INSTRUCTION, SYSTEM_INSTRUCTION
from .tools import FUNCTION_DECLARATIONS, ToolContext, run_tool

log = logging.getLogger("saathi.live")

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_TAMIL = re.compile(r"[஀-௿]")
_HINGLISH = re.compile(r"\b(hai|hain|kya|nahi\w*|kar\w*|raha|rahi|rahe|mein|pe|par|ka|ki|ke|ko|aur|abhi|bhai|theek|thik|haan|batao|bata|chahiye|kaise|kyun|wala|wali|ho|gaya|gayi|do|ruko)\b", re.I)
_TANGLISH = re.compile(r"\b(enna|pann\w*|pog\w*|\w*kulla|irukk\w*|irundh\w*|sollu\w*|vandh\w*|aagu\w*|ven\w*|illa\w*|romba|sari|seri|epdi|eppadi|aama|theriy\w*|kudu\w*|paaru|nalla|ippo|adhu|idhu|la|\w+chu|seekiram)\b", re.I)


def detect_language(text: str) -> str:
    if _TAMIL.search(text):
        return "ta"
    if _DEVANAGARI.search(text):
        return "hi"
    words = max(1, len(text.split()))
    if len(_TANGLISH.findall(text)) / words > 0.12:
        return "tanglish"
    if len(_HINGLISH.findall(text)) / words > 0.12:
        return "hinglish"
    return "en" if text.strip() else ""


def _cost_usd(um: types.UsageMetadata) -> tuple[float, dict[str, int]]:
    tok = {"audio_in": 0, "text_in": 0, "audio_out": 0, "text_out": 0}
    for d in um.prompt_tokens_details or []:
        key = "audio_in" if "AUDIO" in str(d.modality) else "text_in"
        tok[key] += d.token_count or 0
    for d in um.response_tokens_details or []:
        key = "audio_out" if "AUDIO" in str(d.modality) else "text_out"
        tok[key] += d.token_count or 0
    if not any(tok.values()):  # details missing: attribute totals conservatively
        tok["audio_in"] = um.prompt_token_count or 0
        tok["audio_out"] = um.response_token_count or 0
    tok["text_out"] += um.thoughts_token_count or 0
    usd = (tok["audio_in"] * config.PRICE_AUDIO_IN + tok["text_in"] * config.PRICE_TEXT_IN
           + tok["audio_out"] * config.PRICE_AUDIO_OUT + tok["text_out"] * config.PRICE_TEXT_OUT) / 1e6
    return usd, tok


class LiveBridge:
    def __init__(self, ws: WebSocket, session_id: str, opts: dict[str, Any]):
        self.ws = ws
        self.session_id = session_id
        self.opts = opts
        self.inbox: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=400)
        self.hospital_mode = opts.get("domain") == "hospital"
        self.ctx = ToolContext(session_id=session_id, emit=self.emit)
        self.resume_handle: str | None = None
        self.closed = False
        self.session = None
        self._send_lock = asyncio.Lock()
        self._cancelled: set[str] = set()
        self._agent_text = ""
        self._user_ts = 0.0
        self._audio_started = False
        self.session_cost = 0.0
        self.session_tokens = {"audio_in": 0, "text_in": 0, "audio_out": 0, "text_out": 0}

    # ---- browser I/O ---------------------------------------------------------
    async def emit(self, msg: dict[str, Any]) -> None:
        if self.closed:
            return
        try:
            async with self._send_lock:
                await self.ws.send_text(json.dumps(msg, ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001
            self.closed = True

    async def emit_audio(self, pcm: bytes) -> None:
        if self.closed:
            return
        try:
            async with self._send_lock:
                await self.ws.send_bytes(pcm)
        except Exception:  # noqa: BLE001
            self.closed = True

    def push(self, kind: str, payload: Any) -> None:
        if self.inbox.full():  # under reconnect: keep the freshest audio
            try:
                self.inbox.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.inbox.put_nowait((kind, payload))

    # ---- Gemini config -------------------------------------------------------
    def build_config(self) -> types.LiveConnectConfig:
        noisy = self.opts.get("profile", "plant") == "plant"
        vad = types.AutomaticActivityDetection(
            start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW if noisy else types.StartSensitivity.START_SENSITIVITY_HIGH,
            end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
            prefix_padding_ms=200 if noisy else 100,
            silence_duration_ms=int(self.opts.get("silence_ms", 500 if noisy else 350)),
        )
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.opts.get("voice") or config.VOICE_NAME))
            ),
            system_instruction=(HOSPITAL_SYSTEM_INSTRUCTION if self.hospital_mode else SYSTEM_INSTRUCTION)
            + (f"\nThe user is {self.opts['user']}." if self.opts.get("user") else ""),
            tools=[types.Tool(function_declarations=hospital.DECLARATIONS if self.hospital_mode else FUNCTION_DECLARATIONS)],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(automatic_activity_detection=vad),
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            session_resumption=types.SessionResumptionConfig(handle=self.resume_handle),
        )

    # ---- main loop ------------------------------------------------------------
    async def run(self) -> None:
        if not config.has_credentials():
            await self.emit({"type": "error", "message": "No Gemini credentials. Set GEMINI_API_KEY (or Vertex AI settings) in .env and restart."})
            return
        client = config.make_client()
        first, attempts = True, 0
        while not self.closed:
            try:
                await self.emit({"type": "status", "state": "connecting" if first else "reconnecting", "model": config.LIVE_MODEL})
                async with client.aio.live.connect(model=config.LIVE_MODEL, config=self.build_config()) as session:
                    self.session, attempts = session, 0
                    await self.emit({"type": "status", "state": "live", "model": config.LIVE_MODEL, "resumed": not first})
                    if first:
                        await session.send_realtime_input(text="(Session started at the hospital help desk. Greet the user in one short sentence.)" if self.hospital_mode
                                                          else "(Session started on the shop floor. Greet the user in one short sentence.)")
                        first = False
                    up = asyncio.create_task(self._uplink(session))
                    try:
                        reason = await self._downlink(session)
                    finally:
                        up.cancel()
                    if reason == "client_closed":
                        break
                    log.info("session ended (%s); resuming=%s", reason, bool(self.resume_handle))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                attempts += 1
                log.exception("live session error")
                await self.emit({"type": "status", "state": "error", "message": str(e)[:300]})
                if attempts >= 3:
                    await self.emit({"type": "error", "message": f"Live API connection failed: {str(e)[:300]}"})
                    break
                await asyncio.sleep(min(4, attempts))
        self.session = None

    async def _uplink(self, session) -> None:
        while True:
            kind, payload = await self.inbox.get()
            if kind == "audio":
                await session.send_realtime_input(audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000"))
            elif kind == "text":
                await session.send_realtime_input(text=payload)

    async def _downlink(self, session) -> str:
        while not self.closed:
            got_any = False
            async for msg in session.receive():
                got_any = True
                if self.closed:
                    return "client_closed"
                if await self._handle(session, msg) == "go_away":
                    return "go_away"
            if not got_any:
                return "server_closed"
        return "client_closed"

    async def _handle(self, session, msg: types.LiveServerMessage) -> str | None:
        if msg.session_resumption_update and msg.session_resumption_update.resumable and msg.session_resumption_update.new_handle:
            self.resume_handle = msg.session_resumption_update.new_handle
        if msg.go_away is not None:
            await self.emit({"type": "status", "state": "go_away", "time_left": str(msg.go_away.time_left)})
            if self.resume_handle:
                return "go_away"
        if msg.usage_metadata:
            usd, tok = _cost_usd(msg.usage_metadata)
            self.session_cost += usd
            for k, v in tok.items():
                self.session_tokens[k] += v
            systems.record_metric(self.session_id, "cost_usd", usd, tok)
            await self.emit({"type": "usage", "turn_usd": usd, "session_usd": self.session_cost, "tokens": self.session_tokens,
                             "usd_inr": config.USD_INR})
        sc = msg.server_content
        if sc:
            if sc.input_transcription and sc.input_transcription.text:
                if not self.ctx.current_user_text:
                    self._user_ts = time.time()
                self.ctx.current_user_text += sc.input_transcription.text
                await self.emit({"type": "transcript", "role": "user", "text": self.ctx.current_user_text, "final": False,
                                 "lang": detect_language(self.ctx.current_user_text)})
            if sc.model_turn and sc.model_turn.parts:
                self._finalise_user()
                for part in sc.model_turn.parts:
                    if part.inline_data and part.inline_data.data:
                        if not self._audio_started:
                            self._audio_started = True
                            await self.emit({"type": "agent_audio_start", "t": time.time()})
                        await self.emit_audio(part.inline_data.data)
            if sc.output_transcription and sc.output_transcription.text:
                self._finalise_user()
                self._agent_text += sc.output_transcription.text
                await self.emit({"type": "transcript", "role": "agent", "text": self._agent_text, "final": False})
            if sc.interrupted:
                self._audio_started = False
                await self.emit({"type": "interrupted"})
                await self._finalise_agent(interrupted=True)
            if sc.turn_complete:
                self._audio_started = False
                self._finalise_user()
                await self._finalise_agent()
                await self.emit({"type": "turn_complete"})
        if msg.tool_call and msg.tool_call.function_calls:
            self._finalise_user()
            for fc in msg.tool_call.function_calls:
                asyncio.create_task(self._run_tool(session, fc))
        if msg.tool_call_cancellation and msg.tool_call_cancellation.ids:
            self._cancelled.update(msg.tool_call_cancellation.ids)
            await self.emit({"type": "tool_cancelled", "ids": list(msg.tool_call_cancellation.ids)})
        return None

    def _finalise_user(self) -> None:
        t = self.ctx.current_user_text.strip()
        if t:
            self.ctx.user_utterances.append((self._user_ts or time.time(), t))
            lang = detect_language(t)
            systems.record_metric(self.session_id, "turn_language", 1, {"language": lang})
            asyncio.create_task(self.emit({"type": "transcript", "role": "user", "text": t, "final": True, "lang": lang}))
        self.ctx.current_user_text = ""

    async def _finalise_agent(self, interrupted: bool = False) -> None:
        if self._agent_text.strip():
            await self.emit({"type": "transcript", "role": "agent", "text": self._agent_text.strip(), "final": True, "interrupted": interrupted})
        self._agent_text = ""

    async def _run_tool(self, session, fc: types.FunctionCall) -> None:
        args = dict(fc.args or {})
        await self.emit({"type": "tool_call", "id": fc.id, "name": fc.name, "args": args})
        t0 = time.perf_counter()
        try:
            result = await run_tool(self.ctx, fc.name, args)
        except Exception as e:  # noqa: BLE001
            log.exception("tool %s failed", fc.name)
            result = {"error": str(e)}
        ms = (time.perf_counter() - t0) * 1000
        systems.record_metric(self.session_id, "tool_latency_ms", ms, {"tool": fc.name})
        await self.emit({"type": "tool_result", "id": fc.id, "name": fc.name, "ms": round(ms), "result": result})
        if fc.id in self._cancelled:
            return
        try:
            fr = types.FunctionResponse(id=fc.id, name=fc.name, response=result)
            if config.TOOL_SCHEDULING:  # non-blocking tools (Gemini 3.x Live): speak result once current speech ends
                fr.scheduling = types.FunctionResponseScheduling(config.TOOL_SCHEDULING)
            await session.send_tool_response(function_responses=[fr])
        except Exception:  # noqa: BLE001
            log.exception("send_tool_response failed")

    # ---- UI-originated events -----------------------------------------------
    async def notify_model(self, text: str) -> None:
        self.push("text", text)
