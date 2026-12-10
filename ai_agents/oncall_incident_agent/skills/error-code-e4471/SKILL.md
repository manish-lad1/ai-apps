---
name: error-code-e4471
description: Runbook for payments error code E4471 (payment gateway rejected the request). Use when logs or tickets mention E4471.
---
# E4471: payment gateway auth token expired

`E4471 gateway rejected request` means the payment gateway's **auth token has expired**. The token is rotated by the payments on-call team; it cannot be fixed from inside the service.

1. `search_logs(payments, "E4471")`: confirm, and note the first occurrence.
2. Root cause to report: **expired payment gateway token**.
3. Do **not** restart payments and do **not** roll back: neither renews the token, and a restart drops in-flight payments.
4. Escalate with `post_update` to `#payments-oncall`: "E4471 since <time>: gateway token expired, please rotate."
