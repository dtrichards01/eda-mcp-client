"""Nokia SR Linux / SR OS documentation search and fetch (26.7 focused guides)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "nokia_docs_index.json"
_DATA_ROOT = Path(__file__).resolve().parent.parent.parent / "data"
_CACHE_ROOT = _DATA_ROOT / "nokia-docs" / "cache"

_PLATFORM_HINTS = re.compile(
    r"\b(?:srl|sr[\s-]?linux|sros|sr[\s-]?os|timos|7750|7950|vprn|vpls)\b", re.I
)
_CONCEPT_HINTS = re.compile(
    r"\b(?:routing|route|bgp|ospf|isis|mpls|ldp|segment[\s-]?routing|srv6|evpn|vxlan|"
    r"vpn|vprn|vpls|qos|policy|traffic|classifier|queue|scheduler|"
    r"mac-vrf|ip-vrf|irb|esi|imet|underlay|overlay|p2mp|te\s+tunnel)\b",
    re.I,
)
_DOCS_QUERY_HINTS = re.compile(
    r"\b(?:how\s+(?:does|do|to|can)|what\s+is|what\s+are|explain|configure|configuration|"
    r"documentation|guide|manual|chapter|concept|meaning|difference\s+between)\b",
    re.I,
)


@lru_cache(maxsize=1)
def load_index() -> dict[str, Any]:
    if not _INDEX_PATH.is_file():
        return {"version": "26.7", "chapters": [], "sources": {}}
    return json.loads(_INDEX_PATH.read_text(encoding="utf-8"))


def catalog_chapters() -> list[dict[str, Any]]:
    return list(load_index().get("chapters") or [])


def _tokens(query: str) -> list[str]:
    q = re.sub(r"[^\w\s-]", " ", (query or "").lower())
    return [t for t in re.split(r"\s+", q) if len(t) > 2]


def _score_chapter(query: str, chapter: dict[str, Any]) -> int:
    q = (query or "").lower()
    score = 0
    blob = " ".join(
        str(chapter.get(k, "")) for k in ("title", "slug", "book", "platform", "summary")
    ).lower()
    blob += " " + " ".join(chapter.get("categories") or [])
    for tok in _tokens(query):
        if tok in blob:
            score += len(tok) + 2
    if _PLATFORM_HINTS.search(q):
        if "srl" in q or "linux" in q:
            if chapter.get("platform") == "srl":
                score += 8
        if any(x in q for x in ("sros", "sr os", "timos", "7750", "7950", "vprn")):
            if chapter.get("platform") == "sros":
                score += 8
    if chapter.get("format") == "pdf" and "pdf" in q:
        score += 5
    if "/books/" in chapter.get("url", "") or "/7x50-shared/" in chapter.get("url", ""):
        score += 4
    return score


def search_nokia_docs(query: str, limit: int = 6, platform: str | None = None) -> list[dict[str, Any]]:
    scored: list[tuple[int, dict[str, Any]]] = []
    for ch in catalog_chapters():
        if platform and ch.get("platform") != platform:
            continue
        s = _score_chapter(query, ch)
        if s >= 4:
            scored.append((s, ch))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [{**ch, "score": s} for s, ch in scored[: max(limit, 1)]]


def is_nokia_platform_query(query: str) -> bool:
    return bool(_PLATFORM_HINTS.search(query or ""))


def is_nokia_docs_query(query: str) -> bool:
    q = query or ""
    if not q:
        return False
    if "documentation.nokia.com" in q.lower():
        return True
    if is_nokia_platform_query(q) and _CONCEPT_HINTS.search(q):
        return True
    if _DOCS_QUERY_HINTS.search(q) and _CONCEPT_HINTS.search(q):
        return True
    if _CONCEPT_HINTS.search(q) and not re.search(
        r"\b(?:eda|eql|mcp|keycloak|transaction)\b", q, re.I
    ):
        if is_nokia_platform_query(q) or _DOCS_QUERY_HINTS.search(q):
            return True
    return False


def is_nokia_docs_guidance_query(query: str) -> bool:
    if not is_nokia_docs_query(query):
        return False
    hits = search_nokia_docs(query, limit=3)
    if len(hits) >= 2:
        return hits[0].get("score", 0) - hits[1].get("score", 0) <= 6
    return len(hits) == 0


def resolve_chapter(topic: str) -> dict[str, Any] | None:
    raw = (topic or "").strip()
    if not raw:
        return None
    if raw.startswith("http"):
        for ch in catalog_chapters():
            if ch.get("url") == raw.rstrip("/"):
                return ch
        return {
            "url": raw,
            "title": raw.rsplit("/", 1)[-1],
            "format": "html" if not raw.lower().endswith(".pdf") else "pdf",
            "platform": "unknown",
            "book": "",
        }
    key = raw.lower().replace(" ", "-")
    for ch in catalog_chapters():
        if ch.get("id") == raw or ch.get("slug", "").lower() == key:
            return ch
        if ch.get("book", "").lower() == key and ch.get("slug") == "pdf":
            return ch
    for ch in catalog_chapters():
        if key in ch.get("book", "").lower() or key in ch.get("title", "").lower():
            return ch
    return None


def _read_cached_markdown(chapter: dict[str, Any]) -> str | None:
    rel = chapter.get("cache_path")
    if rel:
        path = _DATA_ROOT / str(rel)
        if path.is_file():
            return path.read_text(encoding="utf-8")
    alt = _CACHE_ROOT / str(chapter.get("platform", "")) / str(chapter.get("book", "")) / f"{chapter.get('slug')}.md"
    if alt.is_file():
        return alt.read_text(encoding="utf-8")
    return None


async def fetch_nokia_docs_markdown(url: str, *, verify_ssl: bool = True) -> str:
    from eda_mcp_client.web.eda_docs import html_to_markdown
    import httpx

    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True, verify=verify_ssl) as client:
        r = await client.get(url, headers={"User-Agent": "eda-mcp-client/0.1"})
        r.raise_for_status()
        if url.lower().endswith(".pdf"):
            raise ValueError("PDF guide — open the URL in browser.")
        return html_to_markdown(r.text)


def format_nokia_docs_result(chapter: dict[str, Any], text: str) -> dict[str, Any]:
    from eda_mcp_client.web.eda_docs import docs_summary_excerpt

    title = chapter.get("title") or "Nokia documentation"
    platform = (chapter.get("platform") or "").upper()
    book = chapter.get("book") or ""
    excerpt = (text or "").strip()
    if len(excerpt) > 12000:
        excerpt = excerpt[:12000] + "\n\n…(truncated)"
    return {
        "type": "text",
        "title": f"{platform} Docs — {title}" + (f" ({book})" if book else ""),
        "summary": docs_summary_excerpt(excerpt),
        "markdown": excerpt,
        "url": chapter.get("url"),
        "platform": chapter.get("platform"),
        "book": book,
        "format": chapter.get("format", "html"),
    }


async def read_nokia_docs(topic: str, *, verify_ssl: bool = True) -> dict[str, Any]:
    chapter = resolve_chapter(topic)
    if not chapter:
        hits = search_nokia_docs(topic, limit=1)
        chapter = hits[0] if hits else None
    if not chapter:
        raise ValueError(
            f"No Nokia docs match {topic!r}. Try search_nokia_docs or book slug (vpn-services, qos, mpls)."
        )
    if chapter.get("format") == "pdf":
        return format_nokia_docs_result(
            chapter,
            f"PDF guide: {chapter.get('url')}\n\nOpen this URL for the full {chapter.get('title')} (SR OS 26.7).",
        )
    cached = _read_cached_markdown(chapter)
    if cached:
        return format_nokia_docs_result(chapter, cached)
    text = await fetch_nokia_docs_markdown(str(chapter["url"]), verify_ssl=verify_ssl)
    return format_nokia_docs_result(chapter, text)


def nokia_doc_suggestions(query: str, limit: int = 6) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ch in search_nokia_docs(query, limit=limit):
        out.append({
            "key": ch.get("id"),
            "label": f"{(ch.get('platform') or '').upper()} — {ch.get('title')}",
            "description": f"{ch.get('book', '').replace('-', ' ')} · {ch.get('format', 'html')}",
            "url": ch.get("url"),
            "tool": "read_nokia_docs",
            "arguments": {"topic": ch.get("id") or ch.get("slug")},
            "reason": f"score={ch.get('score')}",
        })
    return out
