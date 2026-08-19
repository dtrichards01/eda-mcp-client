#!/usr/bin/env python3
"""Build Nokia SRL/SROS 26.7 documentation catalog (focused guides)."""
from __future__ import annotations

import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import httpx

OUT = Path("/home/clab/Projects/eda-mcp-client/eda_mcp_client/data/nokia_docs_index.json")
CACHE = Path("/home/clab/Projects/eda-mcp-client/data/nokia-docs/cache")

SRL_TITLES: dict[str, str] = {
    "vpn-services": "https://documentation.nokia.com/srlinux/26-7/title/vpn_services.html",
    "qos": "https://documentation.nokia.com/srlinux/26-7/title/qos.html",
    "mpls": "https://documentation.nokia.com/srlinux/26-7/title/mpls.html",
    "routing-protocols": "https://documentation.nokia.com/srlinux/26-7/title/routing-protocols.html",
}

SRL_SEEDS: dict[str, str] = {
    "advanced-solutions": (
        "https://documentation.nokia.com/srlinux/26-7/books/advanced-solutions/"
        "about-this-guide-advanced-solutions.html"
    ),
}

SROS_SEEDS: dict[str, str] = {
    "qos": "https://documentation.nokia.com/sr/26-7/7750-sr/books/qos/network-qos-policies.html",
    "layer-3-services": "https://documentation.nokia.com/sr/26-7/7x50-shared/layer-3-services/vprn-service.html",
    "router-configuration": (
        "https://documentation.nokia.com/sr/26-7/7x50-shared/router-configuration/ip-router-configuration.html"
    ),
}

SROS_PDFS: dict[str, str] = {
    "layer-3-services-guide": (
        "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/Layer_3_Services_Guide_IES_and_VPRN_26.7.R1.pdf"
    ),
    "router-configuration-guide": (
        "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/Router_Configuration_Guide_26.7.R1.pdf"
    ),
    "mpls-guide": "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/MPLS_Guide_26.7.R1.pdf",
    "segment-routing-guide": (
        "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/Segment_Routing_Guide_26.7.R1.pdf"
    ),
    "layer-2-services-guide": (
        "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/Layer_2_Services_and_EVPN_Guide_26.7.R1.pdf"
    ),
    "qos-guide": "https://documentation.nokia.com/sr/26-7/7750-sr/pdf/QoS_Guide_26.7.R1.pdf",
}


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        for k, v in attrs:
            if k == "href" and v:
                self.links.append(v)


def slug_title(slug: str) -> str:
    return re.sub(r"[-_]+", " ", slug).strip().title()


def chapter_id(platform: str, book: str, slug: str) -> str:
    return f"{platform}:{book}:{slug}"


def links_from_html(html: str, base: str) -> list[str]:
    p = LinkParser()
    p.feed(html)
    out: list[str] = []
    for href in p.links:
        if not href.endswith(".html"):
            continue
        full = urljoin(base, href).split("#")[0]
        if "documentation.nokia.com" not in full:
            continue
        out.append(full)
    return out


def discover_from_title(platform: str, book: str, title_url: str, client: httpx.Client) -> list[dict]:
    r = client.get(title_url)
    r.raise_for_status()
    entries: list[dict] = []
    seen: set[str] = set()
    for url in links_from_html(r.text, str(r.url)):
        if platform == "srl" and f"/books/{book}/" not in url:
            continue
        if url in seen:
            continue
        seen.add(url)
        slug = url.rsplit("/", 1)[-1].replace(".html", "")
        entries.append({
            "id": chapter_id(platform, book, slug),
            "platform": platform,
            "book": book,
            "title": slug_title(slug),
            "slug": slug,
            "url": url,
            "format": "html",
            "categories": [book.replace("-", " ")],
        })
    return entries


def discover_from_seed(platform: str, book: str, seed_url: str, client: httpx.Client) -> list[dict]:
    r = client.get(seed_url)
    r.raise_for_status()
    final = str(r.url)
    dir_prefix = final.rsplit("/", 1)[0] + "/"
    seen: set[str] = {final}
    queue = [final]
    while queue and len(seen) < 80:
        url = queue.pop(0)
        try:
            r2 = client.get(url)
        except Exception:
            continue
        if r2.status_code != 200:
            continue
        for link in links_from_html(r2.text, str(r2.url)):
            if not link.startswith(dir_prefix):
                continue
            if link not in seen:
                seen.add(link)
                queue.append(link)
    entries: list[dict] = []
    for url in sorted(seen):
        slug = url.rsplit("/", 1)[-1].replace(".html", "")
        entries.append({
            "id": chapter_id(platform, book, slug),
            "platform": platform,
            "book": book,
            "title": slug_title(slug),
            "slug": slug,
            "url": url,
            "format": "html",
            "categories": [book.replace("-", " ")],
        })
    return entries


def fetch_markdown(client: httpx.Client, url: str) -> str:
    from eda_mcp_client.web.eda_docs import html_to_markdown

    r = client.get(url)
    r.raise_for_status()
    return html_to_markdown(r.text)


def main() -> None:
    catalog: list[dict] = []
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for book, title_url in SRL_TITLES.items():
            try:
                catalog.extend(discover_from_title("srl", book, title_url, client))
                print(f"SRL title {book}: ok")
            except Exception as exc:
                print(f"SRL title {book}: ERR {exc}")
            time.sleep(0.2)
        for book, seed in SRL_SEEDS.items():
            try:
                catalog.extend(discover_from_seed("srl", book, seed, client))
                print(f"SRL seed {book}: ok")
            except Exception as exc:
                print(f"SRL seed {book}: ERR {exc}")
            time.sleep(0.2)
        for book, seed in SROS_SEEDS.items():
            try:
                catalog.extend(discover_from_seed("sros", book, seed, client))
                print(f"SROS seed {book}: ok")
            except Exception as exc:
                print(f"SROS seed {book}: ERR {exc}")
            time.sleep(0.2)

    for book, pdf_url in SROS_PDFS.items():
        catalog.append({
            "id": chapter_id("sros", book, "pdf"),
            "platform": "sros",
            "book": book,
            "title": slug_title(book),
            "slug": "pdf",
            "url": pdf_url,
            "format": "pdf",
            "categories": [book.replace("-", " "), "pdf guide"],
        })

    # dedupe by url
    by_url: dict[str, dict] = {}
    for e in catalog:
        by_url[e["url"]] = e
    catalog = list(by_url.values())
    print(f"catalog entries: {len(catalog)}")

    # optional: cache markdown for html chapters (slow)
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = 0
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for e in catalog:
            if e.get("format") != "html":
                continue
            path = CACHE / e["platform"] / e["book"] / f"{e['slug']}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                md = fetch_markdown(client, e["url"])
                path.write_text(md, encoding="utf-8")
                e["cache_path"] = str(path.relative_to(CACHE.parent.parent))
                e["summary"] = md[:400].replace("\n", " ")
                cached += 1
            except Exception:
                pass
            time.sleep(0.15)
    print(f"cached markdown: {cached}")

    payload = {
        "version": "26.7",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "focus": [
            "services", "routing", "qos", "advanced services", "segment routing", "mpls", "vpn",
        ],
        "sources": {
            "srl": "https://documentation.nokia.com/srlinux/26-7/",
            "sros": "https://documentation.nokia.com/sr/26-7/",
        },
        "chapters": catalog,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
