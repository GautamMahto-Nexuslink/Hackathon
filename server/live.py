"""Browser <-> Gemini Live API bridge.

Browser streams 16 kHz PCM16 mic audio over a WebSocket; we relay it to a Gemini
Live session (native audio-to-audio), stream 24 kHz PCM16 model audio back, and
execute the model's function calls against the hospital database (server/hospital.py).

Resilience:
  * server-side VAD tuned per environment (noisy profile = low start sensitivity
    so ward/OPD background noise does not trigger false barge-ins)
  * context-window compression so long sessions do not hit the session limit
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

from datetime import date

from . import config, consult_assist, hospital, metrics, reg_assist
from .prompts import CONSULT_INSTRUCTION, DOCTOR_ADDENDUM, REGISTRATION_INSTRUCTION, SYSTEM_INSTRUCTION

log = logging.getLogger("aarogya.live")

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
    def __init__(self, ws: WebSocket, session_id: str, opts: dict[str, Any], user: dict | None = None, mode: str = "assistant"):
        self.ws = ws
        self.session_id = session_id
        self.opts = opts
        self.user = user or {}
        self.mode = mode                       # assistant | registration | consultation
        self.reg = reg_assist.RegistrationDraft(self.user, session_id) if mode == "registration" else None
        # consultation scribe: bound to one appointment of the signed-in doctor (raises PermissionError otherwise)
        self.consult = consult_assist.ConsultationDraft(self.user, session_id, str(opts.get("appointment_id") or "")) if mode == "consultation" else None
        self.inbox: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=400)
        self.current_user_text = ""
        self.drop_audio = False        # "Stop response": mute the rest of the current answer
        self._t = {}                   # per-turn timing marks
        self.resume_handle: str | None = None
        self.closed = False
        self.session = None
        self._send_lock = asyncio.Lock()
        self._cancelled: set[str] = set()
        self._agent_text = ""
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
        if kind == "text" and not str(payload).startswith("(System"):
            self._t = {"user": time.time()}
        if self.inbox.full():  # under reconnect: keep the freshest audio
            try:
                self.inbox.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.inbox.put_nowait((kind, payload))

    # ---- Gemini config -------------------------------------------------------
    def build_config(self) -> types.LiveConnectConfig:
        noisy = self.opts.get("profile", "quiet") == "noisy"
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
            system_instruction=self._instruction()
            + (f"\nLanguage preference set in the app: always reply in {self.opts['language']}." if self.opts.get("language") not in (None, "", "Auto") else ""),
            tools=[types.Tool(function_declarations=self._declarations())],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(automatic_activity_detection=vad),
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            session_resumption=types.SessionResumptionConfig(handle=self.resume_handle),
        )

    def _instruction(self) -> str:
        if self.mode == "registration":
            return REGISTRATION_INSTRUCTION.replace("{today}", date.today().strftime("%d %B %Y"))
        if self.mode == "consultation":
            ctx = consult_assist.patient_context(self.consult)
            ap = self.consult.ap
            pat = hospital.q("SELECT gender, date_of_birth FROM patient_index WHERE user_id=?", (ap["patient_id"],))
            age = ""
            if pat and pat[0].get("date_of_birth"):
                b = date.fromisoformat(pat[0]["date_of_birth"])
                t = date.today()
                age = f"{t.year - b.year - ((t.month, t.day) < (b.month, b.day))} years"
            vals = {"doctor": self.user.get("full_name") or "the doctor", "patient": f"{ap['patient_name']} ({ap['patient_id']})", "age": age or "age unknown",
                    "gender": (pat[0]["gender"] if pat else "") or "gender not recorded", "appointment_id": ap["appointment_id"], "appt_date": ap["appt_date"],
                    "reason": ap.get("reason") or "", "allergies": ", ".join(ctx["allergies"]) if isinstance(ctx["allergies"], list) else ctx["allergies"],
                    "meds": ", ".join(ctx["active_medicines"]) if isinstance(ctx["active_medicines"], list) else ctx["active_medicines"],
                    "today": date.today().strftime("%d %B %Y")}
            out = CONSULT_INSTRUCTION
            for k, v in vals.items():
                out = out.replace("{" + k + "}", str(v))
            return out
        base = SYSTEM_INSTRUCTION
        if self.user.get("role") == "doctor":
            base += "\n" + DOCTOR_ADDENDUM.format(name=self.user.get("full_name", ""), doctor_id=self.user.get("doctor_id", ""),
                                                   today=date.today().strftime("%A %d %B %Y (%Y-%m-%d)"))
        elif self.user:
            base += (f"\nSIGNED-IN USER: {self.user.get('full_name') or self.user.get('username')} (Super Admin, full access). Portal appointments use the "
                     f"real calendar date, today {date.today().isoformat()}; historical statistics use the dataset date.")
        return base

    def _declarations(self) -> list[dict]:
        if self.mode == "consultation":
            return consult_assist.DECLARATIONS
        return reg_assist.DECLARATIONS if self.mode == "registration" else hospital.declarations_for(self.user)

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
                        await session.send_realtime_input(text={
                            "registration": "(Registration session started at the reception desk. Greet the patient and ask if they have visited before.)",
                            "consultation": "(Consultation scribe started. Say in one short sentence that you are ready for dictation.)"}.get(
                            self.mode, "(Session started at the hospital help desk. Greet the user in one short sentence.)"))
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
            metrics.record(self.session_id, "cost_usd", usd, tok)
            await self.emit({"type": "usage", "turn_usd": usd, "session_usd": self.session_cost, "tokens": self.session_tokens,
                             "usd_inr": config.USD_INR})
        sc = msg.server_content
        if sc:
            if sc.input_transcription and sc.input_transcription.text:
                self.current_user_text += sc.input_transcription.text
                if self._t.get("audio") or not self._t:
                    self._t = {}
                self._t["user"] = time.time()
                await self.emit({"type": "transcript", "role": "user", "text": self.current_user_text, "final": False,
                                 "lang": detect_language(self.current_user_text)})
            if sc.model_turn and sc.model_turn.parts:
                self._finalise_user()
                for part in sc.model_turn.parts:
                    if part.inline_data and part.inline_data.data:
                        if self.drop_audio:
                            continue
                        if self._t.get("user") and "audio" not in self._t:
                            self._t["audio"] = time.time()
                        if not self._audio_started:
                            self._audio_started = True
                            await self.emit({"type": "agent_audio_start", "t": time.time()})
                        await self.emit_audio(part.inline_data.data)
            if sc.output_transcription and sc.output_transcription.text:
                self._finalise_user()
                self._agent_text += sc.output_transcription.text
                if self._t.get("user") and "text" not in self._t:
                    self._t["text"] = time.time()
                await self.emit({"type": "transcript", "role": "agent", "text": self._agent_text, "final": False})
            if sc.interrupted:
                self._audio_started = False
                self.drop_audio = False
                await self.emit({"type": "interrupted"})
                await self._finalise_agent(interrupted=True)
            if sc.turn_complete:
                self._audio_started = False
                self.drop_audio = False
                await self._emit_timing()
                self._finalise_user()
                await self._finalise_agent()
                await self.emit({"type": "turn_complete"})
        if msg.tool_call and msg.tool_call.function_calls:
            self._finalise_user()
            if self._t.get("user") and "tool_call" not in self._t:
                self._t["tool_call"] = time.time()
            for fc in msg.tool_call.function_calls:
                asyncio.create_task(self._run_tool(session, fc))
        if msg.tool_call_cancellation and msg.tool_call_cancellation.ids:
            self._cancelled.update(msg.tool_call_cancellation.ids)
            await self.emit({"type": "tool_cancelled", "ids": list(msg.tool_call_cancellation.ids)})
        return None

    def _finalise_user(self) -> None:
        t = self.current_user_text.strip()
        if t:
            lang = detect_language(t)
            metrics.record(self.session_id, "turn_language", 1, {"language": lang})
            asyncio.create_task(self.emit({"type": "transcript", "role": "user", "text": t, "final": True, "lang": lang}))
        self.current_user_text = ""

    async def _finalise_agent(self, interrupted: bool = False) -> None:
        if self._agent_text.strip():
            await self.emit({"type": "transcript", "role": "agent", "text": self._agent_text.strip(), "final": True, "interrupted": interrupted})
        self._agent_text = ""

    async def _run_tool(self, session, fc: types.FunctionCall) -> None:
        args = dict(fc.args or {})
        await self.emit({"type": "tool_call", "id": fc.id, "name": fc.name, "args": args})
        t0 = time.perf_counter()
        events: list[dict] = []
        try:
            if self.mode == "registration":
                result = await asyncio.to_thread(reg_assist.run, fc.name, args, self.reg, events.append)
            elif self.mode == "consultation":
                result = await asyncio.to_thread(consult_assist.run, fc.name, args, self.consult, events.append)
            else:
                result = await asyncio.to_thread(hospital.run, fc.name, args, self.session_id, self.user)
            if "error" not in result:
                metrics.record(self.session_id, "answered", 1, {"tool": fc.name})
        except Exception as e:  # noqa: BLE001
            log.exception("tool %s failed", fc.name)
            result = {"error": str(e)}
        ms = (time.perf_counter() - t0) * 1000
        if self._t.get("user"):
            self._t["tool_ms"] = self._t.get("tool_ms", 0) + ms
            self._t["tool_done"] = time.time()
        metrics.record(self.session_id, "tool_latency_ms", ms, {"tool": fc.name})
        await self.emit({"type": "tool_result", "id": fc.id, "name": fc.name, "ms": round(ms), "result": result})
        for ev in events:
            await self.emit(ev)
        if fc.id in self._cancelled:
            return
        try:
            fr = types.FunctionResponse(id=fc.id, name=fc.name, response=result)
            if config.TOOL_SCHEDULING:  # non-blocking tools (Gemini 3.x Live): speak result once current speech ends
                fr.scheduling = types.FunctionResponseScheduling(config.TOOL_SCHEDULING)
            await session.send_tool_response(function_responses=[fr])
        except Exception:  # noqa: BLE001
            log.exception("send_tool_response failed")

    async def _emit_timing(self) -> None:
        """Per-turn latency breakdown, measured server-side from the last transcribed/typed user input."""
        t = self._t
        if not (t.get("user") and t.get("audio")):
            return
        ms = lambda a, b: round((t[b] - t[a]) * 1000) if t.get(a) and t.get(b) else None  # noqa: E731
        timing = {"first_audio_ms": ms("user", "audio"), "first_text_ms": ms("user", "text"), "model_before_tool_ms": ms("user", "tool_call"),
                  "tool_ms": round(t["tool_ms"]) if t.get("tool_ms") else None, "model_after_tool_ms": ms("tool_done", "audio"),
                  "total_ms": round((time.time() - t["user"]) * 1000)}
        for k, v in timing.items():
            if v is not None:
                metrics.record(self.session_id, f"turn_{k}", v)
        await self.emit({"type": "turn_timing", **timing})
        self._t = {}
