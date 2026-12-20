# Order agent with kill switch: design

Date: 2026-12-19
Status: Draft for review

## Purpose

A small demo agent that helps the sales team look up customer and account information. It shows two protections working together:

1. **Access control:** only the sales team can get customer and account data. Support and other teams cannot.
2. **Kill switches:** two independent controls reject requests before they reach the LLM. This caps token cost and stops bot abuse at the same time.
   - **Request-rate kill switch:** after 5 requests in an hour from one key, further requests are rejected.
   - **Token-budget kill switch:** a per-request token ceiling, a per-key hourly token budget and a global daily token budget. Requests that would exceed a budget are rejected, and a request that exceeds the ceiling mid-run is aborted.

## Constraints and decisions

- LLM: self-hosted Llama, served through an OpenAI-compatible endpoint (Ollama or vLLM).
- Framework: LangChain for the agent.
- Language and API: Python, FastAPI.
- Data: mock customers and accounts in SQLite (demo only, no real CRM).
- Identity: static table mapping API key to user and role (`sales`, `support`).
- Rate limit key: per user or API key. Limit is 5 requests per rolling 60 minutes; the 6th is blocked.
- Token budget defaults (all configurable): per-request ceiling 1500 tokens and at most 4 agent steps; per-key budget 6000 tokens per rolling 60 minutes; global budget 50000 tokens per rolling 24 hours. Each budget sits behind a `TokenStore` interface (in-memory for the demo).
- Alerts: console and log file only. An `Alerter` interface allows other channels later.
- Out of scope: real authentication (OAuth/SSO), real CRM integration, Redis, per-IP limits, a UI.

## Request flow

```
POST /ask  (header: X-API-Key)
   |
   +- 1. Authenticate: key maps to a user and role, else 401
   +- 2. Authorize: role must be "sales", else 403 (+ alert)
   +- 3. Validate input (non-empty, max 500 characters), else 400
   +- 4. Request-rate kill switch: more than 5 requests in last 60 min for this key? -> 429 + Retry-After (+ alert)
   +- 5. Token-budget kill switch: reserve worst-case tokens against the per-key and global budgets; no room? -> 429 + Retry-After (+ alert)
   +- 6. LangChain agent (Llama, max_tokens set, max 4 steps, per-request ceiling) -> read-only tools -> mock DB -> answer
   +- 7. Reconcile: record actual tokens used and release the unused reservation
```

A rejected request never reaches step 6, so it costs zero tokens. The earlier plan listed the rate check before validation; validation now runs first because a 400 costs nothing and must not count.

Token reservation: before the agent runs, reserve `estimated input tokens + per-request ceiling` against both the per-key and the global budget, atomically (both succeed or neither is reserved). After the run, replace the reservation with the actual tokens used. If the agent is aborted or fails, the actual tokens used so far are recorded.

Counting rules:
- 403 rejections do not count toward the limit (they cost no tokens) but do alert.
- Every request that passes step 2 and the kill switch check counts, whether or not the LLM call later succeeds. This stops a bot from bypassing the limit by triggering errors (for example a 502).
- The check and the record happen in one atomic operation (`check_and_record`), so concurrent requests cannot slip past the limit.

## Components

| Unit | Purpose | Depends on |
|------|---------|-----------|
| `auth.py` | Maps API key to user and role from a static table | none |
| `kill_switch.py` | Sliding-window counter per key behind a `RateStore` interface; `check_and_record(key)` returns allowed or blocked plus retry time. In-memory store for the demo; clock is injectable for tests | none |
| `token_budget.py` | Token-budget kill switch behind a `TokenStore` interface: `reserve(key, tokens)` checks the per-key and global budgets atomically, and `settle(reservation, actual_tokens)` records actual use. Clock injectable | none |
| `alerts.py` | `Alerter` interface with a console and log-file implementation; throttling logic | none |
| `agent.py` | LangChain agent on the Llama endpoint with two read-only tools: `get_customer`, `get_account`. Limits the loop to 4 steps and aborts with `TokenCeilingExceeded` once cumulative tokens pass the per-request ceiling | `data.py` |
| `data.py` | Mock SQLite store with sample customers and accounts | none |
| `api.py` | FastAPI app wiring the steps above in order; `/ask` and `/stats` | all above |

`RateStore` is the seam for swapping in Redis later without changing the guard.

## Alerts

Three alert types, each with: event type, user, role, reason, timestamp.

- **Kill switch tripped (429):** includes request count and retry time.
- **Token budget tripped (429):** says whether the per-key or the global budget was hit, and includes the retry time. The global alert is not tied to one user and is throttled once per window.
- **Role denied (403):** a security signal, for example a support user requesting customer data.

Throttling: the kill-switch alert fires once when a key first trips the limit, then at most once per window while that key stays blocked. Every rejection is still logged and counted. Alert delivery never blocks the request path; if the alerter fails, the request is still rejected and the failure is logged.

## Token and budget accounting

- Tokens used per allowed request come from LangChain usage metadata, with a fallback estimate if the Llama server does not report them.
- `/stats` (any authenticated sales user) reports: requests allowed, requests blocked, tokens spent, estimated tokens saved. Estimated tokens saved = blocked count x average tokens per allowed request, and is labelled an estimate.
- `max_tokens` bounds one LLM call only, and an agent makes several calls per request, so it is not a spend bound on its own. Spend is bounded by the three token controls: the per-request ceiling (with the 4-step limit), the per-key hourly budget (6000) and the global daily budget (50000). The global budget is the hard ceiling, and it also stops bots that rotate keys.
- `/stats` also reports remaining per-key and global token budget.

## Error handling

| Status | Cause | Notes |
|--------|-------|-------|
| 400 | Empty or too-long input | No LLM call, does not count |
| 401 | Missing or unknown key | Nothing else runs |
| 403 | Role is not sales | Alerts; generic message, reveals nothing about customer data |
| 429 | Request-rate or token-budget kill switch tripped | Alerts (throttled); `Retry-After` header; body says `rate_limit` or `token_budget` |
| 422 | Request aborted for exceeding the per-request token ceiling | Actual tokens used are still recorded and counted |
| 502 | Llama server unreachable | Still counts toward the limit |

Tools are read-only. A lookup that finds nothing returns "not found" rather than letting the model guess.

## Testing

Unit and API tests use a fake LLM, so no real tokens are spent:

- A support key gets 403 and the fake LLM is never called.
- A sales key gets 5 successes then a 429 on the 6th; the fake LLM call count stays at 5.
- A 429 triggers one alert; repeated blocked requests do not flood alerts.
- The window frees up as time passes (injected clock).
- Each key has an independent limit.
- A failed LLM call (502) still counts toward the limit.
- Concurrent requests cannot exceed the limit.
- Token budget: a request is rejected (429, `token_budget`, fake agent not called) when the per-key budget has no room, and separately when the global budget has no room, even if the key itself has room.
- A reservation is settled to actual tokens (a cheap answer frees the unused reservation), and a failed or aborted run still records tokens used.
- Reserving against the per-key and global budgets is atomic: if the global budget rejects, the per-key budget is left unchanged.
- An agent that passes the per-request ceiling is aborted with 422 and its tokens are recorded.
- Budgets free up as the window slides (injected clock).

## Demo script

`demo.py` runs four scenes against the real Llama endpoint:

1. A sales user asks a normal question and gets an answer.
2. A support user asks the same question and is denied, with an alert.
3. A simulated bot sends 20 rapid requests: 5 succeed, 15 are blocked, one alert fires, and the summary shows tokens spent and estimated tokens saved.
4. A bot rotating across several sales keys exhausts the global token budget (set low for the demo): the request-rate limit alone would let it through, but the global token budget blocks it and sends one global alert.

## Project layout

```
src/order_agent/  auth.py  kill_switch.py  token_budget.py  alerts.py  agent.py  data.py  api.py
tests/
demo.py
```
