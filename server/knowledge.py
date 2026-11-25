"""Multi-source, cross-language knowledge retrieval.

Sources: manuals & SOPs (markdown, EN), wiki pages (EN / HI), safety circulars
(TA), maintenance tickets (EN / Hinglish / Tanglish) and shift chat threads.

Retrieval is hybrid and language-agnostic:
  1. Dense: multilingual Gemini embeddings over original text  -> a Hindi
     question can hit an English manual and vice-versa.
  2. Lexical: BM25 over original text + an English "pivot" gloss produced at
     ingestion time (for non-English sources) and an English query rewrite
     produced by the Live model in the tool call (`query_en`).
  3. Reciprocal-rank fusion, with a boost for the asset the user is standing at.
If embeddings are unavailable (offline / no key), lexical-only still works.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from . import config

log = logging.getLogger("saathi.knowledge")

SOURCE_LABEL = {
    "manual": "Manual", "sop": "SOP", "wiki": "Wiki", "safety_circular": "Safety circular",
    "ticket": "Past ticket", "chat": "Shift chat", "captured_note": "Field note",
}


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    source_type: str
    language: str
    assets: list[str]
    url: str
    text: str            # original-language text (what we cite)
    gloss_en: str = ""   # English pivot for non-English sources
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def index_text(self) -> str:
        return f"{self.title}. {self.section}. {self.text} {self.gloss_en}".strip()


_TOKEN_RE = re.compile(r"[\wऀ-ॿ஀-௿\-]+", re.UNICODE)
_STOP = set("the a an is are of to in on and or for with at by be it this that from as was were".split())


def tokenize(s: str) -> list[str]:
    toks = [t.lower() for t in _TOKEN_RE.findall(s)]
    out = []
    for t in toks:
        if t in _STOP:
            continue
        out.append(t)
        if "-" in t:  # 'hf-rt-10' -> also 'hfrt10' so 'HF RT 10' spoken forms match
            out.append(t.replace("-", ""))
    return out


def _parse_markdown(path) -> list[Chunk]:
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    meta: dict[str, str] = {}
    body = raw
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
        body = m.group(2)
    chunks = []
    for i, sec in enumerate(re.split(r"\n(?=## )", body.strip())):
        lines = sec.strip().splitlines()
        heading = lines[0].lstrip("# ").strip() if lines and lines[0].startswith("## ") else ""
        content = "\n".join(lines[1:] if heading else lines)
        gloss = " ".join(re.findall(r"<!--\s*en:(.*?)-->", content, re.S)).strip()
        content = re.sub(r"<!--.*?-->", "", content, flags=re.S).strip()
        if not content:
            continue
        chunks.append(Chunk(
            chunk_id=f"{meta.get('id', path.stem)}#{i}", doc_id=meta.get("id", path.stem),
            title=meta.get("title", path.stem), section=heading, source_type=meta.get("source_type", "doc"),
            language=meta.get("language", "en"), assets=[a.strip() for a in meta.get("assets", "").split(",") if a.strip()],
            url=meta.get("url", ""), text=content, gloss_en=gloss, meta={"plant": meta.get("plant", "")},
        ))
    return chunks


def _parse_records(path) -> list[Chunk]:
    out = []
    for r in json.loads(path.read_text(encoding="utf-8")):
        title = r.get("title") or f"{r.get('channel', '')} - {r.get('date', '')}"
        text = r["text"] + (f"\nResolution: {r['resolution']}" if r.get("resolution") else "")
        out.append(Chunk(
            chunk_id=r["id"], doc_id=r["id"], title=title, section=r.get("date") or r.get("created", ""),
            source_type=r["source_type"], language=r.get("language", "en"), assets=[r.get("asset", "")],
            url=f"{'cmms://tickets' if r['source_type'] == 'ticket' else 'chat://'}/{r['id']}", text=text,
            gloss_en=r.get("gloss_en", ""), meta={k: r[k] for k in ("created", "closed", "channel", "date") if k in r},
        ))
    return out


class KnowledgeBase:
    def __init__(self) -> None:
        self.chunks: list[Chunk] = []
        self.bm25: BM25Okapi | None = None
        self.emb: np.ndarray | None = None
        self.dense_ok = False
        self._client = None
        self._lock = threading.Lock()

    # ---- ingestion --------------------------------------------------------
    def load(self) -> None:
        chunks: list[Chunk] = []
        # Only Saathi-format sources: markdown with front matter, JSON record lists carrying "source_type".
        # Other datasets that share the folder (e.g. the synthetic hospital CSV/JSON files) are skipped.
        for p in sorted(config.KNOWLEDGE_DIR.glob("*.md")):
            if p.read_text(encoding="utf-8")[:4] == "---\n":
                chunks += _parse_markdown(p)
        for p in sorted(config.KNOWLEDGE_DIR.glob("*.json")):
            with open(p, encoding="utf-8") as fh:
                head = fh.read(600)
            if head.lstrip().startswith("[") and '"source_type"' in head:
                chunks += _parse_records(p)
        from . import systems  # captured notes from the field (bonus feature)
        for n in systems.list_state()["knowledge_notes"]:
            chunks.append(self._note_chunk(n))
        self.chunks = chunks
        self._rebuild_lexical()
        self._embed_all()
        log.info("knowledge base: %d chunks, dense=%s", len(self.chunks), self.dense_ok)

    def _note_chunk(self, n: dict[str, Any]) -> Chunk:
        return Chunk(
            chunk_id=n["note_id"], doc_id=n["note_id"], title=n["title"], section=f"captured {n['created_at'][:10]}",
            source_type="captured_note", language=n.get("language", ""), assets=[n.get("asset_id", "")],
            url=f"kb://notes/{n['note_id']}", text=n["content"], gloss_en=n.get("content_en", ""),
            meta={"status": n.get("status", "pending_review")},
        )

    def add_note(self, note: dict[str, Any]) -> None:
        c = self._note_chunk(note)
        with self._lock:
            self.chunks.append(c)
            self._rebuild_lexical()
            if self.dense_ok and self.emb is not None:
                v = self._embed([c.index_text], "RETRIEVAL_DOCUMENT")
                if v is not None:
                    self.emb = np.vstack([self.emb, v])
                else:
                    self.emb = np.vstack([self.emb, np.zeros((1, self.emb.shape[1]), dtype=np.float32)])

    def _rebuild_lexical(self) -> None:
        self.bm25 = BM25Okapi([tokenize(c.index_text) for c in self.chunks])

    def _client_or_none(self):
        if self._client is None and config.has_credentials():
            self._client = config.make_client()
        return self._client

    def _embed(self, texts: list[str], task: str) -> np.ndarray | None:
        client = self._client_or_none()
        if client is None:
            return None
        from google.genai import types

        vecs = []
        try:
            for i in range(0, len(texts), 64):
                res = client.models.embed_content(
                    model=config.EMBED_MODEL, contents=texts[i:i + 64],
                    config=types.EmbedContentConfig(task_type=task, output_dimensionality=config.EMBED_DIM),
                )
                vecs += [e.values for e in res.embeddings]
        except Exception as e:  # noqa: BLE001 - degrade to lexical-only
            log.warning("embedding failed (%s); lexical-only retrieval", e)
            return None
        arr = np.asarray(vecs, dtype=np.float32)
        return arr / (np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9)

    def _embed_all(self) -> None:
        texts = [c.index_text for c in self.chunks]
        key = hashlib.sha256((config.EMBED_MODEL + str(config.EMBED_DIM) + "\x00".join(texts)).encode()).hexdigest()[:16]
        cache = config.CACHE_DIR / f"emb_{key}.npy"
        if cache.exists():
            self.emb, self.dense_ok = np.load(cache), True
            return
        emb = self._embed(texts, "RETRIEVAL_DOCUMENT")
        if emb is not None:
            config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            np.save(cache, emb)
            self.emb, self.dense_ok = emb, True

    # ---- search -----------------------------------------------------------
    def search(self, query: str, query_en: str = "", asset_id: str | None = None,
               source_types: list[str] | None = None, k: int = 5) -> list[dict[str, Any]]:
        with self._lock:
            n = len(self.chunks)
            if n == 0:
                return []
            rankings: list[list[int]] = []
            # lexical over original query and English rewrite
            for q in {query, query_en} - {""}:
                scores = self.bm25.get_scores(tokenize(q))
                if scores.max() > 0:
                    rankings.append([int(i) for i in np.argsort(-scores)[:20] if scores[i] > 0])
            # dense, multilingual
            if self.dense_ok and self.emb is not None:
                qs = [q for q in [query, query_en] if q]
                qv = self._embed(qs, "RETRIEVAL_QUERY")
                if qv is not None:
                    for v in qv:
                        sims = self.emb[: n] @ v
                        rankings.append([int(i) for i in np.argsort(-sims)[:20]])
            fused: dict[int, float] = {}
            for r in rankings:
                for rank, idx in enumerate(r):
                    fused[idx] = fused.get(idx, 0.0) + 1.0 / (60 + rank)
            aid = (asset_id or "").upper()
            family = aid.rsplit("-", 1)[0] if aid.count("-") >= 2 else aid
            for idx in list(fused):
                c = self.chunks[idx]
                if aid and (aid in c.assets):
                    fused[idx] *= 1.35
                elif family and any(a.startswith(family) for a in c.assets):
                    fused[idx] *= 1.15
                elif "ALL" in c.assets:
                    fused[idx] *= 1.05
            order = sorted(fused, key=lambda i: -fused[i])
            if source_types:
                order = [i for i in order if self.chunks[i].source_type in source_types] or order
            out = []
            for rank, i in enumerate(order[:k], 1):
                c = self.chunks[i]
                out.append({
                    "cite": f"S{rank}", "id": c.chunk_id, "source": SOURCE_LABEL.get(c.source_type, c.source_type),
                    "source_type": c.source_type, "title": c.title, "section": c.section, "language": c.language,
                    "assets": c.assets, "url": c.url, "text": c.text[:900],
                    "english_gloss": c.gloss_en[:600] if c.language != "en" else "",
                    "score": round(fused[i], 4), **({"status": c.meta["status"]} if "status" in c.meta else {}),
                })
            return out


KB = KnowledgeBase()
