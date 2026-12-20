"""FastAPI app: authenticate, authorize, validate, rate limit, token budget, agent."""

import logging
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from order_agent.agent import (
    Agent,
    AgentUnavailable,
    LlamaAgent,
    TokenCeilingExceeded,
)
from order_agent.alerts import Alerter, AlertEvent, LogAlerter, ThrottledAlerter
from order_agent.auth import Authenticator, default_authenticator
from order_agent.config import Settings, load_dotenv
from order_agent.data import CustomerStore
from order_agent.kill_switch import InMemoryRateStore, RateStore
from order_agent.token_budget import InMemoryTokenStore, TokenStore

log = logging.getLogger("order_agent.api")

MAX_QUESTION_CHARS = 500


def create_app(
    authenticator: Authenticator,
    rate_store: RateStore,
    token_store: TokenStore,
    alerter: Alerter,
    agent: Agent,
    clock=time.time,
    request_ceiling: int = 1500,
) -> FastAPI:
    app = FastAPI(title="Order agent with kill switch")
    lock = threading.Lock()
    stats = {"allowed": 0, "blocked": 0, "tokens_spent": 0}

    def alert(kind: str, user: str, role: str, reason: str) -> None:
        try:
            alerter.send(AlertEvent(kind, user, role, reason, clock()))
        except Exception:
            log.exception("alert delivery failed")

    def error(status: int, detail: str, **extra) -> JSONResponse:
        headers = {}
        if "retry_after" in extra:
            headers["Retry-After"] = str(extra.pop("retry_after"))
        return JSONResponse(
            {"detail": detail, **extra}, status_code=status, headers=headers
        )

    def authenticate(request: Request):
        """Returns (user, api_key, error_response)."""
        api_key = request.headers.get("X-API-Key")
        user = authenticator.authenticate(api_key)
        if user is None:
            return None, api_key, error(401, "Invalid or missing API key")
        if user.role != "sales":
            alert("role_denied", user.name, user.role, "non-sales role denied")
            return None, api_key, error(403, "Not permitted")
        return user, api_key, None

    def settle(reservation, tokens: int) -> None:
        token_store.settle(reservation, tokens)
        with lock:
            stats["tokens_spent"] += tokens

    @app.post("/ask")
    async def ask(request: Request):
        user, api_key, err = authenticate(request)
        if err:
            return err

        try:
            body = await request.json()
        except ValueError:
            return error(400, "Body must be JSON")
        question = body.get("question") if isinstance(body, dict) else None
        if not isinstance(question, str) or not question.strip():
            return error(400, "question must be a non-empty string")
        if len(question) > MAX_QUESTION_CHARS:
            return error(400, f"question must be at most {MAX_QUESTION_CHARS} characters")

        rate = rate_store.check_and_record(api_key)
        if not rate.allowed:
            with lock:
                stats["blocked"] += 1
            alert(
                "kill_switch",
                user.name,
                user.role,
                f"{rate.count} requests in window; retry in {rate.retry_after}s",
            )
            return error(
                429,
                "Too many requests",
                reason="rate_limit",
                retry_after=rate.retry_after,
            )

        budget = token_store.reserve(api_key, len(question) // 4 + request_ceiling)
        if not budget.allowed:
            with lock:
                stats["blocked"] += 1
            if budget.scope == "global":
                alert("token_budget", "global", "system", "global token budget exhausted")
            else:
                alert("token_budget", user.name, user.role, "per-key token budget exhausted")
            return error(
                429,
                "Token budget exhausted",
                reason="token_budget",
                retry_after=budget.retry_after,
            )

        with lock:
            stats["allowed"] += 1
        reservation = budget.reservation
        try:
            result = await run_in_threadpool(agent.ask, question)
        except TokenCeilingExceeded as exc:
            settle(reservation, exc.tokens_used)
            return error(422, "Request exceeded the token ceiling")
        except AgentUnavailable as exc:
            settle(reservation, exc.tokens_used)
            log.error("LLM unavailable: %s", exc)
            return error(502, "LLM unavailable")
        settle(reservation, result.tokens)
        return {"answer": result.answer}

    @app.get("/stats")
    async def get_stats(request: Request):
        user, api_key, err = authenticate(request)
        if err:
            return err
        with lock:
            allowed, blocked, spent = (
                stats["allowed"],
                stats["blocked"],
                stats["tokens_spent"],
            )
        saved = blocked * (spent // allowed) if allowed else 0
        remaining = token_store.remaining(api_key)
        return {
            "allowed": allowed,
            "blocked": blocked,
            "tokens_spent": spent,
            "estimated_tokens_saved": saved,
            "key_tokens_remaining": remaining["key_remaining"],
            "global_tokens_remaining": remaining["global_remaining"],
        }

    return app


def build_default_app() -> FastAPI:
    load_dotenv()
    s = Settings.from_env()
    agent = LlamaAgent(
        CustomerStore(),
        base_url=s.llm_base_url,
        model=s.llm_model,
        max_tokens=s.llm_max_tokens,
        api_key=s.llm_api_key,
        ceiling=s.request_token_ceiling,
        max_steps=s.max_agent_steps,
    )
    return create_app(
        default_authenticator(),
        InMemoryRateStore(),
        InMemoryTokenStore(
            per_key_limit=s.key_token_budget, global_limit=s.global_token_budget
        ),
        ThrottledAlerter(LogAlerter()),
        agent,
        request_ceiling=s.request_token_ceiling,
    )


def main() -> None:
    import uvicorn

    uvicorn.run(build_default_app(), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
