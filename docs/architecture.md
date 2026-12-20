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
        G4["4. Kill switch<br/>kill_switch.py"]
        G1 --> G2 --> G3 --> G4
    end

    subgraph Guards["Pluggable guard services"]
        RS[("RateStore<br/>sliding window, 5 per 60 min per key<br/>in-memory now, Redis later")]
        AL["Alerter<br/>throttled, console and log file"]
    end

    subgraph Agent["LangChain agent (agent.py)"]
        LC["Agent loop<br/>max_tokens set"]
        T1["Tool: get_customer<br/>read-only"]
        T2["Tool: get_account<br/>read-only"]
        LC --> T1
        LC --> T2
    end

    LLM[["Self-hosted Llama<br/>Ollama or vLLM<br/>OpenAI-compatible endpoint"]]
    DB[("Mock customer and account data<br/>SQLite, data.py")]
    ST["/stats<br/>allowed, blocked, tokens spent, estimated tokens saved"]

    S --> G1
    P --> G1
    B --> G1

    G4 <--> RS
    G2 -. "403: role denied" .-> AL
    G4 -. "429: limit tripped" .-> AL
    G4 -- "allowed" --> LC
    LC <--> LLM
    T1 --> DB
    T2 --> DB
    LC -. "token usage" .-> ST
    G4 -. "blocked count" .-> ST
```

Key point: everything left of the **Agent** box is the protection layer. A rejected request stops there, so it never reaches the LLM and costs zero tokens.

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
    E -- No --> R429[/429 Too many requests<br/>Retry-After header<br/>alert: kill switch, once per window<br/>blocked count +1/]
    E -- Yes --> F[Call LangChain agent]
    F --> G{Llama reachable?}
    G -- No --> R502[/502 Bad gateway<br/>still counted/]
    G -- Yes --> H[Agent calls read-only tools<br/>get_customer, get_account]
    H --> I[/200 answer<br/>tokens recorded/]

    classDef reject fill:#fde2e2,stroke:#c0392b,color:#000;
    classDef ok fill:#e2f4e5,stroke:#2e8b57,color:#000;
    class R401,R403,R400,R429,R502 reject;
    class I ok;
```

## 3. Sequence: the three demo scenes

```mermaid
sequenceDiagram
    autonumber
    participant U as Caller
    participant API as FastAPI guard
    participant KS as Kill switch (RateStore)
    participant AL as Alerter
    participant AG as LangChain agent
    participant LL as Llama
    participant DB as Customer data

    Note over U,DB: Scene 1: sales user, normal question
    U->>API: POST /ask (sales key)
    API->>KS: check_and_record(key)
    KS-->>API: allowed (1 of 5)
    API->>AG: ask(question)
    AG->>LL: prompt + tools
    LL-->>AG: tool call get_account(C001)
    AG->>DB: lookup
    DB-->>AG: record
    AG->>LL: tool result
    LL-->>AG: final answer
    AG-->>API: answer + token count
    API-->>U: 200 answer

    Note over U,DB: Scene 2: support user is denied
    U->>API: POST /ask (support key)
    API->>AL: role_denied alert
    API-->>U: 403 (no LLM call, no tokens)

    Note over U,DB: Scene 3: bot sends 20 rapid requests
    loop requests 1 to 5
        U->>API: POST /ask (sales key)
        API->>KS: check_and_record(key)
        KS-->>API: allowed
        API->>AG: ask(question)
        AG-->>API: answer
        API-->>U: 200
    end
    loop requests 6 to 20
        U->>API: POST /ask (same key)
        API->>KS: check_and_record(key)
        KS-->>API: blocked, retry_after
        API->>AL: kill_switch alert (first time only)
        API-->>U: 429 + Retry-After (no LLM call, no tokens)
    end
```

## 4. How it protects the budget and stops bots

| Threat | Control | Effect |
|--------|---------|--------|
| Support or other teams reading customer data | Role check before any data tool or LLM call | 403, alert, zero tokens |
| Bot flooding the endpoint | Per-key sliding window, 5 per 60 minutes, atomic | 6th and later requests get 429, zero tokens |
| One expensive prompt | 500-character input cap and `max_tokens` on the LLM call | Bounded cost per allowed request |
| Bot causing errors to dodge the limit | A request counts once it passes the kill switch, even if the LLM then fails | No bypass through 502s |
| Alert flooding during an attack | Throttled kill-switch alerts, one per key per window | One alert, every rejection still logged and counted |
| Model leaking more than intended | Tools are read-only and return one record per id | No bulk export |

Worst-case spend per key is `5 x max_tokens` plus input tokens per hour.
