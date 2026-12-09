---
name: error-code-e4471
description: Runbook for payment error code E4471 (gateway token expired). Use when logs or tickets mention E4471.
---
# E4471 — gateway token expired
1. Check `payments` logs for `E4471`.
2. Root cause is an expired gateway token; do NOT restart payments.
3. Escalate via post_update to #payments-oncall to rotate the token.
