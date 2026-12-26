# ADR 0001 — Prod mirrored on two on-demand nodes, everything else on one spot node

Date: 2026-12-26
Status: Accepted, not yet built

## Context

Production, preview, monitoring and Argo CD share one node.

- A GKE node upgrade takes production down for about 5 minutes. In the last one, the
  backend was out for about 1 minute and the database for 3½.
- If the node dies, everything is down until GKE replaces it.
- The production database reserves no memory, so it is among the first pods killed
  when another environment fills the node.

The target is 99.9% a month (43 minutes of downtime) for production only, GKE
maintenance included. Preview, stage and monitoring may go down.

## Decision

| Pool | Nodes | Zones | Runs |
|---|---|---|---|
| `prod` | 2 × `n4a-standard-2`, on-demand | `us-central1-b` and `-f` | production, Traefik, the CNPG operator, GKE system pods |
| `nonprod` | 1 × `n4a-standard-4`, spot, tainted | `us-central1-b` | preview, stage, monitoring, Argo CD |

- **No production pod runs on spot.** Google can reclaim a spot node at any time and
  may have no capacity to replace it. The pool's taint keeps other pods off it. CI checks
  the taint, that no untainted pool is spot, and that production's app, database and
  broker do not tolerate the taint
  (`scripts/test-node-placement.sh`).
- **The production database is mirrored:** a primary and a synchronous standby, one on
  each node. Writes continue if the standby is down.
- **Production stays out of zone `a`,** where the control plane is, so one zone failure
  cannot take the control plane and a production node together.
- **One backend pod.** It subscribes to MQTT and keeps each organization's alarm,
  crossing and arbitration state in memory. A second subscriber could store scans twice
  and fire alarms twice. MQTT shared subscriptions (`$share`) do not fix that: they
  would split one organization's messages between processes that cannot see each
  other's state.
- **Failover is rehearsed on stage before production moves,** in production's exact
  shape.

## Consequences

- When the backend or broker pod moves, web and scans stop for about 1 minute, and
  reads in that gap are lost. A node upgrade can cause two such gaps, mostly inside the
  overnight maintenance window. Losing a node or a zone should cost 2–3 minutes. These
  are estimates until the rehearsal.
- Monitoring can be down while production is in trouble. An uptime check outside the
  cluster still covers production.
- N4A nodes attach only Hyperdisk and the current T2A node only Persistent Disk, so a
  database moves by adding an instance and switching over, never by moving its volume.
- A regional outage takes production down, and the database backups with it.
- Cost is about $170 a month against about $121 today, or about $132 with a one-year
  commitment. The VM prices are third-party listings; check them before committing.

## Alternatives considered

- **Three equal nodes** (about $196 a month). Survives losing a node, but preview and
  stage would still share nodes with production.
- **A regional control plane** (about $73 a month more). Failover would also work while
  the control plane's zone is down, but it needs a new cluster.
- **Multi-region.** Deferred until revenue covers the cost and upkeep.
- **Separate web and ingest deployments.** Rejected for active/passive: two backend pods,
  with only the holder of a lock subscribed to MQTT and serving. Deferred; it is the next
  step if the measured gaps call for it.
