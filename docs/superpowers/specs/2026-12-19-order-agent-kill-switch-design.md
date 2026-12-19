# Order agent with kill switch: design

Date: 2026-12-19
Status: Draft for review

## Purpose

A small demo agent that helps the sales team look up customer and account information. It shows two protections working together:

1. **Access control:** only the sales team can get customer and account data. Support and other teams cannot.
2. **Kill switch:** after more than 5 requests in an hour from one caller, requests are rejected before they reach the LLM. This caps token cost and stops bot abuse at the same time.

## Constraints and decisions

- LLM: self-hosted Llama, served through an OpenAI-compatible endpoint (Ollama or vLLM).
- Framework: LangChain for the agent.
- Language and API: Python, FastAPI.
- Data: mock customers and accounts in SQLite (demo only, no real CRM).
- Identity: static table mapping API key to user and role (`sales`, `support`).
- Rate limit key: per user or API key. Limit is 5 requests per rolling 60 minutes; the 6th is blocked.
- Alerts: console and log file only. An `Alerter` interface allows other channels later.
- Out of scope: real authentication (OAuth/SSO), real CRM integration, Redis, per-IP limits, a UI.

## Request flow

```
POST /ask  (header: X-API-Key)
   |
   +- 1. Authenticate: key maps to a user and role, else 401
   +- 2. Authorize: role must be "sales", else 403 (+ alert)
   +- 3. Kill switch: more than 5 requests in last 60 min for this key? -> 429 + Retry-After (+ alert)
   +- 4. Validate input (non-empty, max 500 characters), else 400
   +- 5. LangChain agent (Llama, max_tokens set) -> read-only tools -> mock DB -> answer
```

A rejected request never reaches step 5, so it costs zero tokens.

Counting rules:
- 403 rejections do not count toward the limit (they cost no tokens) but do alert.
- Every request that passes step 2 and the kill switch check counts, whether or not the LLM call later succeeds. This stops a bot from bypassing the limit by triggering errors (for example a 502).
- The check and the record happen in one atomic operation (`check_and_record`), so concurrent requests cannot slip past the limit.

## Components

| Unit | Purpose | Depends on |
|------|---------|-----------|
| `auth.py` | Maps API key to user and role from a static table | none |
| `kill_switch.py` | Sliding-window counter per key behind a `RateStore` interface; `check_and_record(key)` returns allowed or blocked plus retry time. In-memory store for the demo; clock is injectable for tests | none |
| `alerts.py` | `Alerter` interface with a console and log-file implementation; throttling logic | none |
| `agent.py` | LangChain agent on the Llama endpoint with two read-only tools: `get_customer`, `get_account` | `data.py` |
| `data.py` | Mock SQLite store with sample customers and accounts | none |
| `api.py` | FastAPI app wiring the steps above in order; `/ask` and `/stats` | all above |

`RateStore` is the seam for swapping in Redis later without changing the guard.

## Alerts

Two alert types, each with: event type, user, role, reason, timestamp.

- **Kill switch tripped (429):** includes request count and retry time.
- **Role denied (403):** a security signal, for example a support user requesting customer data.

Throttling: the kill-switch alert fires once when a key first trips the limit, then at most once per window while that key stays blocked. Every rejection is still logged and counted. Alert delivery never blocks the request path; if the alerter fails, the request is still rejected and the failure is logged.

## Token and budget accounting

- Tokens used per allowed request come from LangChain usage metadata, with a fallback estimate if the Llama server does not report them.
- `/stats` (any authenticated sales user) reports: requests allowed, requests blocked, tokens spent, estimated tokens saved. Estimated tokens saved = blocked count x average tokens per allowed request, and is labelled an estimate.
- Worst-case spend per key is bounded by the rate limit, the `max_tokens` setting on the LLM call, and the 500-character input cap.

## Error handling

| Status | Cause | Notes |
|--------|-------|-------|
| 400 | Empty or too-long input | No LLM call, does not count |
| 401 | Missing or unknown key | Nothing else runs |
| 403 | Role is not sales | Alerts; generic message, reveals nothing about customer data |
| 429 | Kill switch tripped | Alerts (throttled); `Retry-After` header |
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

## Demo script

`demo.py` runs three scenes against the real Llama endpoint:

1. A sales user asks a normal question and gets an answer.
2. A support user asks the same question and is denied, with an alert.
3. A simulated bot sends 20 rapid requests: 5 succeed, 15 are blocked, one alert fires, and the summary shows tokens spent and estimated tokens saved.

## Project layout

```
src/order_agent/  auth.py  kill_switch.py  alerts.py  agent.py  data.py  api.py
tests/
demo.py
```
