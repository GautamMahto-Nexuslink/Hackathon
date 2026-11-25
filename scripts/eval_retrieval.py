"""Cross-language retrieval benchmark.

Each case: a question as a technician would speak it (Hindi / Tamil script,
Hinglish, Tanglish, English), the English rewrite the Live model sends as
`query_en`, and the source(s) that actually answer it - often in a *different*
language from the question.

Reports hit@1, hit@3 and MRR for:
  * original-language query only
  * original + English pivot (what the agent actually sends)
Run:  uv run python -m scripts.eval_retrieval
"""
from __future__ import annotations

import json
import time

from server import systems
from server.knowledge import KB

CASES = [
    # (lang, query, query_en, asset, expected doc ids - any match counts)
    ("hinglish", "Line 2 ki press pe E-21 aa raha hai, oil bahut garam hai", "HP-200 E-21 hydraulic oil temperature high cause", "HP-200-02", ["MAN-HP200#1", "MAN-HP200#0", "MT-2291", "WIKI-KNOWN-ISSUES#0"]),
    ("hi", "प्रेस का तेल बहुत गरम हो रहा है, क्या करूँ?", "hydraulic press oil overheating what to do", "HP-200-02", ["MAN-HP200#1", "MT-2291", "WIKI-HP200-DAILY-HI#0", "WIKI-KNOWN-ISSUES#0"]),
    ("hinglish", "return filter kaise badalte hai, kitna time lagega", "how to replace return line filter element procedure time", "HP-200-02", ["MAN-HP200#2"]),
    ("hinglish", "HF-RT-10 nahi hai store mein, kya lagau?", "HF-RT-10 out of stock approved alternate", None, ["WIKI-KNOWN-ISSUES#1", "MT-2291"]),
    ("hi", "कूलर फैन से घर्र घर्र आवाज़ आ रही है", "oil cooler fan grinding noise bearing", "HP-200-05", ["MT-2240", "WIKI-HP200-DAILY-HI#1"]),
    ("en", "Ram is slow and pressure is only 165 bar", "HP-200 E-34 low pressure slow ram seal kit", "HP-200-02", ["MAN-HP200#3", "MT-2188"]),
    ("tanglish", "VMC-04 la spindle overload alarm vandhuchu, enna pannanum?", "VMC-850 SP-1021 spindle overload alarm fix", "VMC-850-04", ["MAN-VMC850#0", "MT-2302"]),
    ("ta", "வெல்டிங் ரோபோ செல் உள்ளே போகும் முன் என்ன செய்ய வேண்டும்?", "welding robot cell entry safety before opening door", "WLD-R07", ["EHS-HSR-2026-14#0"]),
    ("hinglish", "Hosur R07 robot cell ke andar jaane se pehle kya safety hai?", "welding robot cell entry safety T1 mode interlock", "WLD-R07", ["EHS-HSR-2026-14#0"]),
    ("tanglish", "R07 weld la porosity varudhu, enna check pannanum?", "weld porosity cause gas flow nozzle", "WLD-R07", ["EHS-HSR-2026-14#2", "MT-2310"]),
    ("en", "How often should we change the contact tip on the welding robot?", "contact tip replacement interval welding robot", "WLD-R07", ["EHS-HSR-2026-14#1", "CHAT-HSR-1116"]),
    ("hinglish", "compressor baar baar trip ho raha hai high temperature pe", "air compressor high discharge temperature trip T-HI", "AC-75-01", ["MAN-AC75#0", "MT-2275"]),
    ("hinglish", "hydraulic pe kaam karne se pehle kya karna zaroori hai", "lockout tagout before hydraulic maintenance", None, ["SOP-SAF-007#1", "SOP-SAF-007#0"]),
    ("hinglish", "VMC-04 coolant ka concentration kitna hona chahiye", "VMC coolant concentration target refractometer", "VMC-850-04", ["MAN-VMC850#3", "CHAT-CKN-1118"]),
    ("hi", "लाइट कर्टन को बायपास कर सकते हैं क्या?", "can light curtain be bypassed safety E-40", "HP-200-02", ["MAN-HP200#0", "WIKI-HP200-DAILY-HI#0"]),
    ("hinglish", "conveyor 3 ka belt left side ja raha hai", "conveyor belt tracking drifting left adjustment", "CNV-03", ["WIKI-KNOWN-ISSUES#2"]),
]


def score(use_pivot: bool) -> dict:
    hit1 = hit3 = mrr = 0.0
    per_lang: dict[str, list[int]] = {}
    t0 = time.perf_counter()
    for lang, q, qe, asset, expected in CASES:
        hits = KB.search(q, qe if use_pivot else "", asset, None, k=5)
        ids = [h["id"] for h in hits]
        rank = next((i + 1 for i, x in enumerate(ids) if x in expected), None)
        hit1 += rank == 1
        hit3 += bool(rank and rank <= 3)
        mrr += 1 / rank if rank else 0
        per_lang.setdefault(lang, []).append(1 if rank and rank <= 3 else 0)
    n = len(CASES)
    return {
        "hit@1": round(hit1 / n, 2), "hit@3": round(hit3 / n, 2), "MRR": round(mrr / n, 2),
        "hit@3_by_lang": {k: f"{sum(v)}/{len(v)}" for k, v in per_lang.items()},
        "avg_ms": round((time.perf_counter() - t0) * 1000 / n, 1),
    }


if __name__ == "__main__":
    systems.init_db()
    KB.load()
    mode = "hybrid (Gemini multilingual embeddings + BM25)" if KB.dense_ok else "lexical only (BM25; set GEMINI_API_KEY for dense)"
    print(f"{len(CASES)} questions, {len(KB.chunks)} chunks, retrieval: {mode}\n")
    print("original-language query only :", json.dumps(score(False), ensure_ascii=False))
    print("with English pivot (agent)    :", json.dumps(score(True), ensure_ascii=False))
