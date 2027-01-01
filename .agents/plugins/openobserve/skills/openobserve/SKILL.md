---
name: openobserve
description: OpenObserve integration guide covering native openobserve-mcp tools and direct REST API queries via SOPS-encrypted credentials. Use when searching logs, inspecting streams/schemas, querying metrics or traces, or checking router/network syslog from syslog-collector.
---

# OpenObserve Integration

This skill equips the agent to query OpenObserve via two complementary interfaces:
1. **`openobserve-mcp` Tools**: Native OpenObserve MCP server tools connected through the SOPS-authenticated stdio bridge (`oo-mcp-server.sh`).
2. **REST API Helper (`oo-api.sh`)**: Direct HTTP interaction with OpenObserve REST endpoints, secured with SOPS.

---

## 1. Choosing the Right Tool

| Task | Preferred Approach | Why |
| :--- | :--- | :--- |
| Search logs with SQL | `openobserve-mcp` (`SearchSQL`) or `oo-api.sh` | Fast structured filtering |
| List available streams | `openobserve-mcp` (`StreamList`) or `oo-api.sh /api/default/streams` | Discovers log/metric/trace streams |
| Inspect stream schema / fields | `openobserve-mcp` (`StreamSchema`) or `oo-api.sh /api/default/<stream>/schema` | Verifies exact column names before querying |
| Query metrics over time | `openobserve-mcp` (`PrometheusRangeQuery`) | Native PromQL range queries |
| Fallback if MCP is disconnected | `oo-api.sh` | Directly queries OpenObserve REST API via `curl` |

---

## 2. Using the REST API Helper (`oo-api.sh`)

The helper script is located at:
[scripts/oo-api.sh](./scripts/oo-api.sh)

It automatically loads credentials from `secrets/openobserve-mcp.enc.env` (or `~/.gemini/config/openobserve-mcp.enc.env`) using `sops exec-env` without exposing keys.

### Common Invocations

1. **List Streams**:
   ```bash
   .agents/plugins/openobserve/skills/openobserve/scripts/oo-api.sh /api/default/streams
   ```

2. **Inspect the `k8s` Stream Schema**:
   ```bash
   .agents/plugins/openobserve/skills/openobserve/scripts/oo-api.sh /api/default/k8s/schema
   ```

3. **Run a Bounded SQL Log Search** (timestamps in microseconds since epoch):
   ```bash
   .agents/plugins/openobserve/skills/openobserve/scripts/oo-api.sh /api/{org}/_search -d '{
     "query": {
       "sql": "SELECT _timestamp, service_name, hostname, appname, body FROM k8s WHERE service_name = '\''syslog'\'' ORDER BY _timestamp DESC",
       "start_time": 1798826400000000,
       "end_time": 1798830000000000,
       "from": 0,
       "size": 50
     }
   }'
   ```

---

## 3. Homelab Observability Notes

* **Organization**: `default`
* **Primary Log Stream**: `k8s` (retention: **3 days**)
* **Router / Network Syslog**: Forwarded from `syslog-collector` (`192.168.1.210:514/UDP`) into the `k8s` stream with `service_name = 'syslog'`. Filter by `service_name = 'syslog'` (and inspect `hostname`, `appname`, or `net_peer_ip` / `network_peer_address`).
* **Native MCP Endpoint**: `https://oo.local.naguiar.dev/api/default/mcp`

---

## 4. Operational Guidelines

* **Bound Every Query**: Always specify tight `start_time`/`end_time` windows (microseconds) and small `size` limits (e.g., `50`–`200`) to avoid large responses or timeouts.
* **Check Schema First**: If unsure of attribute names (e.g., flattened dotted keys become underscores in OpenObserve), inspect the stream schema first.
* **Secret Integrity**: Never read or expose plaintext credentials. Copy `secrets/openobserve-mcp.env.example` to `secrets/openobserve-mcp.enc.env` and always encrypt with `sops -e -i` before committing.
