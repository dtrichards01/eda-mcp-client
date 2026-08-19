"""Deterministic SRL/SROS CLI → EQL mapper (no LLM required)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


_TRIGGER_RE = re.compile(
    r"(?is)^\s*(?:"
    r"eql\s+for\s*:?\s*"
    r"|convert\s+cli\s+to\s+eql\s*:?\s*"
    r"|cli\s*(?:to|/)?\s*eql\s*:?\s*"
    r"|to\s+eql\s*:?\s*"
    r"|map\s+cli\s*:?\s*"
    r"|translate\s+cli\s*:?\s*"
    r")"
)

# Bare CLI that looks like a show/info command (still convertible without trigger).
_BARE_CLI_RE = re.compile(
    r"(?is)^\s*(?:show|info)\s+(?:router|service|network-instance|system)\b"
)

# EDA service-domain queries that share a "show router …" prefix with device CLI.
# "show router interconnects" is an EDA overview, not SR OS/SRL CLI.
_EDA_DOMAIN_SHOW_RE = re.compile(
    r"(?i)^\s*show\s+(?:(?:router|bridge[\s-]?domain)\s+)?"
    r"(?:services?|fabrics?|alarms?|dci|interconnects?)\b"
)


@dataclass
class CliEqlMapping:
    cli: str
    platform: str  # srl | sros | unknown
    eql: str
    label: str
    description: str
    cli_only: bool = False
    counter_only: bool = False
    note_only: bool = False
    confidence: str = "high"  # high | medium | low
    alias_suggestion: str = ""
    category: str = "evpn"
    kind: str = "cli-map"
    source: str = "mapper"  # mapper | alias | curated

    def as_suggestion(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "description": self.description,
            "eql": self.eql,
            "platform": self.platform,
            "kind": self.kind,
            "cli_only": self.cli_only,
            "counter_only": self.counter_only,
            "note_only": self.note_only,
            "confidence": self.confidence,
            "tool": "run_eda_eql",
            "arguments": {"eql": self.eql},
            "save_alias": {
                "alias": self.alias_suggestion or self.label.lower(),
                "title": self.label,
                "platform": self.platform if self.platform in ("srl", "sros", "normal") else "any",
                "category": self.category,
                "description": self.description,
                "eql": self.eql,
                "cli_only": self.cli_only,
                "counter_only": self.counter_only,
                "note_only": self.note_only,
            },
            "cli": self.cli,
            "source": self.source,
        }


@dataclass
class CliEqlResult:
    triggered: bool
    cli: str
    platform: str
    mappings: list[CliEqlMapping] = field(default_factory=list)
    reasoning: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "triggered": self.triggered,
            "cli": self.cli,
            "platform": self.platform,
            "reasoning": self.reasoning,
            "mappings": [asdict(m) for m in self.mappings],
            "suggestions": [m.as_suggestion() for m in self.mappings],
        }


def extract_cli_from_query(query: str) -> tuple[bool, str]:
    """Return (explicit_trigger, cli_text)."""
    q = (query or "").strip()
    if not q:
        return False, ""
    m = _TRIGGER_RE.match(q)
    if m:
        cli = q[m.end() :].strip().strip("`").strip()
        return True, cli
    if _BARE_CLI_RE.match(q):
        return False, q.strip().strip("`").strip()
    return False, ""


def detect_platform(cli: str, hint: str | None = None) -> str:
    h = (hint or "").lower().strip()
    if h in ("srl", "sros", "srlinux", "sros"):
        return "srl" if h.startswith("srl") else "sros"
    c = (cli or "").lower()
    if "network-instance" in c or "info from state" in c or "bgp-rib" in c:
        return "srl"
    if re.search(r"\bshow\s+router\b", c) or re.search(r"\bshow\s+service\b", c):
        return "sros"
    if "sr linux" in c or "srlinux" in c:
        return "srl"
    if "sr os" in c or "sros" in c:
        return "sros"
    return "unknown"


def _norm_cli(cli: str) -> str:
    c = re.sub(r"\s+", " ", (cli or "").strip().lower())
    c = re.sub(r"^(?:srl|sros|sr\s*linux|sr\s*os)\s*[:\-]?\s*", "", c)
    return c


# Ordered rules: first match wins within a platform pass.
# Patterns are searched against normalized CLI.
_RULES: list[dict[str, Any]] = [
    # --- SRL EVPN ---
    {
        "platform": "srl",
        "patterns": (
            r"bgp.*evpn.*mac(?:-ip)?(?:\s|$)",
            r"evpn.*mac(?:-ip)?(?:\s|$)",
            r"mac-ip-route",
            r"routes?\s+evpn\s+mac\b",
        ),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.mac-ip-route",
        "label": "SRL · BGP EVPN MAC/IP (T2 local-rib)",
        "description": "Maps to SRL EVPN type-2 mac-ip-route (path-only).",
        "alias": "srl bgp routes evpn mac",
        "category": "evpn",
    },
    {
        "platform": "srl",
        "patterns": (
            r"bgp.*evpn.*ip[- ]?prefix.*(?:rib-in|hunt|received)",
            r"evpn.*ip[- ]?prefix.*(?:rib-in|hunt)",
        ),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ip-prefix-route",
        "label": "SRL · BGP EVPN ip-prefix (T5 rib-in-post)",
        "description": "Maps to SRL EVPN type-5 rib-in-post ip-prefix-route.",
        "alias": "srl bgp routes evpn ip-prefix hunt",
        "category": "evpn",
    },
    {
        "platform": "srl",
        "patterns": (
            r"bgp.*evpn.*ip[- ]?prefix.*(?:rib-out|advertis)",
            r"evpn.*ip[- ]?prefix.*(?:rib-out|advertis)",
        ),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route",
        "label": "SRL · BGP EVPN ip-prefix (T5 rib-out-post)",
        "description": "Maps to SRL EVPN type-5 rib-out-post ip-prefix-route.",
        "alias": "srl evpn t5 rib-out",
        "category": "evpn",
    },
    {
        "platform": "srl",
        "patterns": (
            r"bgp.*evpn.*ip[- ]?prefix",
            r"routes?\s+evpn\s+ip[- ]?prefix",
            r"ip-prefix-route",
        ),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route",
        "label": "SRL · BGP EVPN ip-prefix (T5 local-rib)",
        "description": "Maps to SRL EVPN type-5 local-rib ip-prefix-route (path-only).",
        "alias": "srl bgp routes evpn ip-prefix",
        "category": "evpn",
    },
    {
        "platform": "srl",
        "patterns": (r"evpn.*auto[- ]?disc", r"ethernet-ad-route", r"routes?\s+evpn\s+auto-disc"),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ethernet-ad-route",
        "label": "SRL · BGP EVPN auto-disc (T1)",
        "description": "SRL EVPN T1 ethernet-ad local-rib (often empty on single-homed labs).",
        "alias": "srl bgp routes evpn auto-disc",
        "category": "evpn",
        "note_only": True,
    },
    {
        "platform": "srl",
        "patterns": (r"evpn.*incl[- ]?mcast", r"imet-route", r"routes?\s+evpn\s+incl-mcast"),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.imet-route",
        "label": "SRL · BGP EVPN incl-mcast (T3 IMET)",
        "description": "SRL EVPN type-3 IMET local-rib.",
        "alias": "srl evpn t3 local",
        "category": "evpn",
    },
    {
        "platform": "srl",
        "patterns": (r"evpn.*eth[- ]?seg", r"ethernet-segment-route", r"routes?\s+evpn\s+eth-seg"),
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ethernet-segment-route",
        "label": "SRL · BGP EVPN eth-seg (T4)",
        "description": "SRL EVPN T4 ethernet-segment (often empty without multi-homing).",
        "alias": "srl evpn t4 local",
        "category": "evpn",
        "note_only": True,
    },
    {
        "platform": "srl",
        "patterns": (r"route-table.*ipv4", r"show\s+network-instance\s+\S+\s+route-table\s+ipv4"),
        "eql": ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route",
        "label": "SRL · IPv4 route-table",
        "description": "SRL network-instance IPv4 unicast route-table.",
        "alias": "srl ipv4 routes",
        "category": "routes",
    },
    {
        "platform": "srl",
        "patterns": (r"mac-table", r"bridge-table.*mac", r"show\s+network-instance\s+\S+\s+bridge-table"),
        "eql": ".namespace.node.srl.network-instance.bridge-table.mac-table.mac",
        "label": "SRL · MAC table",
        "description": "SRL bridge-table MAC entries.",
        "alias": "srl mac table",
        "category": "mac",
    },
    # --- SROS EVPN (honest cli_only where no per-route RIB) ---
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\s+ip[- ]?prefix(?:\s+hunt)?", r"routes\s+evpn\s+ip[- ]?prefix"),
        "eql": ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
        "label": "SROS · BGP EVPN ip-prefix (CLI-only → VPRN RT proxy)",
        "description": (
            "CLI-only: show router bgp routes evpn ip-prefix has no per-route EVPN RIB in EQL. "
            "Closest proxy: installed VPRN IPv4 route-table (evpn-ifl / bgp-vpn)."
        ),
        "alias": "sros bgp routes evpn ip-prefix",
        "category": "evpn",
        "cli_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\s+mac\b", r"routes\s+evpn\s+mac\b"),
        "eql": ".namespace.node.sros.state.service.vpls.fdb.mac",
        "label": "SROS · BGP EVPN mac (CLI-only → VPLS FDB proxy)",
        "description": (
            "CLI-only: show router bgp routes evpn mac — no per-route T2 RIB in EQL. "
            "Closest proxy: VPLS FDB MAC (often empty even when BGP MAC routes exist)."
        ),
        "alias": "sros bgp routes evpn mac",
        "category": "evpn",
        "cli_only": True,
        "note_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\s+auto-disc", r"routes\s+evpn\s+auto-disc"),
        "eql": ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn",
        "label": "SROS · BGP EVPN auto-disc (CLI-only → family-prefix)",
        "description": "CLI-only T1 — proxy: EVPN family-prefix neighbor counts.",
        "alias": "sros bgp routes evpn auto-disc",
        "category": "evpn",
        "cli_only": True,
        "counter_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\s+eth-seg", r"routes\s+evpn\s+eth-seg"),
        "eql": ".namespace.node.sros.state.service.system.bgp.evpn.ethernet-segment",
        "label": "SROS · BGP EVPN eth-seg (CLI-only → ES state)",
        "description": "CLI-only T4 — closest EQL: ethernet-segment state (not BGP RIB).",
        "alias": "sros bgp routes evpn eth-seg",
        "category": "evpn",
        "cli_only": True,
        "note_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\s+incl-mcast", r"routes\s+evpn\s+incl-mcast"),
        "eql": ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn",
        "label": "SROS · BGP EVPN incl-mcast (CLI-only → routes-per-family)",
        "description": "CLI-only T3 — proxy: EVPN routes-per-family counts.",
        "alias": "sros bgp routes evpn incl-mcast",
        "category": "evpn",
        "cli_only": True,
        "counter_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+evpn\b", r"show\s+router\s+bgp\s+routes\s+evpn\b"),
        "eql": ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn",
        "label": "SROS · BGP EVPN routes (CLI-only → family counts)",
        "description": (
            "CLI-only: show router bgp routes evpn — EQL has no per-route EVPN RIB. "
            "Closest: routes-per-family EVPN counts (+ family-prefix per neighbor)."
        ),
        "alias": "sros bgp routes evpn",
        "category": "evpn",
        "cli_only": True,
        "counter_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"bgp\s+routes\s+vpn-ipv4", r"routes\s+vpn-ipv4"),
        "eql": ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.vpn-ipv4",
        "label": "SROS · BGP vpn-ipv4 (CLI-only → family counts)",
        "description": "CLI-only vpn-ipv4 RIB — proxy: routes-per-family vpn-ipv4 counts.",
        "alias": "sros bgp routes vpn-ipv4",
        "category": "vpn",
        "cli_only": True,
        "counter_only": True,
    },
    {
        "platform": "sros",
        "patterns": (r"show\s+router\s+route-table", r"route-table\s+unicast"),
        "eql": ".namespace.node.sros.state.router.route-table.unicast.ipv4.route",
        "label": "SROS · Base IPv4 route-table",
        "description": "Base router IPv4 unicast routes.",
        "alias": "sros base routes",
        "category": "routes",
    },
    {
        "platform": "sros",
        "patterns": (r"show\s+service\s+id\s+\S+\s+.*routes?", r"vprn.*route-table"),
        "eql": ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
        "label": "SROS · VPRN IPv4 route-table",
        "description": "Service VRF IPv4 routes (protocol often evpn-ifl / bgp-vpn).",
        "alias": "sros vprn routes",
        "category": "routes",
    },
]


def _match_rules(cli_norm: str, platform: str) -> list[CliEqlMapping]:
    out: list[CliEqlMapping] = []
    for rule in _RULES:
        if platform not in ("unknown",) and rule["platform"] != platform:
            continue
        if platform == "unknown" and not any(re.search(p, cli_norm) for p in rule["patterns"]):
            continue
        if not any(re.search(p, cli_norm) for p in rule["patterns"]):
            continue
        out.append(
            CliEqlMapping(
                cli=cli_norm,
                platform=rule["platform"],
                eql=rule["eql"],
                label=rule["label"],
                description=rule["description"],
                cli_only=bool(rule.get("cli_only")),
                counter_only=bool(rule.get("counter_only")),
                note_only=bool(rule.get("note_only")),
                confidence="high" if platform != "unknown" else "medium",
                alias_suggestion=rule.get("alias") or "",
                category=rule.get("category") or "general",
                source="mapper",
            )
        )
        # Prefer first hit per platform family for high confidence; still allow
        # collecting alternate platform hits when unknown.
        if platform != "unknown":
            break
    return out


def _alias_fallbacks(cli_norm: str, platform: str, limit: int = 5) -> list[CliEqlMapping]:
    """Fuzzy match durable aliases when rule table misses."""
    try:
        from eda_mcp_client.web.eql_aliases import list_aliases
    except Exception:
        return []
    tokens = [t for t in re.split(r"[^a-z0-9]+", cli_norm) if len(t) > 2]
    if not tokens:
        return []
    scored: list[tuple[int, dict[str, Any]]] = []
    for a in list_aliases(enabled_only=True):
        if platform in ("srl", "sros") and a.get("platform") not in (platform, "any"):
            continue
        blob = " ".join(
            str(a.get(k) or "") for k in ("alias", "title", "description", "eql")
        ).lower()
        score = sum(1 for t in tokens if t in blob)
        if score >= 2:
            scored.append((score, a))
    scored.sort(key=lambda x: (-x[0], x[1].get("alias") or ""))
    out: list[CliEqlMapping] = []
    for score, a in scored[:limit]:
        out.append(
            CliEqlMapping(
                cli=cli_norm,
                platform=str(a.get("platform") or platform or "any"),
                eql=str(a.get("eql") or ""),
                label=str(a.get("title") or a.get("alias") or "Alias match"),
                description=str(a.get("description") or f"Matched alias `{a.get('alias')}` (score {score})."),
                cli_only=bool(a.get("cli_only")),
                counter_only=bool(a.get("counter_only")),
                note_only=bool(a.get("note_only")),
                confidence="medium" if score >= 3 else "low",
                alias_suggestion=str(a.get("alias") or ""),
                category=str(a.get("category") or "general"),
                source="alias",
            )
        )
    return out


def map_cli_to_eql(query_or_cli: str, *, platform_hint: str | None = None) -> CliEqlResult:
    """Map a CLI command (or chat trigger phrase) to EQL suggestion(s)."""
    triggered, cli = extract_cli_from_query(query_or_cli)
    if not cli:
        # Allow callers to pass raw CLI without trigger detection
        cli = (query_or_cli or "").strip()
        triggered = False
    if not cli:
        return CliEqlResult(triggered=False, cli="", platform="unknown", reasoning="Empty CLI")

    platform = detect_platform(cli, platform_hint)
    cli_norm = _norm_cli(cli)
    mappings = _match_rules(cli_norm, platform)

    # If platform unknown, try both rule sets via platform=unknown path already,
    # then prefer alias fallbacks.
    if not mappings:
        mappings = _alias_fallbacks(cli_norm, platform)

    if not mappings and platform == "unknown":
        # Try both platforms explicitly
        for plat in ("srl", "sros"):
            mappings.extend(_match_rules(cli_norm, plat))
        if not mappings:
            mappings = _alias_fallbacks(cli_norm, "unknown")

    # Deduplicate by eql
    seen: set[str] = set()
    uniq: list[CliEqlMapping] = []
    for m in mappings:
        if not m.eql or m.eql in seen:
            continue
        seen.add(m.eql)
        uniq.append(m)
    mappings = uniq

    if mappings:
        top = mappings[0]
        reason = (
            f"CLI→EQL ({top.platform}): `{cli_norm}` → `{top.eql}`"
            + (" [CLI-only proxy]" if top.cli_only else "")
        )
    else:
        reason = (
            f"No deterministic EQL mapping for `{cli_norm}`. "
            "Try `eql for: show network-instance …` (SRL) or check aliases / EQL autocomplete."
        )

    return CliEqlResult(
        triggered=triggered or bool(_BARE_CLI_RE.match(query_or_cli or "")),
        cli=cli_norm,
        platform=platform if platform != "unknown" else (mappings[0].platform if mappings else "unknown"),
        mappings=mappings,
        reasoning=reason,
    )


def is_cli_to_eql_query(query: str) -> bool:
    triggered, cli = extract_cli_from_query(query)
    if triggered and cli:
        return True
    # Bare show router / show network-instance with convert-ish keywords nearby
    q = (query or "").lower()
    if triggered:
        return True
    if "convert" in q and "cli" in q and "eql" in q:
        return True
    if q.strip().startswith("eql for"):
        return True
    return False


def plan_cli_to_eql(query: str) -> list[dict[str, Any]] | None:
    """Prefetch planner: returns synthetic `_cli_to_eql` tool call."""
    if not is_cli_to_eql_query(query) and not _BARE_CLI_RE.match((query or "").strip()):
        # Allow bare CLI only when it looks like show router/network-instance
        triggered, cli = extract_cli_from_query(query)
        if not triggered:
            return None
        if not cli:
            return None

    # Bare CLI without trigger: only treat as CLI→EQL when it looks like a real CLI
    # and includes convert keywords OR explicit trigger OR starts with show router/ni
    triggered, _ = extract_cli_from_query(query)
    q = (query or "").strip()
    if not triggered and not _BARE_CLI_RE.match(q):
        return None
    # Avoid stealing normal "show services" style EDA queries
    if not triggered and _EDA_DOMAIN_SHOW_RE.match(q):
        return None

    result = map_cli_to_eql(query)
    if not result.cli:
        return None
    return [
        {
            "name": "_cli_to_eql",
            "arguments": result.to_dict(),
            "_reason": result.reasoning,
        }
    ]
