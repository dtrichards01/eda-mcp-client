# EDA MCPPromptTemplate ??? diagnostic workflows

These CRs register **real MCP prompts** on the EDA MCP server (`prompts/list`, `prompts/get`).
The eda-mcp-client Prompts tab lists them from the cluster ??? not from a local Python catalog.

| File | Workflow kind | MCP prompt name |
|------|---------------|-----------------|
| `attachmentlookup.yaml` | `Attachment Lookup` | `attachmentlookup` |
| `checkdefaultbgppeers.yaml` | `Check Default BGP Peers` | `checkdefaultbgppeers` |
| `checkinterfaces.yaml` | `Check Interfaces` | `checkinterfaces` |
| `edgeping.yaml` | `Edge Ping` | `edgeping` |
| `islping.yaml` | `ISL Ping` | `islping` |
| `ping.yaml` | `OAM Ping` | `ping` |
| `routelookup.yaml` | `Route Lookup` | `routelookup` |
| `systemping.yaml` | `System Ping` | `systemping` |

## Apply on cluster

### Option A ??? EDA transaction (recommended)

```bash
cd ~/Projects/eda-mcp-client
for f in artifacts/mcp-prompts/*.yaml; do
  [[ "$f" == *kustomization* ]] && continue
  echo "Apply $f via trans-post-transaction dry-run first"
done
```

Use the Transactions tab or MCP `trans-post-transaction` with `dryRun: true`, then apply.

Each CR body is a single `MCPPromptTemplate` in namespace `eda-system`.

### Option B ??? kubectl (if CRD installed)

```bash
kubectl apply -k artifacts/mcp-prompts/
```

### Verify

```bash
uv run eda-mcp call-tool list_eda_prompts   # or curl MCP prompts/list
```

Refresh the Prompts tab ??? diagnostic prompts appear alongside create-fabric, deploy-fabric, etc.

## Client behaviour

- **Diagnostic prompts** (`islping`, `edgeping`, `ping`, ???): form built from workflow input CR schema; **Run prompt** calls `start_workflow` with full metadata+spec fields.
- **Other MCP prompts** (deploy-fabric, ???): **Run prompt** calls `run_eda_prompt` ??? agent renders template.

See `eda_mcp_client/web/workflow_form_builder.py` for field definitions (islPing addressFamily, ISL dropdown, etc.).
