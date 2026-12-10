---
name: checkout-latency
description: Runbook for checkout latency or error-rate spikes. Use when checkout p95 latency or errors rise.
---
# Checkout latency spike

1. `get_metrics(checkout, latency_p95_ms)` and `error_rate`: note the change-point time.
2. `get_deploys(checkout)`: does a deploy line up with the change point (within ~5 minutes)?
3. `get_logs(checkout)`: read the top error signatures.
4. Checkout calls inventory and payments. If checkout errors are timeouts to another service, check that service's metrics too: the root cause may be upstream.
5. Pin the change-point time, the suspect deploy and the error signature with `pin_fact`.
6. If a checkout deploy lines up with the change point, follow the `bad-deploy-rollback` runbook.

Do **not** restart checkout: a restart does not fix a bad build and drops in-flight carts.
