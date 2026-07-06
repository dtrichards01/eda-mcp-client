"""VirtualNetwork (vnet) service template — partial spec exposure with validation."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

VNET_API_VERSION = "services.eda.nokia.com/v2"
VNET_KIND = "VirtualNetwork"
VNET_TEMPLATE_VERSION = "virtualnetwork/v1"
VNET_TEMPLATE_ANNOTATION = "eda.nokia.com/created-by"
VNET_TEMPLATE_ANNOTATION_VALUE = "eda-mcp-client-vnet-template"

DEFAULT_EVI_POOL = "evi-pool"
DEFAULT_VNI_POOL = "vni-pool"
DEFAULT_TUNNEL_INDEX_POOL = "tunnel-index-pool"
DEFAULT_MAC_LEARNING_ENABLED = True

VNET_PROFILE_L2_ONLY = "l2-only"
VNET_PROFILE_L2_IRB = "l2-irb"
VNET_PROFILE_L3_ROUTED_ONLY = "l3-routed-only"

VNET_PROFILES: dict[str, dict[str, Any]] = {
    VNET_PROFILE_L2_ONLY: {
        "title": "L2 Only",
        "description": "Bridge domain + VLAN interface association. No router, IRB, or routed interfaces.",
        "template": "virtualnetwork/l2-only/v1",
        "sections": ["bridge_domain", "vlan"],
        "required_when_used": {
            "vlan": ["interface_selectors"],
        },
    },
    VNET_PROFILE_L2_IRB: {
        "title": "L2 + IRB",
        "description": "Bridge domain with integrated routing (IRB gateway) and VLAN association.",
        "template": "virtualnetwork/l2-irb/v1",
        "sections": ["bridge_domain", "router", "irb", "vlan"],
        "required_when_used": {
            "irb": ["ipv4_prefix_or_ipv6_prefix"],
            "vlan": ["interface_selectors"],
        },
    },
    VNET_PROFILE_L3_ROUTED_ONLY: {
        "title": "L3 Routed Only",
        "description": "Router with routed interface attachment. No bridge domain, IRB, or BD VLAN.",
        "template": "virtualnetwork/l3-routed-only/v1",
        "sections": ["router", "routed_interface"],
        "required_when_used": {
            "router": ["router_id"],
            "routed_interface": ["interface", "ipv4_prefix_or_ipv6_prefix"],
        },
    },
}


@dataclass
class VirtualNetworkTemplateInput:
    """Reduced input surface for building a VirtualNetwork CR."""

    name: str
    namespace: str
    profile: str | None = None

    # Bridge domain (optional section)
    bridge_domain_enabled: bool = False
    bd_name: str | None = None
    bd_type: str = "EVPNVXLAN"
    mac_limit: int | None = None

    # Router (optional section)
    router_enabled: bool = False
    router_name: str | None = None
    router_id: str | None = None
    router_type: str = "EVPNVXLAN"

    # IRB (optional; required for l2-irb profile)
    irb_enabled: bool = False
    irb_name: str | None = None
    ipv4_prefix: str | None = None
    ipv6_prefix: str | None = None
    ip_mtu: int = 1500

    # VLAN — associates interfaces to the bridge domain
    vlan_enabled: bool = False
    vlan_name: str | None = None
    vlan_id: str = "null"
    interface_selectors: list[str] = field(default_factory=list)

    # Routed interface — L3 routed-only attachment (no bridge domain)
    routed_enabled: bool = False
    routed_name: str | None = None
    interface: str | None = None
    routed_vlan_id: str = "pool"

    labels: dict[str, str] = field(default_factory=dict)


def _normalize_profile(raw: str | None) -> str | None:
    if not raw:
        return None
    key = re.sub(r"[^a-z0-9]+", "-", str(raw).strip().lower()).strip("-")
    aliases = {
        "l2": VNET_PROFILE_L2_ONLY,
        "l2only": VNET_PROFILE_L2_ONLY,
        "l2-only": VNET_PROFILE_L2_ONLY,
        "l2irb": VNET_PROFILE_L2_IRB,
        "l2-irb": VNET_PROFILE_L2_IRB,
        "irb": VNET_PROFILE_L2_IRB,
        "l3": VNET_PROFILE_L3_ROUTED_ONLY,
        "l3routed": VNET_PROFILE_L3_ROUTED_ONLY,
        "l3-routed": VNET_PROFILE_L3_ROUTED_ONLY,
        "l3-routed-only": VNET_PROFILE_L3_ROUTED_ONLY,
        "routed": VNET_PROFILE_L3_ROUTED_ONLY,
        "routed-only": VNET_PROFILE_L3_ROUTED_ONLY,
    }
    return aliases.get(key, key if key in VNET_PROFILES else None)


def list_vnet_profiles() -> list[dict[str, Any]]:
    return [
        {"id": pid, **meta}
        for pid, meta in VNET_PROFILES.items()
    ]


def apply_vnet_profile(inp: VirtualNetworkTemplateInput) -> VirtualNetworkTemplateInput:
    """Set section flags from profile id. Returns same dataclass instance."""
    profile = _normalize_profile(inp.profile)
    if not profile:
        return inp

    inp.profile = profile
    if profile == VNET_PROFILE_L2_ONLY:
        inp.bridge_domain_enabled = True
        inp.vlan_enabled = True
        inp.router_enabled = False
        inp.irb_enabled = False
        inp.routed_enabled = False
    elif profile == VNET_PROFILE_L2_IRB:
        inp.bridge_domain_enabled = True
        inp.router_enabled = True
        inp.irb_enabled = True
        inp.vlan_enabled = True
        inp.routed_enabled = False
    elif profile == VNET_PROFILE_L3_ROUTED_ONLY:
        inp.bridge_domain_enabled = False
        inp.irb_enabled = False
        inp.vlan_enabled = False
        inp.router_enabled = True
        inp.routed_enabled = True
    _ensure_default_pools()
    return inp


def _ensure_default_pools() -> dict[str, str]:
    """Return hardcoded pool names used for all VirtualNetwork CRs."""
    return {
        "eviPool": DEFAULT_EVI_POOL,
        "vniPool": DEFAULT_VNI_POOL,
        "tunnelIndexPool": DEFAULT_TUNNEL_INDEX_POOL,
    }


def _slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9-]+", "-", (s or "").strip()).strip("-") or "vnet"


def _bd_name(inp: VirtualNetworkTemplateInput) -> str:
    return (inp.bd_name or f"bd-{_slug(inp.name)}").strip()


def _router_name(inp: VirtualNetworkTemplateInput) -> str:
    return (inp.router_name or f"router-{_slug(inp.name)}").strip()


def _irb_name(inp: VirtualNetworkTemplateInput) -> str:
    return (inp.irb_name or f"irb-{_slug(inp.name)}").strip()


def _vlan_name(inp: VirtualNetworkTemplateInput) -> str:
    if inp.vlan_name:
        return inp.vlan_name.strip()
    vid = str(inp.vlan_id or "null").replace("/", "-")
    return f"vlan-{vid}-{_slug(inp.name)}"


def _routed_name(inp: VirtualNetworkTemplateInput) -> str:
    return (inp.routed_name or f"routed-{_slug(inp.name)}").strip()


def _template_annotation_value(inp: VirtualNetworkTemplateInput) -> str:
    profile = _normalize_profile(inp.profile)
    if profile and profile in VNET_PROFILES:
        return VNET_PROFILES[profile]["template"]
    return VNET_TEMPLATE_VERSION


def validate_vnet_template(inp: VirtualNetworkTemplateInput) -> list[str]:
    """Return validation errors (empty list means OK)."""
    inp = apply_vnet_profile(inp)
    errors: list[str] = []
    if not (inp.name or "").strip():
        errors.append("name is required")
    if not (inp.namespace or "").strip():
        errors.append("namespace is required")

    profile = _normalize_profile(inp.profile)

    if profile == VNET_PROFILE_L2_ONLY:
        if not inp.bridge_domain_enabled:
            errors.append("l2-only: bridge domain is required")
        if not inp.interface_selectors:
            errors.append("l2-only: interface_selectors is required for VLAN BD association")
        if inp.router_enabled or inp.irb_enabled or inp.routed_enabled:
            errors.append("l2-only: router, IRB, and routed interfaces must not be enabled")
        return errors

    if profile == VNET_PROFILE_L2_IRB:
        if not inp.bridge_domain_enabled:
            errors.append("l2-irb: bridge domain is required")
        if not inp.router_enabled:
            errors.append("l2-irb: router is required")
        if not inp.irb_enabled:
            errors.append("l2-irb: IRB is required")
        if not inp.ipv4_prefix and not inp.ipv6_prefix:
            errors.append("l2-irb: at least one of ipv4_prefix or ipv6_prefix is required for IRB")
        if not inp.interface_selectors:
            errors.append("l2-irb: interface_selectors is required for VLAN BD association")
        if inp.routed_enabled:
            errors.append("l2-irb: routed interfaces must not be enabled")
        return errors

    if profile == VNET_PROFILE_L3_ROUTED_ONLY:
        if not inp.router_enabled:
            errors.append("l3-routed-only: router is required")
        if not inp.router_id:
            errors.append("l3-routed-only: router_id is required")
        if not inp.routed_enabled:
            errors.append("l3-routed-only: routed interface is required")
        if not inp.interface:
            errors.append("l3-routed-only: interface is required (fabric interface reference)")
        if not inp.ipv4_prefix and not inp.ipv6_prefix:
            errors.append("l3-routed-only: at least one of ipv4_prefix or ipv6_prefix is required")
        if inp.bridge_domain_enabled or inp.irb_enabled or inp.interface_selectors:
            errors.append("l3-routed-only: bridge domain, IRB, and BD VLAN selectors must not be used")
        return errors

    # Legacy / free-form mode (no profile)
    if inp.router_enabled:
        if not inp.router_id:
            errors.append("router: router_id is required when router is enabled")
    if inp.bridge_domain_enabled and inp.router_enabled:
        if not inp.irb_enabled:
            errors.append(
                "irb: required when both bridge domain and router are enabled "
                "(set irb_enabled=true or include ipv4_prefix/ipv6_prefix)"
            )
        elif not inp.ipv4_prefix and not inp.ipv6_prefix:
            errors.append("irb: at least one of ipv4_prefix or ipv6_prefix is required for IRB")

    if inp.irb_enabled:
        if not inp.bridge_domain_enabled:
            errors.append("irb: bridge_domain_enabled must be true when IRB is enabled")
        if not inp.router_enabled:
            errors.append("irb: router_enabled must be true when IRB is enabled")
        if not inp.ipv4_prefix and not inp.ipv6_prefix:
            errors.append("irb: at least one of ipv4_prefix or ipv6_prefix is required")

    vlan_on = inp.vlan_enabled or inp.interface_selectors
    if vlan_on:
        if not inp.bridge_domain_enabled:
            errors.append("vlan: bridge_domain_enabled must be true when VLAN association is used")
        if not inp.interface_selectors:
            errors.append("vlan: interface_selectors is required for VLAN bridge-domain association")

    if inp.routed_enabled:
        if not inp.router_enabled:
            errors.append("routed: router_enabled must be true when routed interface is enabled")
        if not inp.interface:
            errors.append("routed: interface is required for routed interface attachment")
        if not inp.ipv4_prefix and not inp.ipv6_prefix:
            errors.append("routed: at least one of ipv4_prefix or ipv6_prefix is required")
        if inp.bridge_domain_enabled or inp.irb_enabled:
            errors.append("routed: cannot combine routed interface with bridge domain or IRB")

    return errors


def _vxlan_pools() -> dict[str, Any]:
    pools = _ensure_default_pools()
    return {
        "tunnelIndexPool": pools["tunnelIndexPool"],
        "vniPool": pools["vniPool"],
    }


def _routed_ip_addresses(inp: VirtualNetworkTemplateInput) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ipv4: list[dict[str, Any]] = []
    ipv6: list[dict[str, Any]] = []
    if inp.ipv4_prefix:
        ipv4.append({"ipPrefix": inp.ipv4_prefix, "primary": True})
    if inp.ipv6_prefix:
        ipv6.append({"ipPrefix": inp.ipv6_prefix, "primary": True})
    return ipv4, ipv6


def build_virtualnetwork_cr(inp: VirtualNetworkTemplateInput) -> dict[str, Any]:
    """Build a VirtualNetwork CR from template input. Raises ValueError on validation failure."""
    inp = apply_vnet_profile(inp)
    pools = _ensure_default_pools()
    errors = validate_vnet_template(inp)
    if errors:
        raise ValueError("; ".join(errors))

    metadata: dict[str, Any] = {
        "name": inp.name.strip(),
        "namespace": inp.namespace.strip(),
        "annotations": {
            VNET_TEMPLATE_ANNOTATION: VNET_TEMPLATE_ANNOTATION_VALUE,
            "eda.nokia.com/template": _template_annotation_value(inp),
        },
    }
    if inp.profile:
        metadata["annotations"]["eda.nokia.com/profile"] = inp.profile
    if inp.labels:
        metadata["labels"] = dict(inp.labels)

    spec: dict[str, Any] = {
        "bridgeDomains": [],
        "bridgeInterfaces": [],
        "irbInterfaces": [],
        "routedInterfaces": [],
        "routers": [],
        "vlans": [],
    }

    bd_nm = _bd_name(inp)
    rtr_nm = _router_name(inp)

    if inp.bridge_domain_enabled:
        bd_spec: dict[str, Any] = {
            "type": inp.bd_type,
            "eviPool": pools["eviPool"],
            "encapOptions": {"vxlan": _vxlan_pools()},
            "macLearning": {
                "enabled": DEFAULT_MAC_LEARNING_ENABLED,
                "agingTimeSeconds": 300,
            },
        }
        if inp.mac_limit is not None:
            bd_spec["macLimit"] = inp.mac_limit
        spec["bridgeDomains"].append({"name": bd_nm, "spec": bd_spec})

    if inp.router_enabled:
        router_spec: dict[str, Any] = {
            "type": inp.router_type,
            "eviPool": pools["eviPool"],
            "encapOptions": {"vxlan": _vxlan_pools()},
        }
        if inp.router_id:
            router_spec["routerID"] = inp.router_id
        spec["routers"].append({"name": rtr_nm, "spec": router_spec})

    if inp.irb_enabled:
        ip_addresses: list[dict[str, Any]] = []
        if inp.ipv4_prefix:
            ip_addresses.append({
                "ipv4Address": {"ipPrefix": inp.ipv4_prefix, "primary": True},
            })
        if inp.ipv6_prefix:
            entry: dict[str, Any] = {}
            if ip_addresses:
                entry = dict(ip_addresses[-1])
            entry["ipv6Address"] = {"ipPrefix": inp.ipv6_prefix, "primary": True}
            if ip_addresses and inp.ipv4_prefix and inp.ipv6_prefix:
                ip_addresses[0] = entry
            else:
                ip_addresses.append(entry)

        spec["irbInterfaces"].append({
            "name": _irb_name(inp),
            "spec": {
                "bridgeDomain": bd_nm,
                "router": rtr_nm,
                "ipAddresses": ip_addresses,
                "ipMTU": inp.ip_mtu,
                "ipv4": {
                    "arpTimeoutSeconds": 14400,
                    "learnUnsolicitedARP": "Disabled",
                },
                "ipv6": {"learnUnsolicitedNA": "Disabled"},
                "virtualIPDiscovery": [],
            },
        })

    if inp.routed_enabled:
        ipv4_addrs, ipv6_addrs = _routed_ip_addresses(inp)
        routed_spec: dict[str, Any] = {
            "router": rtr_nm,
            "interface": inp.interface,
            "vlanID": str(inp.routed_vlan_id),
            "ipMTU": inp.ip_mtu,
        }
        if ipv4_addrs:
            routed_spec["ipv4Addresses"] = ipv4_addrs
        if ipv6_addrs:
            routed_spec["ipv6Addresses"] = ipv6_addrs
        spec["routedInterfaces"].append({"name": _routed_name(inp), "spec": routed_spec})

    if inp.vlan_enabled or inp.interface_selectors:
        spec["vlans"].append({
            "name": _vlan_name(inp),
            "spec": {
                "bridgeDomain": bd_nm,
                "vlanID": str(inp.vlan_id),
                "interfaceSelectors": list(inp.interface_selectors),
            },
        })

    return {
        "apiVersion": VNET_API_VERSION,
        "kind": VNET_KIND,
        "metadata": metadata,
        "spec": spec,
    }


_BOOL_TRUE = frozenset({"1", "true", "yes", "on"})


def _as_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in _BOOL_TRUE


def parse_vnet_template_args(query: str) -> dict[str, str]:
    """Parse key=value pairs from a chat command."""
    args: dict[str, str] = {}
    for m in re.finditer(
        r"\b([a-zA-Z][a-zA-Z0-9_-]*)\s*[=:]\s*"
        r"[\"\']?([^\"\'\s,]+)[\"\']?",
        query or "",
    ):
        key = m.group(1).lower().replace("-", "_")
        if key in ("create", "vnet", "template", "service", "the", "a", "an"):
            continue
        args[key] = m.group(2)
    # comma-separated interface selectors: interface_selectors=sel1,sel2
    m_sel = re.search(r"interface_selectors\s*[=:]\s*([^\n]+)", query or "", re.I)
    if m_sel:
        args["interface_selectors"] = m_sel.group(1).strip()
    # profile from bare tokens: "create vnet l2-only ..."
    ql = (query or "").lower()
    for token in re.findall(r"\b(l2-only|l2-irb|l3-routed-only|l2\s*\+\s*irb)\b", ql):
        args.setdefault("profile", token.replace(" ", ""))
    return args


def _split_selectors(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [s.strip() for s in re.split(r"[,;]", raw) if s.strip()]


def template_input_from_args(args: dict[str, Any]) -> VirtualNetworkTemplateInput:
    """Map parsed args dict to VirtualNetworkTemplateInput."""
    name = str(args.get("name") or args.get("vnet_name") or "").strip()
    namespace = str(args.get("namespace") or args.get("ns") or "").strip()
    profile = _normalize_profile(args.get("profile") or args.get("template_profile") or args.get("type"))

    bd_on = _as_bool(args.get("bridge_domain_enabled") or args.get("bridge_domain") or args.get("bd"))
    rtr_on = _as_bool(args.get("router_enabled") or args.get("router"))
    irb_on = _as_bool(args.get("irb_enabled") or args.get("irb"))
    vlan_on = _as_bool(args.get("vlan_enabled") or args.get("vlan"))
    routed_on = _as_bool(args.get("routed_enabled") or args.get("routed"))

    if args.get("router_id"):
        rtr_on = True
    if args.get("ipv4_prefix") or args.get("ipv6_prefix"):
        if profile == VNET_PROFILE_L3_ROUTED_ONLY:
            routed_on = True
        else:
            irb_on = True
    selectors = _split_selectors(args.get("interface_selectors"))
    if selectors:
        vlan_on = True
        bd_on = True
    if args.get("interface") or args.get("interface_ref"):
        routed_on = True
        rtr_on = True

    if bd_on and rtr_on and profile != VNET_PROFILE_L3_ROUTED_ONLY:
        irb_on = True

    inp = VirtualNetworkTemplateInput(
        name=name,
        namespace=namespace,
        profile=profile,
        bridge_domain_enabled=bd_on,
        bd_name=args.get("bd_name") or args.get("bridge_domain_name"),
        bd_type=str(args.get("bd_type") or "EVPNVXLAN"),
        mac_limit=int(args["mac_limit"]) if str(args.get("mac_limit") or "").isdigit() else None,
        router_enabled=rtr_on,
        router_name=args.get("router_name"),
        router_id=args.get("router_id"),
        router_type=str(args.get("router_type") or "EVPNVXLAN"),
        irb_enabled=irb_on,
        irb_name=args.get("irb_name"),
        ipv4_prefix=args.get("ipv4_prefix"),
        ipv6_prefix=args.get("ipv6_prefix"),
        ip_mtu=int(args.get("ip_mtu") or 1500),
        vlan_enabled=vlan_on,
        vlan_name=args.get("vlan_name"),
        vlan_id=str(args.get("vlan_id") or "null"),
        interface_selectors=selectors,
        routed_enabled=routed_on,
        routed_name=args.get("routed_name"),
        interface=args.get("interface") or args.get("interface_ref"),
        routed_vlan_id=str(args.get("routed_vlan_id") or args.get("vlan_id") or "pool"),
    )
    return apply_vnet_profile(inp)


def template_schema() -> dict[str, Any]:
    """JSON-schema-like description of exposed template fields for UI/docs."""
    return {
        "template": VNET_TEMPLATE_VERSION,
        "kind": VNET_KIND,
        "apiVersion": VNET_API_VERSION,
        "required": ["name", "namespace"],
        "profiles": list_vnet_profiles(),
        "sections": {
            "metadata": {
                "required": [
                    {"name": "name", "type": "string", "description": "VirtualNetwork metadata.name"},
                    {"name": "namespace", "type": "string", "description": "Target EDA namespace"},
                    {
                        "name": "profile",
                        "type": "string",
                        "enum": list(VNET_PROFILES.keys()),
                        "description": "Template profile (recommended)",
                    },
                ],
                "annotations": {
                    VNET_TEMPLATE_ANNOTATION: VNET_TEMPLATE_ANNOTATION_VALUE,
                    "eda.nokia.com/template": "<profile-specific, e.g. virtualnetwork/l2-only/v1>",
                    "eda.nokia.com/profile": "<profile id when set>",
                },
            },
            "bridge_domain": {
                "optional": True,
                "profiles": [VNET_PROFILE_L2_ONLY, VNET_PROFILE_L2_IRB],
                "enabled_by": "bridge_domain_enabled",
                "fields": [
                    {"name": "bd_name", "type": "string", "default": "bd-<vnet-name>"},
                    {"name": "bd_type", "type": "string", "default": "EVPNVXLAN"},
                    {"name": "mac_limit", "type": "integer", "optional": True},
                ],
            },
            "router": {
                "optional": True,
                "profiles": [VNET_PROFILE_L2_IRB, VNET_PROFILE_L3_ROUTED_ONLY],
                "enabled_by": "router_enabled",
                "fields": [
                    {"name": "router_name", "type": "string", "default": "router-<vnet-name>"},
                    {"name": "router_id", "type": "string", "required_for": [VNET_PROFILE_L3_ROUTED_ONLY]},
                    {"name": "router_type", "type": "string", "default": "EVPNVXLAN"},
                ],
            },
            "irb": {
                "optional": True,
                "profiles": [VNET_PROFILE_L2_IRB],
                "required_when": "l2-irb profile",
                "fields": [
                    {"name": "irb_name", "type": "string", "default": "irb-<vnet-name>"},
                    {"name": "ipv4_prefix", "type": "string", "example": "172.16.101.254/24"},
                    {"name": "ipv6_prefix", "type": "string", "optional": True},
                    {"name": "ip_mtu", "type": "integer", "default": 1500},
                ],
            },
            "vlan": {
                "optional": True,
                "profiles": [VNET_PROFILE_L2_ONLY, VNET_PROFILE_L2_IRB],
                "description": "Associates fabric interfaces to the bridge domain via VLAN",
                "fields": [
                    {"name": "vlan_name", "type": "string", "default": "vlan-<vlan_id>-<vnet-name>"},
                    {"name": "vlan_id", "type": "string", "default": "null"},
                    {
                        "name": "interface_selectors",
                        "type": "string[]",
                        "required_when_enabled": True,
                        "example": "eda.nokia.com/my-vnet=vlan-bd-1",
                    },
                ],
            },
            "routed_interface": {
                "optional": True,
                "profiles": [VNET_PROFILE_L3_ROUTED_ONLY],
                "description": "L3 routed interface attachment to fabric interface (no bridge domain)",
                "fields": [
                    {"name": "routed_name", "type": "string", "default": "routed-<vnet-name>"},
                    {"name": "interface", "type": "string", "required_when_enabled": True, "description": "Fabric interface reference"},
                    {"name": "ipv4_prefix", "type": "string", "required_when_enabled": True},
                    {"name": "ipv6_prefix", "type": "string", "optional": True},
                    {"name": "routed_vlan_id", "type": "string", "default": "pool"},
                    {"name": "ip_mtu", "type": "integer", "default": 1500},
                ],
            },
        },
        "rules": [
            "name and namespace are mandatory",
            f"annotations.{VNET_TEMPLATE_ANNOTATION}={VNET_TEMPLATE_ANNOTATION_VALUE!r} is always set",
            "Use profile=l2-only | l2-irb | l3-routed-only to select a template",
            "l2-only: bridge domain + VLAN selectors only",
            "l2-irb: bridge domain + router + IRB + VLAN selectors",
            "l3-routed-only: router + routed interface (interface ref); no BD/IRB/VLAN",
            f"Pool names are fixed: eviPool={DEFAULT_EVI_POOL!r}, vniPool={DEFAULT_VNI_POOL!r}, tunnelIndexPool={DEFAULT_TUNNEL_INDEX_POOL!r}",
            f"macLearning.enabled is fixed: {DEFAULT_MAC_LEARNING_ENABLED!r}",
        ],
    }
