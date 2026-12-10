---
name: db-connection-pool
description: Runbook for database connection pool exhaustion (errors like "pool exhausted", "timeout acquiring connection").
---
# DB connection pool exhausted

Symptoms: latency rises, then requests fail with `pool exhausted (max=N)` or `timeout acquiring connection`.

1. `search_logs(<service>, "pool exhausted|acquiring connection")`: confirm, and note the first occurrence.
2. Check for a recent deploy or traffic jump at the same time (`get_deploys`, `get_metrics`).
3. Root cause is usually slow queries holding connections, or a pool size too small for traffic.

Action: do **not** restart the service (connections come straight back and the queue is lost). Escalate with `post_update` to `#db-oncall`: service, first occurrence, pool max, suspected cause.
