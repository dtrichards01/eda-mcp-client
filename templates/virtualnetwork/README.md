# VirtualNetwork service templates

Three opinionated profiles for creating EDA `VirtualNetwork` services with only a subset of spec exposed.

## Profiles

| Profile | ID | Spec emitted |
|---------|-----|--------------|
| **L2 Only** | `l2-only` | Bridge domain + VLAN (`interface_selectors`) |
| **L2 + IRB** | `l2-irb` | Bridge domain + router + IRB + VLAN |
| **L3 Routed Only** | `l3-routed-only` | Router + routed interface (no BD/IRB/VLAN) |

## Mandatory (all profiles)

- `name` — VirtualNetwork name
- `namespace` — target namespace
- `profile` — `l2-only`, `l2-irb`, or `l3-routed-only` (recommended)

## Annotations (always applied)

- `eda.nokia.com/created-by: eda-mcp-client-vnet-template`
- `eda.nokia.com/template: virtualnetwork/<profile>/v1`
- `eda.nokia.com/profile: <profile id>`

## Chat examples

List profiles / schema:

```
vnet template
```

**L2 Only:**

```
create vnet profile=l2-only name=my-l2 namespace=eda interface_selectors=eda.nokia.com/my-l2=vlan-bd
```

**L2 + IRB:**

```
create vnet profile=l2-irb name=my-irb namespace=eda ipv4_prefix=172.16.1.254/24 interface_selectors=eda.nokia.com/my-irb=vlan-bd
```

**L3 Routed Only:**

```
create vnet profile=l3-routed-only name=my-l3 namespace=eda router_id=1.2.3.4 interface=leaf-1-ethernet-1 ipv4_prefix=10.1.1.1/24
```

Reply `confirm` after dry-run to apply.
