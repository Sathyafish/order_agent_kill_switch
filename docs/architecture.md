# Order agent with kill switch: logical diagrams

Mermaid diagrams render in GitHub and in the VS Code Markdown preview (with a Mermaid extension).

## 1. Logical architecture

```mermaid
flowchart LR
    subgraph Callers
        S[Sales user]
        P[Support user]
        B[Bot or abusive client]
    end

    subgraph API["FastAPI service (api.py)"]
        direction TB
        G1["1. Authenticate<br/>auth.py"]
        G2["2. Authorize<br/>role must be sales"]
        G3["3. Validate input<br/>1 to 500 characters"]
        G4["4. Request-rate kill switch<br/>kill_switch.py"]
        G5["5. Token-budget kill switch<br/>token_budget.py"]
        G1 --> G2 --> G3 --> G4 --> G5
    end

    subgraph Guards["Pluggable guard services"]
        RS[("RateStore<br/>sliding window, 5 per 60 min per key<br/>in-memory now, Redis later")]
        TS[("TokenStore<br/>per-key 6000 per hour<br/>global 50000 per day<br/>reserve, then settle actual")]
        AL["Alerter<br/>throttled, console and log file"]
    end

    subgraph Agent["LangChain agent (agent.py)"]
        LC["Agent loop<br/>max 4 steps<br/>per-request ceiling 1500 tokens"]
        T1["Tool: get_customer<br/>read-only"]
        T2["Tool: get_account<br/>read-only"]
        LC --> T1
        LC --> T2
    end

    LLM[["Self-hosted Llama<br/>Ollama or vLLM<br/>OpenAI-compatible endpoint"]]
    DB[("Mock customer and account data<br/>SQLite, data.py")]
    ST["/stats (sales only)<br/>allowed, blocked, tokens spent,<br/>estimated tokens saved,<br/>remaining key and global budget"]

    S --> G1
    P --> G1
    B --> G1

    G4 <--> RS
    G5 <--> TS
    G2 -. "403: role denied" .-> AL
    G4 -. "429: rate limit" .-> AL
    G5 -. "429: token budget" .-> AL
    G5 -- "allowed" --> LC
    LC <--> LLM
    T1 --> DB
    T2 --> DB
    LC -. "actual tokens, settle" .-> TS
    TS -.-> ST
    G4 -. "blocked count" .-> ST
```

Key point: everything left of the **Agent** box is the protection layer. A rejected request stops there, so it never reaches the LLM and costs zero tokens. There are two separate kill switches: the **request-rate** switch (who can call, how often) and the **token-budget** switch (how much LLM spend is allowed). The per-request ceiling and step limit inside the agent bound a single request.

## 2. Decision flow for `POST /ask`

```mermaid
flowchart TD
    A([Request arrives with X-API-Key]) --> B{Key known?}
    B -- No --> R401[/401 Unauthorized/]
    B -- Yes --> C{Role is sales?}
    C -- No --> R403[/403 Forbidden<br/>alert: role denied<br/>not counted/]
    C -- Yes --> D{Question 1 to 500 characters?}
    D -- No --> R400[/400 Bad request<br/>not counted/]
    D -- Yes --> E{"Fewer than 5 requests<br/>in last 60 min for this key?<br/>(check and record, atomic)"}
    E -- No --> R429[/429 reason rate_limit<br/>Retry-After header<br/>alert: kill switch, once per window<br/>blocked count +1/]
    E -- Yes --> TB{"Token budget has room?<br/>reserve input estimate + 1500<br/>per-key 6000/hour and<br/>global 50000/day, atomic"}
    TB -- No --> R429T[/429 reason token_budget<br/>Retry-After header<br/>alert: token budget, throttled<br/>blocked count +1/]
    TB -- Yes --> F[Call LangChain agent<br/>max 4 steps]
    F --> G{Llama reachable?}
    G -- No --> R502[/502 Bad gateway<br/>still counted<br/>tokens used so far settled/]
    G -- Yes --> H[Agent calls read-only tools<br/>get_customer, get_account]
    H --> CE{Over 1500 tokens<br/>this request?}
    CE -- Yes --> R422[/422 Aborted<br/>tokens used settled/]
    CE -- No --> I[/200 answer<br/>settle actual tokens,<br/>release unused reservation/]

    classDef reject fill:#fde2e2,stroke:#c0392b,color:#000;
    classDef ok fill:#e2f4e5,stroke:#2e8b57,color:#000;
    class R401,R403,R400,R429,R429T,R502,R422 reject;
    class I ok;
```

## 3. Sequence: the four demo scenes

```mermaid
sequenceDiagram
    autonumber
    participant U as Caller
    participant API as FastAPI guard
    participant KS as Request-rate kill switch (RateStore)
    participant TB as Token-budget kill switch (TokenStore)
    participant AL as Alerter
    participant AG as LangChain agent
    participant LL as Llama
    participant DB as Customer data

    Note over U,DB: Scene 1: sales user, normal question
    U->>API: POST /ask (sales key)
    API->>KS: check_and_record(key)
    KS-->>API: allowed (1 of 5)
    API->>TB: reserve(key, estimate + 1500)
    TB-->>API: reserved
    API->>AG: ask(question)
    AG->>LL: prompt + tools
    LL-->>AG: tool call get_account(C001)
    AG->>DB: lookup
    DB-->>AG: record
    AG->>LL: tool result
    LL-->>AG: final answer
    AG-->>API: answer + token count
    API->>TB: settle(reservation, actual tokens)
    API-->>U: 200 answer

    Note over U,DB: Scene 2: support user is denied
    U->>API: POST /ask (support key)
    API->>AL: role_denied alert
    API-->>U: 403 (no LLM call, no tokens)

    Note over U,DB: Scene 3: bot sends 20 rapid requests on one key
    loop requests 1 to 5
        U->>API: POST /ask (sales key)
        API->>KS: check_and_record(key)
        KS-->>API: allowed
        API->>TB: reserve(key, estimate + 1500)
        TB-->>API: reserved
        API->>AG: ask(question)
        AG-->>API: answer + actual tokens
        API->>TB: settle(reservation, actual)
        API-->>U: 200
    end
    loop requests 6 to 20
        U->>API: POST /ask (same key)
        API->>KS: check_and_record(key)
        KS-->>API: blocked, retry_after
        API->>AL: kill_switch alert (first time only)
        API-->>U: 429 rate_limit + Retry-After (no LLM call, no tokens)
    end

    Note over U,DB: Scene 4: bot rotates across several sales keys
    loop until the global token budget is used up
        U->>API: POST /ask (next sales key)
        API->>KS: check_and_record(key)
        KS-->>API: allowed (each key is under its own limit)
        API->>TB: reserve(key, estimate + 1500)
        TB-->>API: reserved
        API->>AG: ask(question)
        AG-->>API: answer + actual tokens
        API->>TB: settle(reservation, actual)
        API-->>U: 200
    end
    U->>API: POST /ask (another key)
    API->>KS: check_and_record(key)
    KS-->>API: allowed
    API->>TB: reserve(key, estimate + 1500)
    TB-->>API: blocked, scope global
    API->>AL: token_budget alert (global, once per window)
    API-->>U: 429 token_budget + Retry-After (no LLM call, no tokens)
```

## 4. How it protects the budget and stops bots

| Threat | Control | Effect |
|--------|---------|--------|
| Support or other teams reading customer data | Role check before any data tool or LLM call | 403, alert, zero tokens |
| Bot flooding the endpoint | Request-rate kill switch: per-key sliding window, 5 per 60 minutes, atomic | 6th and later requests get 429 `rate_limit`, zero tokens |
| Token spend growing across a user or the whole system | Token-budget kill switch: per-key 6000 tokens per hour and global 50000 tokens per day, reserved before the call and settled to actual after | 429 `token_budget`, zero tokens once the budget is gone |
| Bot rotating keys to avoid the per-key limit | Global daily token budget | Total spend has a hard ceiling no matter how many keys are used |
| One expensive prompt or runaway agent loop | 500-character input cap, `max_tokens` per LLM call, at most 4 agent steps, and a 1500-token per-request ceiling that aborts the run | Bounded cost per request (422 if exceeded) |
| Bot causing errors to dodge the limit | A request counts once it passes the kill switch, even if the LLM then fails | No bypass through 502s |
| Alert flooding during an attack | Throttled kill-switch and token-budget alerts, one per key per window (global budget: one per window) | One alert, every rejection still logged and counted |
| Model leaking more than intended | Tools are read-only and return one record per id | No bulk export |

Worst-case spend per key is 6000 tokens per hour (and at most 5 requests), and total spend across all keys is 50000 tokens per day. `max_tokens` alone is not a spend bound, because an agent makes several LLM calls per request.
