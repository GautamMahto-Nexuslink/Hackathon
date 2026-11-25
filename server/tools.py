"""Agent tools: knowledge retrieval, system reads, and confirm-gated writes.

Write path (trust & safety):
    draft_* tool  -> returns a read-back + draft_id (nothing written yet)
    agent reads it back to the user in their language
    user says "haan / yes / sari / kar do" (or taps Confirm on screen)
    confirm_action(draft_id) -> server verifies the user's *own* transcribed
    speech after the read-back contains an affirmation, then executes.
The model cannot self-confirm: the guard checks the user transcript, not the
model's arguments.
"""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from . import config, systems
from .knowledge import KB

S, O, A, I, B, N = "STRING", "OBJECT", "ARRAY", "INTEGER", "BOOLEAN", "NUMBER"


def _p(t: str, d: str, **kw) -> dict:
    return {"type": t, "description": d, **kw}


FUNCTION_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "search_knowledge",
        "description": (
            "Search the plant's knowledge sources: equipment manuals, SOPs, safety circulars, maintenance wiki, "
            "past maintenance tickets and shift-handover chats (sources are in English, Hindi, Tamil, Hinglish, Tanglish). "
            "Call this before answering any technical, procedural or safety question. Returns cited snippets S1..Sn."
        ),
        "parameters": {"type": O, "properties": {
            "query": _p(S, "The user's question in their own words/language."),
            "query_en": _p(S, "The same question rewritten as a concise English search query with alarm codes, part numbers, asset ids."),
            "asset_id": _p(S, "Asset id if known, e.g. HP-200-02, VMC-850-04, AC-75-01, WLD-R07."),
            "source_types": _p(A, "Optional filter.", items={"type": S, "enum": ["manual", "sop", "wiki", "safety_circular", "ticket", "chat", "captured_note"]}),
        }, "required": ["query", "query_en"]},
    },
    {
        "name": "get_asset_status",
        "description": "Get live CMMS status for a machine: running/down, criticality, open work orders, recent faults.",
        "parameters": {"type": O, "properties": {"asset_id": _p(S, "Asset id or spoken description, e.g. 'HP-200-02' or 'line 2 press'.")}, "required": ["asset_id"]},
    },
    {
        "name": "check_inventory",
        "description": "Check spare-part stock across stores (Chakan-Main, Hosur-Main): available qty, bin location, lead time, approved alternates.",
        "parameters": {"type": O, "properties": {
            "part_query": _p(S, "Part number or description, e.g. 'HF-RT-10' or 'return filter'."),
            "store": _p(S, "Optional store / plant name."),
        }, "required": ["part_query"]},
    },
    {
        "name": "draft_work_order",
        "description": (
            "Prepare (NOT execute) a maintenance work order, optionally reserving spare parts for it. Returns a draft_id "
            "and a read-back. You must read it back to the user and get explicit verbal confirmation before confirm_action."
        ),
        "parameters": {"type": O, "properties": {
            "asset_id": _p(S, "Asset id."),
            "title": _p(S, "Short English title."),
            "description": _p(S, "English description: symptom, diagnosis so far, recommended fix, citing sources."),
            "priority": _p(S, "P1 = line stopped/safety, P2 = degraded, P3 = planned.", enum=["P1", "P2", "P3"]),
            "fault_code": _p(S, "Alarm/fault code if any."),
            "reserve_parts": _p(A, "Parts to reserve for this job.", items={"type": O, "properties": {
                "part_number": _p(S, "Part number"), "qty": _p(I, "Quantity"), "store": _p(S, "Store")}, "required": ["part_number", "qty"]}),
            "citations": _p(A, "Ids of sources used (e.g. MAN-HP200#4, MT-2291).", items={"type": S}),
            "language": _p(S, "Language the user is speaking, e.g. hinglish, hi, ta, tanglish, en."),
        }, "required": ["asset_id", "title", "description", "priority"]},
    },
    {
        "name": "draft_fault_log",
        "description": "Prepare (NOT execute) a fault/breakdown entry in the CMMS fault log. Needs read-back and verbal confirmation.",
        "parameters": {"type": O, "properties": {
            "asset_id": _p(S, "Asset id."), "fault_code": _p(S, "Alarm code if any."),
            "symptom": _p(S, "English description of symptom."),
            "severity": _p(S, "Severity", enum=["low", "medium", "high", "safety"]),
            "line_stopped": _p(B, "True if production is stopped."),
            "language": _p(S, "User's language."),
        }, "required": ["asset_id", "symptom", "severity"]},
    },
    {
        "name": "draft_part_reservation",
        "description": "Prepare (NOT execute) a spare-part reservation from stores. Needs read-back and verbal confirmation.",
        "parameters": {"type": O, "properties": {
            "part_number": _p(S, "Part number."), "qty": _p(I, "Quantity."), "store": _p(S, "Store."),
            "wo_id": _p(S, "Work order to charge, if known."),
        }, "required": ["part_number", "qty"]},
    },
    {
        "name": "confirm_action",
        "description": "Execute a drafted action ONLY after the user has clearly said yes to your read-back in this turn.",
        "parameters": {"type": O, "properties": {"draft_id": _p(S, "draft_id returned by a draft_* tool.")}, "required": ["draft_id"]},
    },
    {
        "name": "cancel_action",
        "description": "Discard a drafted action when the user says no or wants changes.",
        "parameters": {"type": O, "properties": {"draft_id": _p(S, "draft_id")}, "required": ["draft_id"]},
    },
    {
        "name": "capture_knowledge",
        "description": (
            "Save a tip, fix or lesson the employee speaks ('note kar lo', 'yeh yaad rakhna') into the knowledge base as a "
            "structured field note (goes to a reviewer queue, immediately searchable). Structure it: title, steps, asset."
        ),
        "parameters": {"type": O, "properties": {
            "asset_id": _p(S, "Asset id."), "title": _p(S, "Short English title."),
            "content": _p(S, "The tip in the user's own language/words."),
            "content_en": _p(S, "Structured English version (symptom -> cause -> fix -> interval)."),
            "language": _p(S, "User's language."), "tags": _p(A, "Tags.", items={"type": S}),
        }, "required": ["title", "content", "content_en"]},
    },
]

# Affirmations across the languages the plant actually speaks.
_YES = re.compile(
    r"\b(yes|yeah|yep|ok|okay|confirm(ed)?|go ahead|do it|sure|correct|right|proceed|haan|han|haa|ha+n?ji|ji|theek|thik|"
    r"kar\s*do|kardo|karo|bana\s*do|chalega|bilkul|sari|seri|aamaa?|aama|pannunga|pannu|podu|seiyunga|hoy|ho)\b"
    r"|हाँ|हां|हा|ठीक|कर दो|करो|बना दो|बिल्कुल|जी|சரி|ஆமா|ஆம்|பண்ணுங்க|செய்",
    re.I,
)
_NO = re.compile(r"\b(no|nope|cancel|stop|wait|nahi|nahin|mat|ruko|vendam|venda|illa|illai)\b|नहीं|मत|रुको|வேண்டாம்|இல்லை", re.I)


def is_affirmative(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    yes = [m.start() for m in _YES.finditer(t)]
    no = [m.start() for m in _NO.finditer(t)]
    return bool(yes) and (not no or max(yes) > max(no))


@dataclass
class Draft:
    draft_id: str
    kind: str
    fields: dict[str, Any]
    readback: str
    created: float
    status: str = "pending"


@dataclass
class ToolContext:
    session_id: str
    emit: Callable[[dict[str, Any]], Awaitable[None]]
    user_utterances: list[tuple[float, str]] = field(default_factory=list)  # (ts, text) finalised user speech
    current_user_text: str = ""
    drafts: dict[str, Draft] = field(default_factory=dict)
    ui_confirmed: set[str] = field(default_factory=set)

    def user_text_since(self, ts: float) -> str:
        parts = [t for (u_ts, t) in self.user_utterances if u_ts >= ts]
        return " ".join(parts + [self.current_user_text])


def _readback(kind: str, f: dict[str, Any]) -> str:
    if kind == "work_order":
        s = f"Create {f.get('priority', 'P2')} work order on {f.get('asset_id')}: '{f.get('title')}'"
        if f.get("fault_code"):
            s += f" (fault {f['fault_code']})"
        parts = f.get("reserve_parts") or []
        if parts:
            s += " and reserve " + ", ".join(f"{p.get('qty', 1)} x {p['part_number']}" + (f" from {p['store']}" if p.get("store") else "") for p in parts)
        return s + "."
    if kind == "fault_log":
        return f"Log {f.get('severity')} fault on {f.get('asset_id')}: {f.get('symptom')}" + (" - line stopped." if f.get("line_stopped") else ".")
    if kind == "part_reservation":
        return f"Reserve {f.get('qty', 1)} x {f.get('part_number')}" + (f" from {f['store']}" if f.get("store") else "") + (f" against {f['wo_id']}" if f.get("wo_id") else "") + "."
    return kind


def _execute(d: Draft, session_id: str) -> dict[str, Any]:
    f = d.fields
    if d.kind == "work_order":
        wo = systems.create_work_order(f, session_id)
        res = [systems.reserve_part({**p, "wo_id": wo["wo_id"]}, session_id) for p in (f.get("reserve_parts") or [])]
        return {"work_order": wo, "reservations": res}
    if d.kind == "fault_log":
        return {"fault": systems.log_fault(f, session_id)}
    if d.kind == "part_reservation":
        return {"reservation": systems.reserve_part(f, session_id)}
    return {"error": "unknown draft kind"}


async def execute_confirmed(ctx: ToolContext, draft_id: str, via: str) -> dict[str, Any]:
    d = ctx.drafts.get(draft_id)
    if not d or d.status != "pending":
        return {"error": f"No pending draft {draft_id}"}
    result = await asyncio.to_thread(_execute, d, ctx.session_id)
    d.status = "executed"
    systems.record_metric(ctx.session_id, "action_executed", 1, {"kind": d.kind, "via": via})
    await ctx.emit({"type": "action_executed", "draft_id": draft_id, "kind": d.kind, "via": via, "result": result})
    await ctx.emit({"type": "state_changed"})
    return {"status": "executed", "confirmed_via": via, **result}


async def run_tool(ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    from . import hospital
    if name in hospital.TOOL_NAMES:
        res = await asyncio.to_thread(hospital.run, name, args)
        if "error" not in res:
            systems.record_metric(ctx.session_id, "grounded_answer", 1, {"tool": name})
        return res
    if name == "search_knowledge":
        hits = await asyncio.to_thread(
            KB.search, args.get("query", ""), args.get("query_en", ""),
            systems.normalise_asset_id(args.get("asset_id")) or args.get("asset_id"), args.get("source_types"),
        )
        if hits:
            systems.record_metric(ctx.session_id, "grounded_answer", 1, {"query": args.get("query_en", "")})
        return {
            "results": hits,
            "instructions": "Answer only from these results. Mention the 1-2 most useful sources by short name "
                            "(e.g. 'HP-200 manual', 'ticket MT-2291'). If they do not answer the question, say so.",
        }
    if name == "get_asset_status":
        return await asyncio.to_thread(systems.get_asset_status, args.get("asset_id", ""))
    if name == "check_inventory":
        return await asyncio.to_thread(systems.check_inventory, args.get("part_query", ""), args.get("store"))
    if name in ("draft_work_order", "draft_fault_log", "draft_part_reservation"):
        kind = name.removeprefix("draft_")
        f = dict(args)
        if f.get("asset_id"):
            f["asset_id"] = systems.normalise_asset_id(f["asset_id"]) or f["asset_id"]
        draft = Draft(draft_id="D" + uuid.uuid4().hex[:6].upper(), kind=kind, fields=f, readback=_readback(kind, f), created=time.time())
        ctx.drafts[draft.draft_id] = draft
        systems.record_metric(ctx.session_id, "action_proposed", 1, {"kind": kind})
        await ctx.emit({"type": "action_pending", "draft_id": draft.draft_id, "kind": kind, "fields": f, "readback": draft.readback})
        return {"draft_id": draft.draft_id, "status": "awaiting_user_confirmation", "readback": draft.readback,
                "instructions": "Read this back to the user briefly in their language and ask them to confirm. Do not call confirm_action until they say yes."}
    if name == "confirm_action":
        did = args.get("draft_id", "")
        d = ctx.drafts.get(did)
        if not d:
            pending = [k for k, v in ctx.drafts.items() if v.status == "pending"]
            if len(pending) == 1:  # tolerate a garbled id when only one draft is open
                did, d = pending[0], ctx.drafts[pending[0]]
        if not d:
            return {"error": f"Unknown draft_id {did}"}
        if d.status != "pending":
            return {"status": d.status, "note": "Already handled."}
        if did in ctx.ui_confirmed:
            return await execute_confirmed(ctx, did, "screen_tap")
        if config.STRICT_CONFIRM:
            heard = ""
            for _ in range(8):  # transcription can trail the tool call by a few hundred ms
                heard = ctx.user_text_since(d.created)
                if is_affirmative(heard):
                    break
                await asyncio.sleep(0.25)
            if not is_affirmative(heard):
                await ctx.emit({"type": "guard_blocked", "draft_id": did, "heard": heard})
                return {"status": "blocked", "reason": "No explicit user confirmation heard after the read-back.",
                        "heard_from_user": heard, "instructions": "Ask the user to clearly say yes (or tap Confirm on screen). Do not retry until they do."}
        return await execute_confirmed(ctx, did, "voice")
    if name == "cancel_action":
        d = ctx.drafts.get(args.get("draft_id", ""))
        if d and d.status == "pending":
            d.status = "cancelled"
            await ctx.emit({"type": "action_cancelled", "draft_id": d.draft_id})
        return {"status": "cancelled"}
    if name == "capture_knowledge":
        note = await asyncio.to_thread(systems.save_knowledge_note, args, ctx.session_id)
        full = {**args, **note, "created_at": systems.now_iso()}
        await asyncio.to_thread(KB.add_note, full)
        await ctx.emit({"type": "knowledge_captured", "note": full})
        await ctx.emit({"type": "state_changed"})
        return {**note, "searchable_now": True, "note": "Saved to reviewer queue; already retrievable by search."}
    return {"error": f"Unknown tool {name}"}
