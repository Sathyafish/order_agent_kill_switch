# Order agent with kill switch

A small demo agent that helps the sales team look up customer and account information, with two protections working together:

1. **Sales-only access:** support and other teams get a 403 and never reach customer data or the LLM.
2. **Two kill switches:** requests are rejected before they reach the LLM, which caps token cost and stops bot abuse at the same time.
   - **Request-rate kill switch:** after 5 requests in a rolling hour from one API key, the 6th and later requests are rejected.
   - **Token-budget kill switch:** a per-request ceiling, a per-key hourly token budget and a global daily token budget. The global budget is the hard spend ceiling and also stops bots that rotate keys.

Stack: Python, FastAPI, LangChain, and a self-hosted Llama model served through an OpenAI-compatible endpoint (Ollama or vLLM).

> **Status:** design and implementation plan are complete. Code is being built task by task. See [the plan](docs/superpowers/plans/2026-12-19-order-agent-kill-switch.md).

## How it works

```mermaid
flowchart LR
    C[Caller] --> A1["1. Authenticate"]
    A1 --> A2["2. Authorize: sales only"]
    A2 --> A3["3. Validate input"]
    A3 --> A4["4. Request-rate kill switch<br/>5 per hour per key"]
    A4 --> A5["5. Token-budget kill switch<br/>per key and global"]
    A5 -- allowed --> AG["LangChain agent<br/>4 steps, 1500-token ceiling"]
    AG <--> LLM[["Self-hosted Llama"]]
    AG --> DB[("Mock customer data")]
    A2 -. "403" .-> AL["Alerts"]
    A4 -. "429" .-> AL
    A5 -. "429" .-> AL
```

A rejected request stops before the agent, so it costs zero tokens. For the full diagrams (architecture, decision flow and demo sequence), see [docs/architecture.md](docs/architecture.md).

### Responses

| Status | Meaning | Counts toward the limit |
|--------|---------|-------------------------|
| 200 | Answer returned | Yes |
| 400 | Empty input, or more than 500 characters | No |
| 401 | Missing or unknown API key | No |
| 403 | Role is not `sales` (alert sent) | No |
| 422 | Request aborted for passing the per-request token ceiling | Yes (actual tokens recorded) |
| 429 | A kill switch tripped (`reason` is `rate_limit` or `token_budget`), `Retry-After` header set (alert sent, once per window) | No |
| 502 | Llama server unreachable | Yes |

### Budget protection

- **Request rate:** 5 requests per rolling 60 minutes per API key, checked and recorded atomically.
- **Token budget:** before each LLM call, the worst case (estimated input plus the 1500-token ceiling) is reserved against a per-key budget (6000 tokens per hour) and a global budget (50000 tokens per day). After the call the reservation is replaced by the actual tokens used. All defaults are configurable.
- **Per request:** at most 4 agent steps, a 1500-token ceiling that aborts the run, `max_tokens` on each LLM call and a 500-character input cap. `max_tokens` alone is not a spend bound, because an agent makes several LLM calls per request.
- `GET /stats` (sales only) reports requests allowed, requests blocked, tokens spent, estimated tokens saved and remaining token budgets.

## Setup

Requires Python 3.11 or later.

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Start a local Llama model (example with Ollama):

```bash
ollama pull llama3.1
```

Configuration (environment variables, or a git-ignored `.env` file; never commit your LLM key):

| Variable | Default |
|----------|---------|
| `LLM_BASE_URL` | `http://localhost:11434/v1` |
| `LLM_MODEL` | `llama3.1` |
| `LLM_API_KEY` | `not-needed` (Ollama ignores it; set a real key if your vLLM or gateway requires one) |
| `LLM_MAX_TOKENS` | `300` |
| `REQUEST_TOKEN_CEILING` | `1500` |
| `MAX_AGENT_STEPS` | `4` |
| `KEY_TOKEN_BUDGET` (per hour) | `6000` |
| `GLOBAL_TOKEN_BUDGET` (per day) | `50000` |

## Run

```bash
# Tests (use a fake agent, no tokens spent)
.venv/bin/pytest -v

# API server
.venv/bin/python -m order_agent.api

# Three-scene demo: sales answer, support denied, bot blocked
.venv/bin/python demo.py
```

Demo API keys:

| Key | User | Role |
|-----|------|------|
| `sales-key-alice` | Alice | sales |
| `sales-key-bob` | Bob | sales |
| `sales-key-dave` | Dave | sales |
| `support-key-carol` | Carol | support |

Example request:

```bash
curl -X POST localhost:8000/ask \
  -H "X-API-Key: sales-key-alice" -H "Content-Type: application/json" \
  -d '{"question": "What plan is customer C001 on?"}'
```

Expected demo result: scene 1 answers, scene 2 returns 403 with an alert, in scene 3 the bot gets 5 successes and 15 rejections (429), one alert, and a summary of tokens spent and estimated tokens saved, and in scene 4 a bot rotating across several keys is stopped by the global token budget.

## Limitations

- The rate store is in memory and resets on restart. It sits behind a `RateStore` interface, so Redis can replace it.
- API keys come from a static table. Real deployments need proper authentication (OAuth or SSO).
- Customer data is mock data in SQLite, not a real CRM.
- The request-rate limit is per key only. Bots that rotate keys are stopped by the global token budget, not by the rate limit (per-IP limiting is out of scope).
- Alerts go to the console and `alerts.log` only.

## Project documents

- [Design spec](docs/superpowers/specs/2026-12-19-order-agent-kill-switch-design.md)
- [Implementation plan](docs/superpowers/plans/2026-12-19-order-agent-kill-switch.md)
- [Architecture diagrams](docs/architecture.md)
