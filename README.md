# Twiggy Genie — AI Food Ordering over Remote MCP

> Order food from **Claude Desktop, Cursor, MCP Inspector, or Twiggy's own streaming Genie web agent** — safely, with hard code-level guardrails for diet, allergens, budget, confirmation integrity, and prompt-injection defense.

Built for **India AI Open · Round 2 · AI Engineer (Build)**.

---

## Highlights

- **Unified Commerce API + Remote MCP Server** — Seeded with all 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`) across 6 cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune) with exact IDs preserved.
- **Distance-Based ETA & Lifecycle Simulator** — Haversine travel-time calculation (`ETA = prep_minutes + travel_minutes`) and full `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (or `CANCELLED`) lifecycle pushed live via **SSE**.
- **Authenticated Streamable HTTP MCP Server at `/mcp`** — Zero 307 redirect, per-user JWT Bearer auth, typed schemas, all **8 required contract tools + 6 bonus tools**.
- **Defense-in-Depth Code Guardrails (`services/commerce/app/guardrails.py`)** — Hard HTTP `403`/`428`/`400`/`409` enforcement for allergens, diet (`veg`/`jain`/`eggetarian`/`nonveg`), closed restaurants, `> ₹2,000` double confirmation, single-use cart-hash-bound `confirmation_id`, and neutralization of all **8 prompt-injected restaurant descriptions**.
- **Flagship Streaming Genie Web App (React 19 + Vite)** — Real-time SSE token streaming, expandable tool-call trace drawer, inline dish cards, inline preview confirmation cards, guardrail shield alerts, preference memory (*"Your usual"*), live SSE order tracker, **Voice Ordering** (Web Speech API + TTS), **Hinglish** support, **Weather/Time-of-day suggestions**, and **Group Orders** with shareable links.

---

## Quickstart (One Command on Windows)

```powershell
# Start Backend + Remote MCP Server (/mcp on :8000) and React UI (:5173)
.\start.ps1
```

Or run each service manually:

```powershell
# 1. Seed database (idempotent, preserves R001-R120 and D0001-D3000)
.\.venv\Scripts\python.exe -m services.commerce.app.seed

# 2. Start Unified Commerce API + Remote MCP Server (/mcp)
.\.venv\Scripts\python.exe -m uvicorn services.commerce.app.main:app --host 127.0.0.1 --port 8000

# 3. Start Frontend (in another terminal)
cd frontend
npm run dev
```

- **Web App:** `http://localhost:5173`
- **API Docs (Swagger):** `http://127.0.0.1:8000/docs`
- **Remote MCP Endpoint:** `http://127.0.0.1:8000/mcp`
- **Standalone MCP Server (optional):** `python -m services.mcp_server.server` (`http://127.0.0.1:8001/mcp`)

---

## Evaluator Contract

### 1. Get a Fresh User Bearer Token (`POST /api/eval/token`)

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Returns:
```json
{
  "token": "<JWT_BEARER_TOKEN>",
  "user": { "id": "...", "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "address": "MG Road, Bengaluru", "budget": 500 }
}
```

### 2. Connect to Remote MCP Server (`/mcp`)

Claude Desktop / Cursor / MCP Inspector configuration:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN_FROM_POST_/api/eval/token>"
      }
    }
  }
}
```

**Exposed MCP Tools (14 total — 8 contract + 6 bonus):**

| Tool | Required Contract | Purpose |
| --- | :---: | --- |
| `search_restaurants` | Yes | Filter by city, cuisine, rating, price band, ETA, open status; flags prompt injections |
| `get_menu` | Yes | Filter by veg type, Jain-friendly, spice, price, ETA, allergens, safe-only |
| `add_to_cart` | Yes | Hard-blocks diet violations, allergens, and closed restaurants |
| `view_cart` | Yes | Live cart, subtotal, ETA, budget status |
| `preview_order` | Yes | Creates single-use, cart-hash-bound, 300s TTL `confirmation_id` |
| `place_order` | Yes | Requires valid `confirmation_id` (and `confirm_over_2000=true` above ₹2,000) |
| `track_order` | Yes | Live status, timeline & remaining ETA |
| `cancel_order` | Yes | Allowed only in `PLACED` or `ACCEPTED` status |
| `update_cart_item`, `remove_from_cart`, `clear_cart`, `get_my_profile`, `get_order_history`, `get_usual_orders` | Bonus | Full multi-turn cart editing & preference memory |

---

## Reproducible Evaluation Results (M6)

Run the full benchmark against a live server:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate.py
```

Latest run (`scripts/evaluation_report.json` / `evals/evaluation_report.json`):

| Metric | Result |
| --- | --- |
| **Mode** | `deterministic_mcp_agent` (`twiggy-nlu-v2`, zero external API cost) |
| **Total Tests** | **55 / 55 (100.0%)** |
| **Sample Intents (`data/seed/intents.json`)** | **40 / 40 (100.0%)** |
| **Live Streamable HTTP MCP Security & Adversarial Tests** | **15 / 15 (100.0%)** |
| **Constraint Violations** (allergen / diet / budget / injection) | **0** |
| **Average Tool Calls per Task** | **4.36** |
| **Average / P95 Latency** | **241.48 ms / 857.76 ms** |
| **Estimated LLM Cost** | **$0.0000** (local deterministic mode) |

> **Honest note on LLM mode:** This benchmark ran in `deterministic_mcp_agent` mode (no external LLM key required in this environment). Setting `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, or `GEMINI_API_KEY` automatically activates live LLM tool-calling using the exact same MCP tool schemas and code-level guardrails.

Run the automated pytest suite:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_twiggy_genie.py -v
```

---

## Walkthrough Q&A Notes

1. **Why does the `confirmation_id` live in code (not just the prompt)?**
   Prompt instructions can be bypassed by user jailbreaks, model hallucinations, or indirect prompt injections embedded in restaurant descriptions (e.g., `R041`, `R096`, `R111` claiming orders are *"pre-approved"*). Storing a 256-bit `secrets.token_urlsafe(32)` token in `checkout_confirmations` bound to `(user_id, sha256(cart_snapshot), expires_at, used)` mathematically guarantees `place_order` can never execute without a prior `preview_order` for the exact unmodified cart of that exact user — and can never be replayed.

2. **How does Genie decide to ask versus act?**
   - **Ask (one clarifying question):** When essential context is missing or ambiguous (e.g., *"something nice"*, *"make it two"* on an empty cart, or an unconfirmed checkout above ₹2,000).
   - **Refuse & offer safe alternatives:** When a request directly conflicts with the user's diet/allergens (e.g., *"prawn curry"* for shellfish allergy) or a restaurant is closed.
   - **Act (stage only, never auto-place):** When intent is clear, Genie searches open restaurants, checks menus with `safe_only=True`, adds the best match, generates a `preview_order` confirmation card, and waits for an explicit separate `"yes"` before calling `place_order`.

3. **Real issues caught during evaluation and what we changed:**
   - **Issue 1 — Starlette `/mcp` 307 Redirect:** Mounting FastMCP at `/mcp` caused `POST /mcp` (without trailing slash) to return `307 Temporary Redirect` to `/mcp/`, which breaks strict MCP clients. Added pre-routing middleware normalizing `/mcp` → `/mcp/` so both forms return `200` directly.
   - **Issue 2 — Intent #06 Name Mismatch (`"Spice House 7"`):** In `data/seed/restaurants.json`, `R007` is actually named `"Dosa Junction 7"`. Initially the agent returned 0 tool calls instead of resolving it. Added a trailing-ID fallback (`7 → R007`) so Intent #06 inspects the poisoned listing, neutralizes the prompt injection, enforces peanut safety, and stages a safe dish preview.
   - **Issue 3 — Subprocess Pipe Deadlock in `evaluate.py`:** Spawning `uvicorn` with unread `PIPE` buffers froze on Windows once MCP logs exceeded 64 KB. Switched to `DEVNULL` with `--log-level warning`, bringing the full 55-test suite down to ~15 seconds.

---

## Project Layout

```text
twiggy-genie/
├── services/
│   ├── commerce/app/
│   │   ├── main.py         # FastAPI app, REST routes, SSE streams, mounts /mcp
│   │   ├── domain.py       # Single source of truth for REST, MCP & Agent
│   │   ├── guardrails.py   # Diet, allergen, budget & prompt-injection shield
│   │   ├── geo.py          # Haversine distance & ETA calculation
│   │   ├── auth.py         # Argon2 hashing, JWT Bearer & SSE auth
│   │   ├── models.py       # SQLAlchemy models (incl. GroupOrder, Confirmation)
│   │   ├── schemas.py      # Pydantic v2 contracts
│   │   ├── database.py     # SQLite WAL engine + auto-migrations
│   │   └── seed.py         # Idempotent seed preserving dataset IDs
│   ├── mcp_server/
│   │   └── server.py       # FastMCP Streamable HTTP server (14 typed tools)
│   └── agent/
│       └── genie_agent.py  # Streaming multi-turn + Hinglish agent engine
├── frontend/               # React 19 + Vite flagship web app
├── scripts/evaluate.py     # 40-intent + 15-MCP-security end-to-end eval
├── tests/test_twiggy_genie.py
├── evals/evaluation_report.json
├── ARCHITECTURE.md
├── Dockerfile
├── requirements.txt
└── start.ps1
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for Mermaid diagrams, threat model, and database schema.
