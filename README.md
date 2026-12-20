# Order agent with kill switch

A small demo agent that helps the sales team look up customer and account information, with two protections working together:

1. **Sales-only access:** support and other teams get a 403 and never reach customer data or the LLM.
2. **Kill switch:** after 5 requests in a rolling hour from one API key, the 6th and later requests are rejected before they reach the LLM. This caps token cost and stops bot abuse at the same time.

Stack: Python, FastAPI, LangChain, and a self-hosted Llama model served through an OpenAI-compatible endpoint (Ollama or vLLM).

> **Status:** design and implementation plan are complete. Code is being built task by task. See [the plan](docs/superpowers/plans/2026-12-19-order-agent-kill-switch.md).

## How it works

```mermaid
flowchart LR
    C[Caller] --> A1["1. Authenticate"]
    A1 --> A2["2. Authorize: sales only"]
    A2 --> A3["3. Validate input"]
    A3 --> A4["4. Kill switch: 5 per hour per key"]
    A4 -- allowed --> AG["LangChain agent"]
    AG <--> LLM[["Self-hosted Llama"]]
    AG --> DB[("Mock customer data")]
    A2 -. "403" .-> AL["Alerts"]
    A4 -. "429" .-> AL
```

A rejected request stops before the agent, so it costs zero tokens. For the full diagrams (architecture, decision flow and demo sequence), see [docs/architecture.md](docs/architecture.md).

### Responses

| Status | Meaning | Counts toward the limit |
|--------|---------|-------------------------|
| 200 | Answer returned | Yes |
| 400 | Empty input, or more than 500 characters | No |
| 401 | Missing or unknown API key | No |
| 403 | Role is not `sales` (alert sent) | No |
| 429 | Kill switch tripped, `Retry-After` header set (alert sent, once per window) | No |
| 502 | Llama server unreachable | Yes |

### Budget protection

- Rate limit per API key: 5 requests per rolling 60 minutes, checked and recorded atomically.
- `max_tokens` is set on every LLM call, and input is capped at 500 characters.
- `GET /stats` (sales only) reports requests allowed, requests blocked, tokens spent and estimated tokens saved.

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

Configuration (environment variables):

| Variable | Default |
|----------|---------|
| `LLM_BASE_URL` | `http://localhost:11434/v1` |
| `LLM_MODEL` | `llama3.1` |
| `LLM_MAX_TOKENS` | `300` |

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
| `support-key-carol` | Carol | support |

Example request:

```bash
curl -X POST localhost:8000/ask \
  -H "X-API-Key: sales-key-alice" -H "Content-Type: application/json" \
  -d '{"question": "What plan is customer C001 on?"}'
```

Expected demo result: scene 1 answers, scene 2 returns 403 with an alert, and in scene 3 the bot gets 5 successes and 15 rejections (429), one alert, and a summary of tokens spent and estimated tokens saved.

## Limitations

- The rate store is in memory and resets on restart. It sits behind a `RateStore` interface, so Redis can replace it.
- API keys come from a static table. Real deployments need proper authentication (OAuth or SSO).
- Customer data is mock data in SQLite, not a real CRM.
- Limits are per key only. Bots that rotate keys are not caught (per-IP limiting is out of scope).
- Alerts go to the console and `alerts.log` only.

## Project documents

- [Design spec](docs/superpowers/specs/2026-12-19-order-agent-kill-switch-design.md)
- [Implementation plan](docs/superpowers/plans/2026-12-19-order-agent-kill-switch.md)
- [Architecture diagrams](docs/architecture.md)
