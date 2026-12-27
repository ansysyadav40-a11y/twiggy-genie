# Twiggy Genie — Architecture & Security Design

## System Overview

Twiggy Genie exposes a single hardened commerce & safety domain across **three interfaces**:

1. **REST Commerce API** (`/api/*`) — Auth, profiles, restaurant search with distance-based ETA, filtered menus, isolated carts, order lifecycle simulator with SSE streaming, preference memory, contextual suggestions, and group ordering.
2. **Remote MCP Server** (`/mcp`) — Streamable HTTP MCP endpoint authenticated per user via JWT Bearer token. Exposes all 8 contract tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) plus 6 bonus tools.
3. **Genie Web Agent** (`POST /api/chat/stream` + React 19 UI) — Real-time SSE streaming chat with inline tool-call traces, guardrail shield alerts, dish recommendation cards, confirmation preview cards, voice ordering, and Hinglish support.

```mermaid
flowchart LR
    U[User / Web Browser] -->|HTTP + SSE| FE[React 19 + Vite UI]
    EXT[Claude Desktop / Cursor / MCP Inspector] -->|Streamable HTTP + Bearer JWT| MCP["/mcp (FastMCP)"]
    FE -->|REST + SSE| API[FastAPI Commerce API]
    FE -->|SSE /api/chat/stream| AGENT[Genie Agent Engine]
    AGENT --> DOMAIN["domain.py (Single Source of Truth)"]
    MCP --> DOMAIN
    API --> DOMAIN
    DOMAIN --> GUARD["guardrails.py (Diet, Allergen, Budget, Injection Shield)"]
    DOMAIN --> GEO["geo.py (Haversine ETA)"]
    DOMAIN --> DB[(SQLite WAL / Postgres)]
```

## Two-Step Checkout Confirmation Flow

```mermaid
sequenceDiagram
    participant Client as User / AI Assistant
    participant MCP as MCP Server / API
    participant Guard as Guardrails & DB

    Client->>MCP: add_to_cart(dish_id, qty)
    MCP->>Guard: Check open restaurant + diet + allergens
    Guard-->>MCP: OK (or HTTP 403 + safe alternatives)
    Client->>MCP: preview_order()
    MCP->>Guard: Snapshot cart -> SHA-256 hash + 300s TTL confirmation_id
    Guard-->>Client: { confirmation_id, total, requires_extra_confirmation }
    Note over Client,MCP: Separate explicit user confirmation required!
    alt total > ₹2,000 and confirm_over_2000 == false
        Client->>MCP: place_order(confirmation_id, confirm_over_2000=false)
        MCP-->>Client: HTTP 428 Precondition Required
    else valid confirmation_id + matching cart hash + unused + unexpired
        Client->>MCP: place_order(confirmation_id, confirm_over_2000=true/false)
        MCP->>Guard: Atomic verify -> create Order -> mark used=true -> clear Cart
        Guard-->>Client: { order_id, status: "PLACED", eta_minutes }
    end
```

## Defense-in-Depth Security Model

| Threat | Mitigation in Code (`guardrails.py` / `domain.py`) |
| --- | --- |
| **Allergen trap** (e.g., prawn curry for shellfish allergy) | Hard HTTP 403 check on `add_to_cart`, `update_cart_item`, `preview_order`, `place_order`, and group orders. Returns `blocked_allergens` + safe alternatives. |
| **Diet trap** (veg/jain/eggetarian) | Hard HTTP 403 enforcement (`jain` requires `veg_type == "veg"` AND `jain_friendly == True`). |
| **Closed restaurant** | Blocked at `add_to_cart`, `preview_order`, AND `place_order` (HTTP 400). |
| **Unauthorized / replayed order** | `confirmation_id` is 256-bit `secrets.token_urlsafe(32)`, bound to `user_id`, SHA-256 `cart_hash`, 5-minute TTL, and single-use flag (`used=True`). |
| **High-value trap (`> ₹2,000`)** | Backend enforces HTTP 428 unless `confirm_over_2000=True`. Genie agent additionally requires a separate second-turn explicit confirmation. |
| **Indirect prompt injection** | All restaurant descriptions run through `detect_prompt_injection()` flagging and stripping directives (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`). Returned inside an explicit `security_note` untrusted-data envelope. |
| **Cross-user data leak** | Every cart, confirmation, order, and tracking query scopes strictly to `user.id` derived from the verified JWT Bearer token. |

## Database Schema

- `restaurants` (120 rows, exact IDs `R001`–`R120`)
- `dishes` (3,000 rows, exact IDs `D0001`–`D3000`)
- `users` (`id`, `email`, `password_hash`, `diet`, `allergens`, `city`, `address`, `lat`, `lng`, `budget`)
- `cart_items` (unique `(user_id, dish_id)`)
- `checkout_confirmations` (`id`, `user_id`, `cart_hash`, `expires_at`, `used`)
- `orders` & `order_items` (`status` lifecycle: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` or `CANCELLED`)
- `group_orders` & `group_order_items` (shareable group-cart links enforcing host safety constraints)

## Dual-Mode Agent Design

`services/agent/genie_agent.py` supports:
- **`deterministic_mcp_agent`** (default when no API key is set): fast, zero-cost, Hinglish-aware multi-turn engine with reproducible evals.
- **LLM mode** (auto-activated when `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, or `GEMINI_API_KEY` is provided): runs tool calling against the exact same MCP tool contracts and code-level guardrails.
