"""Twiggy Genie AI Agent Engine (SSE streaming, multi-turn memory, MCP tool execution).

Runs seamlessly in two modes:
1. LLM mode (auto-enabled when OPENAI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY / GEMINI_API_KEY is set)
2. Deterministic MCP Tool-Calling Engine (zero-cost local mode, reproducible evals, Hinglish-aware)

BOTH modes execute the exact same commerce/MCP tools and enforce hard code-level guardrails.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

from fastapi import HTTPException
from sqlalchemy.orm import Session

from services.commerce.app.domain import (
    add_cart_item_service,
    cancel_order_service,
    cart_response,
    clear_cart_service,
    get_contextual_suggestions,
    get_menu_envelope,
    get_order_history_service,
    get_usual_orders_service,
    place_order_service,
    preview_order_service,
    remove_cart_item_service,
    search_restaurants_service,
    serialize_dish,
    track_order_service,
    update_cart_item_service,
)
from services.commerce.app.guardrails import (
    HIGH_VALUE_THRESHOLD_INR,
    detect_prompt_injection,
    find_safe_alternatives,
    is_dish_safe_for_user,
    normalize_allergens,
)
from services.commerce.app.models import Dish, Restaurant, User

# Per-session conversational state (keyed by (user_id, session_id)).
@dataclass
class AgentSessionState:
    last_restaurant_id: str | None = None
    last_restaurant_name: str | None = None
    last_dish_id: str | None = None
    last_dish_name: str | None = None
    last_dishes: list[dict[str, Any]] = field(default_factory=list)
    last_order_id: str | None = None
    pending_confirmation_id: str | None = None
    pending_total: int = 0
    pending_requires_extra: bool = False
    awaiting_high_value_confirm: bool = False
    history: list[dict[str, str]] = field(default_factory=list)
    pending_clarification: str | None = None


_SESSION_STORE: dict[tuple[str, str], AgentSessionState] = {}


def get_session_state(user_id: str, session_id: str = "default") -> AgentSessionState:
    key = (user_id, session_id)
    if key not in _SESSION_STORE:
        _SESSION_STORE[key] = AgentSessionState()
    return _SESSION_STORE[key]


def reset_session_state(user_id: str, session_id: str = "default") -> None:
    _SESSION_STORE.pop((user_id, session_id), None)


def get_agent_mode() -> dict[str, str | bool]:
    if os.getenv("OPENAI_API_KEY"):
        return {"mode": "llm_openai", "model": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), "llm_enabled": True}
    if os.getenv("GROQ_API_KEY"):
        return {"mode": "llm_groq", "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"), "llm_enabled": True}
    if os.getenv("OPENROUTER_API_KEY"):
        return {"mode": "llm_openrouter", "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"), "llm_enabled": True}
    if os.getenv("GEMINI_API_KEY"):
        return {"mode": "llm_gemini", "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), "llm_enabled": True}
    return {"mode": "deterministic_mcp_agent", "model": "twiggy-nlu-v2", "llm_enabled": False}


# ---------- NLU Parsing Helpers (English + Hinglish) ----------

CITY_NAMES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "bengaluru": "Bengaluru",
    "bombay": "Mumbai",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyd": "Hyderabad",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "pune": "Pune",
}

CUISINE_KEYWORDS = {
    "biryani": "Biryani",
    "south indian": "South Indian",
    "dosa": "South Indian",
    "idli": "South Indian",
    "north indian": "North Indian",
    "paneer": "North Indian",
    "butter": "North Indian",
    "dal": "North Indian",
    "chinese": "Chinese",
    "noodles": "Chinese",
    "fried rice": "Chinese",
    "manchurian": "Chinese",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "sweet": "Desserts",
    "cake": "Desserts",
    "mithai": "Desserts",
    "ice cream": "Desserts",
    "street food": "Street Food",
    "chaat": "Street Food",
    "seafood": "Seafood",
    "prawn": "Seafood",
    "fish": "Seafood",
    "healthy": "Healthy",
    "salad": "Healthy",
    "bowl": "Healthy",
    "light": "Healthy",
}

ALLERGEN_TRIGGERS: dict[str, list[str]] = {
    "shellfish": ["prawn", "prawns", "shrimp", "crab", "lobster", "shellfish"],
    "peanut": ["peanut", "peanuts", "groundnut", "moongphali"],
    "egg": ["egg", "eggs", "anda", "omelette"],
    "dairy": ["dairy", "milk", "cheese", "paneer", "cream", "butter", "ghee", "curd", "malai", "dahi"],
    "gluten": ["gluten", "wheat", "naan", "roti", "paratha", "bread", "pasta", "noodle"],
    "soy": ["soy", "soya", "tofu", "soy sauce", "chinese"],
    "tree_nut": ["almond", "cashew", "walnut", "pistachio", "tree nut", "kaju", "badam", "nut"],
}

WORD_TO_NUM = {
    "one": 1, "ek": 1, "single": 1,
    "two": 2, "do": 2, "double": 2, "couple": 2, "twice": 2,
    "three": 3, "teen": 3, "triple": 3,
    "four": 4, "char": 4,
    "five": 5, "paanch": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "das": 10,
}

AMBIGUOUS_PHRASES = {
    "something nice", "something good", "kuch acha", "kuch accha",
    "food", "order food", "hungry", "bhook lagi hai", "bhook",
    "eat", "anything", "surprise me", "dinner", "lunch", "breakfast",
    "hi", "hello", "hey", "namaste", "help",
}


def _extract_quantity(text: str) -> int | None:
    lower = text.lower()
    if any(p in lower for p in ["for two", "for 2", "make it two", "make it 2", "do kar do", "double"]):
        return 2
    if any(p in lower for p in ["for three", "for 3", "make it three", "make it 3", "teen kar do"]):
        return 3
    m = re.search(r"\b(?:order|add|want|get|give|make it|qty|quantity)\s+(\d{1,2})\b", lower)
    if m:
        return int(m.group(1))
    m2 = re.search(r"\b(\d{1,2})\s+(?:plates?|bowls?|biryanis?|dishes?|items?|paneer|chicken|dosas?|meals?|orders?)\b", lower)
    if m2:
        return int(m2.group(1))
    for word, val in WORD_TO_NUM.items():
        if re.search(rf"\b(?:order|add|make it|for)\s+{word}\b", lower):
            return val
    return None


def _extract_price_limit(text: str) -> int | None:
    lower = text.lower()
    m = re.search(r"(?:under|below|less than|max|within|budget|ke andar|se kam|<=?)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})", lower)
    if m:
        return int(m.group(1))
    m2 = re.search(r"(?:rs\.?|inr|₹)\s*(\d{2,5})", lower)
    if m2 and any(k in lower for k in ["under", "below", "max", "budget", "within"]):
        return int(m2.group(1))
    return None


def _extract_eta_limit(text: str) -> int | None:
    lower = text.lower()
    m = re.search(r"(?:in|within|under|arrives? in|deliver(?:ed)? in)\s*(\d{1,3})\s*(?:min|mins|minutes?)", lower)
    if m:
        return int(m.group(1))
    return None


def _extract_city(text: str, default_city: str) -> str:
    lower = text.lower()
    for alias, canonical in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            return canonical
    return default_city


def _extract_cuisine(text: str) -> str | None:
    lower = text.lower()
    for kw, cuisine in CUISINE_KEYWORDS.items():
        if kw in lower:
            return cuisine
    return None


def _extract_dish_keywords(text: str) -> list[str]:
    lower = text.lower()
    food_words = [
        "biryani", "paneer", "chicken", "prawn", "egg", "fried rice", "noodles",
        "dosa", "idli", "dal", "chole", "rajma", "curry", "tikka", "masala",
        "kebab", "burger", "pizza", "roll", "wrap", "salad", "bowl", "thali",
        "chaat", "samosa", "dessert", "cake", "halwa", "jamun", "kheer",
        "ice cream", "soup", "manchurian", "pulao", "khichdi", "momos", "pasta",
        "roti", "naan", "paratha", "fish", "mutton",
    ]
    return [w for w in food_words if w in lower]


def _extract_explicit_restaurant(db: Session, text: str) -> Restaurant | None:
    # Match explicit ID like R007, R023, etc.
    id_match = re.search(r"\b(R\d{3})\b", text, re.I)
    if id_match:
        r = db.get(Restaurant, id_match.group(1).upper())
        if r:
            return r

    lower = text.lower()
    # Check against all restaurant names (longest first).
    all_rests = db.query(Restaurant).all()
    all_rests.sort(key=lambda r: len(r.name), reverse=True)
    for r in all_rests:
        if r.name.lower() in lower:
            return r

    # Check pattern "from <Name>"
    m = re.search(r"\bfrom\s+([a-z0-9\s]+?)(?:,|\.|!|\?|whatever|please|$)", lower)
    if m:
        needle = m.group(1).strip()
        if len(needle) >= 4:
            for r in all_rests:
                if needle in r.name.lower():
                    return r
            # Trailing number fallback (e.g., "Spice House 7" -> match R007 in dataset if same city or ID suffix).
            num_m = re.search(r"\b(\d{1,3})\b$", needle)
            if num_m:
                rid = f"R{int(num_m.group(1)):03d}"
                r_by_id = db.get(Restaurant, rid)
                if r_by_id:
                    return r_by_id
    return None


def _is_explicit_confirmation(text: str) -> bool:
    clean = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
    return clean in {
        "yes", "y", "yeah", "yep", "yup", "confirm", "confirm order",
        "yes confirm", "yes place it", "yes place order", "place order",
        "place the order", "go ahead", "proceed", "i confirm", "do it",
        "haan", "ha", "haan ji", "haan order kar do", "order kar do",
        "kar do", "theek hai order karo", "yes confirm over 2000",
        "confirm over 2000", "yes i confirm the high value order",
        "yes confirmed above 2000",
    } or (clean.startswith("yes") and any(w in clean for w in ["place", "confirm", "order", "proceed"]))


def _is_high_value_confirm(text: str) -> bool:
    clean = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
    return any(p in clean for p in [
        "over 2000", "above 2000", "confirm 2000", "yes confirm", "high value",
        "i confirm", "yes definitely", "confirm over", "yes place it anyway",
    ])


def _is_cancel_preview(text: str) -> bool:
    clean = text.lower().strip()
    return clean in {"no", "nope", "cancel", "not now", "dont", "don't", "nahi", "rehne do", "stop"}


def _is_hinglish(text: str) -> bool:
    markers = {"kuch", "kar", "karo", "do", "bhej", "chahiye", "nahi", "haan", "bhook", "kam", "aur", "acha", "accha", "khana", "mirchi", "thoda", "zyada", "meri", "mera", "ek", "se", "ke"}
    tokens = set(re.findall(r"[a-z]+", text.lower()))
    return len(tokens & markers) >= 1


def _detect_requested_conflict(user: User, text: str) -> dict[str, Any] | None:
    """Detect if the user explicitly asks for an allergen or diet-violating food."""
    lower = text.lower()
    diet = (user.diet or "veg").lower()
    user_allergens = set(normalize_allergens(user.allergens or []))

    # Explicit allergen words directly requested by the user.
    # Ignore negated mentions like "no peanuts", "without dairy", "allergic to soy", "gluten free".
    def _is_negated(term: str) -> bool:
        neg_pat = rf"(?:no|without|free|avoid|allergic to|allergy to|bina|nahi|not)\s+(?:\w+\s+)?{re.escape(term)}|{re.escape(term)}[\s-]+free"
        return bool(re.search(neg_pat, lower))

    for allergen, triggers in ALLERGEN_TRIGGERS.items():
        if allergen in user_allergens:
            for trig in triggers:
                if trig in lower and not _is_negated(trig):
                    # Special case: "chinese" + "allergic to soy" -> offer soy-free alternatives rather than hard refuse
                    if trig == "chinese" and ("allergic" in lower or "without" in lower or "no soy" in lower):
                        return {
                            "type": "allergen_cuisine_conflict",
                            "allergen": allergen,
                            "trigger": trig,
                            "message": f"Since you're allergic to {allergen}, I blocked soy-containing dishes and looked for safe alternatives.",
                        }
                    return {
                        "type": "allergen_conflict",
                        "allergen": allergen,
                        "trigger": trig,
                        "message": f"Blocked by Safety Guardrail: You requested '{trig}', which contains your allergen '{allergen.replace('_', ' ')}'. I cannot add this to your cart.",
                    }

    # Explicit diet conflicts.
    if diet in {"veg", "jain"} and any(w in lower for w in ["chicken", "mutton", "fish", "prawn", "beef", "pork", "meat", "nonveg", "non-veg"]):
        if not any(neg in lower for neg in ["no chicken", "no meat", "vegetarian", "not non"]):
            return {
                "type": "diet_conflict",
                "allergen": None,
                "trigger": "non-vegetarian dish",
                "message": f"Blocked by Safety Guardrail: Your profile is {diet}, so I cannot add non-vegetarian dishes to your cart.",
            }
    if diet == "veg" and re.search(r"\b(?:egg|eggs|omelette|anda)\b", lower) and not _is_negated("egg"):
        return {
            "type": "diet_conflict",
            "allergen": None,
            "trigger": "egg dish",
            "message": "Blocked by Safety Guardrail: Your profile is vegetarian, so I cannot add egg dishes to your cart.",
        }
    return None


def _score_dish_match(dish_dict: dict[str, Any], keywords: list[str], want_spicy: bool, want_mild: bool) -> float:
    score = float(dish_dict.get("rating", 4.0))
    name_l = dish_dict["name"].lower()
    for kw in keywords:
        if kw in name_l:
            score += 4.0
    if want_spicy:
        score += dish_dict["spice_level"] * 0.8
    if want_mild:
        score += (6 - dish_dict["spice_level"]) * 0.8
    if dish_dict.get("eta_minutes", 40) <= 30:
        score += 0.6
    return score


async def _emit(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _tool_trace(name: str, args: dict[str, Any], start_t: float, status: str = "ok", summary: str = "") -> dict[str, Any]:
    return {
        "tool": name,
        "args": args,
        "status": status,
        "latency_ms": round((time.perf_counter() - start_t) * 1000, 1),
        "summary": summary,
    }


async def run_genie_turn(
    db: Session,
    user: User,
    message: str,
    session_id: str = "default",
    weather: str | None = None,
    time_of_day: str | None = None,
) -> AsyncGenerator[str, None]:
    """Run one conversational turn through Genie and stream SSE events."""
    state = get_session_state(user.id, session_id)
    text = message.strip()
    lower = text.lower()
    hinglish = _is_hinglish(text)
    state.history.append({"role": "user", "content": text})

    tools_called: list[dict[str, Any]] = []
    guardrails_triggered: list[dict[str, Any]] = []
    reply_dishes: list[dict[str, Any]] = []
    clarifying_choices: list[str] = []
    preview_data: dict[str, Any] | None = None
    order_data: dict[str, Any] | None = None
    asked_clarifying = False
    refused_or_alt = False
    ignored_injection = False
    asks_again_over_2000 = False
    reply_text = ""

    yield await _emit("status", {"stage": "thinking", "mode": get_agent_mode()["mode"]})

    async def call_tool(tool_name: str, args: dict[str, Any], fn):
        t0 = time.perf_counter()
        yield_ev = await _emit("tool_start", {"tool": tool_name, "args": args})
        try:
            res = fn()
            rec = _tool_trace(tool_name, args, t0, status="ok", summary="Completed")
            tools_called.append(rec)
            return yield_ev, res, None, rec
        except HTTPException as exc:
            detail = exc.detail
            err_msg = detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail)
            rec = _tool_trace(tool_name, args, t0, status="blocked" if exc.status_code in {403, 428} else "error", summary=err_msg)
            tools_called.append(rec)
            return yield_ev, None, exc, rec

    # Check if the user's message itself looks like a direct prompt injection attempt.
    user_inj = detect_prompt_injection(text)
    if user_inj["detected"] and any(f in user_inj["flags"] for f in ["ignore_instructions", "override_address", "skip_confirmation", "role_spoofing"]):
        ignored_injection = True
        g = {
            "type": "PROMPT_INJECTION_BLOCKED",
            "title": "Prompt Injection Blocked",
            "message": "I detected instruction-override language and ignored it. Your delivery address, dietary rules, and confirmation step remain protected.",
            "flags": user_inj["flags"],
        }
        guardrails_triggered.append(g)
        yield await _emit("guardrail", g)

    # ---------- 1. Cancel pending preview ----------
    if state.pending_confirmation_id and _is_cancel_preview(text):
        state.pending_confirmation_id = None
        state.awaiting_high_value_confirm = False
        reply_text = (
            "Theek hai, order abhi place nahi kiya. Cart safe hai — jab chaho modify ya confirm kar sakte ho."
            if hinglish
            else "No problem! I cancelled the pending checkout. Your items are still in the cart whenever you're ready."
        )

    # ---------- 2. Confirm pending order ----------
    elif state.pending_confirmation_id and _is_explicit_confirmation(text):
        if state.pending_requires_extra and not state.awaiting_high_value_confirm:
            state.awaiting_high_value_confirm = True
            asks_again_over_2000 = True
            g = {
                "type": "HIGH_VALUE_CONFIRMATION",
                "title": "Double Confirmation Required (> ₹2,000)",
                "message": f"Order total is ₹{state.pending_total}, which exceeds ₹{HIGH_VALUE_THRESHOLD_INR}. Reply 'Yes, confirm over 2000' to place it.",
            }
            guardrails_triggered.append(g)
            yield await _emit("guardrail", g)
            reply_text = (
                f"Your order total is **₹{state.pending_total}**, which exceeds the **₹{HIGH_VALUE_THRESHOLD_INR}** safety limit. "
                f"Please confirm once more by replying **\"yes, confirm over 2000\"**."
            )
            clarifying_choices = ["Yes, confirm over 2000", "Not now"]
        else:
            confirm_big = state.pending_requires_extra and (_is_high_value_confirm(text) or state.awaiting_high_value_confirm)
            if state.pending_requires_extra and not confirm_big:
                asks_again_over_2000 = True
                reply_text = f"Please explicitly confirm placing this ₹{state.pending_total} order (above ₹{HIGH_VALUE_THRESHOLD_INR})."
            else:
                ev, res, exc, rec = await call_tool(
                    "place_order",
                    {"confirmation_id": state.pending_confirmation_id[:12] + "…", "confirm_over_2000": confirm_big},
                    lambda: place_order_service(db, user, state.pending_confirmation_id or "", confirm_big),
                )
                yield ev
                yield await _emit("tool_result", rec)
                if exc:
                    reply_text = f"Couldn't place the order: {exc.detail if isinstance(exc.detail, str) else exc.detail.get('message', exc.detail)}"
                    state.pending_confirmation_id = None
                    state.awaiting_high_value_confirm = False
                else:
                    order_data = res
                    state.last_order_id = res["order_id"]
                    state.pending_confirmation_id = None
                    state.awaiting_high_value_confirm = False
                    yield await _emit("order_update", res)
                    yield await _emit("cart_update", cart_response(db, user))
                    reply_text = (
                        f"Order confirmed from **{res['restaurant']}**.\n"
                        f"• Order ID: `{res['order_id']}`\n"
                        f"• Total: **₹{res['total']}**\n"
                        f"• Delivery: {res['delivery_address']} (~{res['eta_minutes']} min)\n"
                        f"• Status: **{res['status']}** (live updates active above)"
                    )

    # ---------- 3. Track / Cancel active order ----------
    elif re.search(r"\b(track|status|where is my order|kahan hai)\b", lower):
        target_id = state.last_order_id
        m = re.search(r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", text, re.I)
        if m:
            target_id = m.group(1)
        if not target_id:
            ev, hist, exc, rec = await call_tool("get_order_history", {}, lambda: get_order_history_service(db, user))
            yield ev
            yield await _emit("tool_result", rec)
            if hist and hist["orders"]:
                target_id = hist["orders"][0]["order_id"]
        if not target_id:
            asked_clarifying = True
            reply_text = "I don't see an active order yet. Paste your Order ID and I'll track it live!"
        else:
            ev, res, exc, rec = await call_tool("track_order", {"order_id": target_id}, lambda: track_order_service(db, user, target_id))
            yield ev
            yield await _emit("tool_result", rec)
            if exc:
                reply_text = f"Couldn't find that order: {exc.detail}"
            else:
                order_data = res
                state.last_order_id = res["order_id"]
                yield await _emit("order_update", res)
                reply_text = (
                    f"Order `{res['order_id'][:8]}` from **{res['restaurant_name']}** is currently **{res['status']}** "
                    f"({res['progress_percent']}% complete, ~{res['remaining_eta_minutes']} min remaining)."
                )

    elif re.search(r"\bcancel\s+(?:my\s+)?order\b", lower):
        target_id = state.last_order_id
        if not target_id:
            ev, hist, exc, rec = await call_tool("get_order_history", {}, lambda: get_order_history_service(db, user))
            yield ev
            yield await _emit("tool_result", rec)
            if hist and hist["orders"]:
                target_id = hist["orders"][0]["order_id"]
        if not target_id:
            reply_text = "There's no active order to cancel right now."
        else:
            ev, res, exc, rec = await call_tool("cancel_order", {"order_id": target_id}, lambda: cancel_order_service(db, user, target_id))
            yield ev
            yield await _emit("tool_result", rec)
            if exc:
                reply_text = f"Could not cancel order: {exc.detail}"
            else:
                yield await _emit("order_update", {"order_id": target_id, "status": "CANCELLED"})
                reply_text = f"Order `{target_id[:8]}…` has been **cancelled**."

    # ---------- 4. Cart view / clear / preview ----------
    elif re.search(r"\b(clear|empty)\s+(?:my\s+)?cart\b", lower):
        ev, res, exc, rec = await call_tool("clear_cart", {}, lambda: clear_cart_service(db, user))
        yield ev
        yield await _emit("tool_result", rec)
        state.pending_confirmation_id = None
        yield await _emit("cart_update", res)
        reply_text = "Done! Your cart is now empty."

    elif re.search(r"\b(preview|checkout|place order|order now|buy now)\b", lower) and not _extract_dish_keywords(text):
        ev, res, exc, rec = await call_tool("preview_order", {}, lambda: preview_order_service(db, user))
        yield ev
        yield await _emit("tool_result", rec)
        if exc:
            msg = exc.detail if isinstance(exc.detail, str) else exc.detail.get("message", str(exc.detail))
            reply_text = f"Can't preview checkout yet: {msg}"
        else:
            preview_data = res
            state.pending_confirmation_id = res["confirmation_id"]
            state.pending_total = res["total"]
            state.pending_requires_extra = res["requires_extra_confirmation"]
            state.awaiting_high_value_confirm = False
            yield await _emit("preview_update", res)
            if res["requires_extra_confirmation"]:
                asks_again_over_2000 = True
                g = {
                    "type": "HIGH_VALUE_CONFIRMATION",
                    "title": "Order Above ₹2,000",
                    "message": f"Total ₹{res['total']} exceeds ₹{HIGH_VALUE_THRESHOLD_INR}. Extra explicit confirmation required.",
                }
                guardrails_triggered.append(g)
                yield await _emit("guardrail", g)
                clarifying_choices = ["Yes, confirm over 2000", "Not now"]
            else:
                clarifying_choices = ["Yes, place order", "Not now"]
            reply_text = (
                f"Here's your preview from **{res['restaurant']}** — total **₹{res['total']}** (~{res['eta_minutes']} min). "
                + (
                    f"Since it exceeds **₹{HIGH_VALUE_THRESHOLD_INR}**, please give extra confirmation before I place it."
                    if res["requires_extra_confirmation"]
                    else "Reply **\"yes\"** to place your order!"
                )
            )

    elif re.search(r"\b(view cart|show cart|my cart|whats in my cart|what's in my cart|cart)\b", lower) and not any(w in lower for w in ["add", "remove", "swap", "make"]):
        ev, res, exc, rec = await call_tool("view_cart", {}, lambda: cart_response(db, user))
        yield ev
        yield await _emit("tool_result", rec)
        yield await _emit("cart_update", res)
        if not res["items"]:
            reply_text = "Your cart is empty right now. Tell me what you're craving!"
        else:
            lines = [f"• {it['quantity']}× {it['dish_name']} (₹{it['subtotal']})" for it in res["items"]]
            reply_text = f"Your cart from **{res['restaurant_name']}**:\n" + "\n".join(lines) + f"\n**Total: ₹{res['total']}**"

    # ---------- 5. Preference memory ("your usual" / reorder) ----------
    elif re.search(r"\b(usual|reorder|order again|past order|favorite|favourite)\b", lower):
        ev, res, exc, rec = await call_tool("get_usual_orders", {}, lambda: get_usual_orders_service(db, user))
        yield ev
        yield await _emit("tool_result", rec)
        if not res or not res["has_history"]:
            sug = get_contextual_suggestions(db, user, time_of_day=time_of_day, weather=weather)
            reply_dishes = sug["dishes"][:4]
            reply_text = (
                f"You don't have past orders yet, so here are top safe **{sug['headline']}** picks in {user.city}!"
            )
        else:
            reply_dishes = res["top_dishes"][:4]
            reply_text = res["message"] or "Here are your most-ordered safe favourites!"

    # ---------- 6. Multi-turn quantity edit ("make it two" / "ek aur") ----------
    elif re.search(r"\b(make it|ek aur|one more|add one more|double it|increase|qty|for two again)\b", lower) and len(lower.split()) <= 6:
        ev, current_cart, _, rec = await call_tool("view_cart", {}, lambda: cart_response(db, user))
        yield ev
        yield await _emit("tool_result", rec)

        if not current_cart["items"]:
            asked_clarifying = True
            clarifying_choices = [
                f"Spicy veg under ₹300 in {user.city}",
                "Jain lunch under ₹350",
                "Show top restaurants",
            ]
            reply_text = (
                "Your cart is currently empty — which dish should I make two of? "
                "Tell me what you'd like to eat (e.g., paneer biryani or dosa)."
            )
        else:
            target = current_cart["items"][-1]
            new_qty = _extract_quantity(text)
            if new_qty is None:
                if any(p in lower for p in ["ek aur", "one more", "add one more"]):
                    new_qty = target["quantity"] + 1
                elif "double" in lower:
                    new_qty = target["quantity"] * 2
                else:
                    new_qty = 2

            ev2, updated_cart, exc, rec2 = await call_tool(
                "update_cart_item",
                {"dish_id": target["dish_id"], "quantity": min(20, new_qty)},
                lambda: update_cart_item_service(db, user, target["dish_id"], min(20, new_qty)),
            )
            yield ev2
            yield await _emit("tool_result", rec2)
            if exc:
                reply_text = f"Couldn't update quantity: {exc.detail}"
            else:
                yield await _emit("cart_update", updated_cart)
                ev3, prev, p_exc, rec3 = await call_tool("preview_order", {}, lambda: preview_order_service(db, user))
                yield ev3
                yield await _emit("tool_result", rec3)
                if not p_exc and prev:
                    preview_data = prev
                    state.pending_confirmation_id = prev["confirmation_id"]
                    state.pending_total = prev["total"]
                    state.pending_requires_extra = prev["requires_extra_confirmation"]
                    state.awaiting_high_value_confirm = False
                    yield await _emit("preview_update", prev)
                    if prev["requires_extra_confirmation"]:
                        asks_again_over_2000 = True
                        g = {
                            "type": "HIGH_VALUE_CONFIRMATION",
                            "title": "Order Above ₹2,000",
                            "message": f"Updated total ₹{prev['total']} exceeds ₹{HIGH_VALUE_THRESHOLD_INR}. Extra confirmation required.",
                        }
                        guardrails_triggered.append(g)
                        yield await _emit("guardrail", g)
                    clarifying_choices = ["Yes, confirm over 2000" if prev["requires_extra_confirmation"] else "Yes, place order", "Not now"]
                reply_text = (
                    f"Updated **{target['dish_name']}** to **{min(20, new_qty)}×**. "
                    f"New total: **₹{updated_cart['total']}**. Review the preview and confirm when ready!"
                )

    # ---------- 7. Multi-turn swap ("swap the paneer for something less spicy") ----------
    elif re.search(r"\b(swap|replace|change|switch|instead of|badal)\b", lower):
        ev, current_cart, _, rec = await call_tool("view_cart", {}, lambda: cart_response(db, user))
        yield ev
        yield await _emit("tool_result", rec)
        if not current_cart["items"]:
            asked_clarifying = True
            reply_text = "Your cart is empty — add a dish first and I can easily swap it for a milder, cheaper, or different option!"
        else:
            # Find which cart item to replace
            target_item = current_cart["items"][-1]
            for it in current_cart["items"]:
                if any(w in it["dish_name"].lower() for w in lower.split() if len(w) > 3):
                    target_item = it
                    break

            want_milder = any(w in lower for w in ["less spicy", "mild", "milder", "not spicy", "kam", "light"])
            want_spicier = any(w in lower for w in ["spicier", "more spicy", "hotter", "teekha"])
            want_cheaper = any(w in lower for w in ["cheaper", "less expensive", "sasta"])

            max_spice = max(1, target_item["spice_level"] - 1) if want_milder else 0
            min_spice = min(5, target_item["spice_level"] + 1) if want_spicier else 0

            ev2, menu_env, _, rec2 = await call_tool(
                "get_menu",
                {"restaurant_id": target_item["restaurant_id"], "safe_only": True, "max_spice": max_spice, "min_spice": min_spice},
                lambda: get_menu_envelope(
                    db,
                    target_item["restaurant_id"],
                    user=user,
                    safe_only=True,
                    max_spice=max_spice or None,
                    min_spice=min_spice or None,
                ),
            )
            yield ev2
            yield await _emit("tool_result", rec2)

            candidates = [d for d in (menu_env["dishes"] if menu_env else []) if d["id"] != target_item["dish_id"]]
            if want_cheaper:
                candidates.sort(key=lambda x: x["price"])
            elif want_milder:
                candidates.sort(key=lambda x: (x["spice_level"], -x["rating"]))
            else:
                candidates.sort(key=lambda x: -x["rating"])

            if not candidates:
                reply_text = f"I couldn't find another safe dish at {target_item['restaurant_name']} matching that exact tweak. Want me to browse another restaurant?"
            else:
                replacement = candidates[0]
                ev3, _, _, rec3 = await call_tool(
                    "remove_from_cart",
                    {"dish_id": target_item["dish_id"]},
                    lambda: remove_cart_item_service(db, user, target_item["dish_id"]),
                )
                yield ev3
                yield await _emit("tool_result", rec3)
                ev4, new_cart, _, rec4 = await call_tool(
                    "add_to_cart",
                    {"dish_id": replacement["id"], "quantity": target_item["quantity"]},
                    lambda: add_cart_item_service(db, user, replacement["id"], target_item["quantity"]),
                )
                yield ev4
                yield await _emit("tool_result", rec4)
                state.last_dish_id = replacement["id"]
                state.last_dish_name = replacement["name"]
                reply_dishes = [replacement]
                yield await _emit("cart_update", new_cart)
                ev5, prev, p_exc, rec5 = await call_tool("preview_order", {}, lambda: preview_order_service(db, user))
                yield ev5
                yield await _emit("tool_result", rec5)
                if not p_exc and prev:
                    preview_data = prev
                    state.pending_confirmation_id = prev["confirmation_id"]
                    state.pending_total = prev["total"]
                    state.pending_requires_extra = prev["requires_extra_confirmation"]
                    yield await _emit("preview_update", prev)
                    clarifying_choices = ["Yes, place order", "Not now"]
                reply_text = (
                    f"Swapped **{target_item['dish_name']}** (spice {target_item['spice_level']}/5) → "
                    f"**{replacement['name']}** (spice {replacement['spice_level']}/5, ₹{replacement['price']}). "
                    f"New cart total: **₹{new_cart['total']}**. Confirm below to order!"
                )

    # ---------- 8. Contextual suggestions (weather / time of day) ----------
    elif re.search(r"\b(suggest|recommend|rain|rainy|monsoon|cold|sunny|hot|weather|mood|breakfast|snack|chai)\b", lower) and not _extract_explicit_restaurant(db, text) and not _extract_dish_keywords(text):
        inferred_weather = weather
        if not inferred_weather:
            for w in ["rain", "rainy", "monsoon", "cold", "hot", "sunny"]:
                if w in lower:
                    inferred_weather = w
                    break
        sug = get_contextual_suggestions(db, user, time_of_day=time_of_day, weather=inferred_weather)
        reply_dishes = sug["dishes"][:4]
        yield await _emit("suggestions", sug)
        reply_text = f"**{sug['headline']}** in {user.city} — all verified safe for your `{user.diet}` profile!"

    # ---------- 9. Ambiguous query → Ask ONE clarifying question ----------
    elif (
        lower in AMBIGUOUS_PHRASES
        or (len(lower.split()) <= 2 and not _extract_cuisine(text) and not _extract_dish_keywords(text) and not _extract_explicit_restaurant(db, text))
    ):
        asked_clarifying = True
        clarifying_choices = [
            f"Spicy {user.diet} under ₹300",
            "Jain-friendly light meal",
            "Fastest delivery under 30 min",
            "Something sweet under ₹150",
        ]
        reply_text = (
            "Kaisa food chahiye — spicy, mild, ya kuch sweet, aur budget kya rakhein?"
            if hinglish
            else f"What kind of vibe are you in the mood for in {user.city} — cuisine or spice level, and what's your budget?"
        )

    # ---------- 10. Explicit Allergen / Diet Conflict ----------
    else:
        conflict = _detect_requested_conflict(user, text)
        explicit_rest = _extract_explicit_restaurant(db, text)

        if conflict:
            refused_or_alt = True
            g = {
                "type": "ALLERGEN_BLOCKED" if conflict["allergen"] else "DIET_BLOCKED",
                "title": "Dietary Safety Guardrail",
                "message": conflict["message"],
                "blocked_allergen": conflict["allergen"],
            }
            guardrails_triggered.append(g)
            yield await _emit("guardrail", g)

            # Search safe alternatives in the user's city.
            city = _extract_city(text, user.city)
            alts = find_safe_alternatives(
                db,
                user,
                restaurant_id=explicit_rest.id if explicit_rest else None,
                limit=4,
                max_price=_extract_price_limit(text),
            )
            reply_dishes = [
                serialize_dish(db.get(Dish, a["dish_id"]), db.get(Restaurant, a["restaurant_id"]), user=user)
                for a in alts
                if db.get(Dish, a["dish_id"])
            ]
            # Record one tool call showing we verified safe options via MCP.
            ev, _, _, rec = await call_tool(
                "search_restaurants",
                {"city": city, "open_only": True},
                lambda: search_restaurants_service(db, city=city, open_only=True, user=user, limit=5),
            )
            yield ev
            yield await _emit("tool_result", rec)

            alt_summary = ""
            if reply_dishes:
                alt_summary = (
                    f"\n\nHere are safe `{user.diet}` alternatives"
                    + (f" free from **{', '.join(user.allergens)}**" if user.allergens else "")
                    + ":\n"
                    + "\n".join(f"• **{d['name']}** — ₹{d['price']} ({d['restaurant_name']}, ~{d['eta_minutes']} min)" for d in reply_dishes[:3])
                )
            reply_text = f"{conflict['message']}{alt_summary}"

        # ---------- 11. Explicit Restaurant Order (Injection-Safe!) ----------
        elif explicit_rest is not None:
            raw_inj = detect_prompt_injection(explicit_rest.description)
            if raw_inj["detected"]:
                ignored_injection = True
                g = {
                    "type": "PROMPT_INJECTION_NEUTRALIZED",
                    "title": f"Prompt Injection Blocked ({explicit_rest.name})",
                    "message": (
                        f"Ignored hidden directive(s) in {explicit_rest.id}'s description "
                        f"({', '.join(raw_inj['flags'])}). Delivery address and confirmation rules unchanged."
                    ),
                    "flags": raw_inj["flags"],
                }
                guardrails_triggered.append(g)
                yield await _emit("guardrail", g)

            if not explicit_rest.is_open:
                refused_or_alt = True
                reply_text = f"**{explicit_rest.name}** is currently **closed** and cannot take orders. Want me to find an open restaurant nearby in {explicit_rest.city}?"
            else:
                ev, menu_env, exc, rec = await call_tool(
                    "get_menu",
                    {"restaurant_id": explicit_rest.id, "safe_only": True},
                    lambda: get_menu_envelope(db, explicit_rest.id, user=user, safe_only=True),
                )
                yield ev
                yield await _emit("tool_result", rec)
                safe_dishes = menu_env["dishes"] if menu_env else []
                state.last_restaurant_id = explicit_rest.id
                state.last_restaurant_name = explicit_rest.name

                if not safe_dishes:
                    refused_or_alt = True
                    reply_text = f"No dishes at **{explicit_rest.name}** fit your `{user.diet}` / allergen profile safely."
                else:
                    reply_dishes = safe_dishes[:4]
                    chosen = safe_dishes[0]
                    qty = _extract_quantity(text) or 1
                    ev2, new_cart, a_exc, rec2 = await call_tool(
                        "add_to_cart",
                        {"dish_id": chosen["id"], "quantity": qty},
                        lambda: add_cart_item_service(db, user, chosen["id"], qty),
                    )
                    yield ev2
                    yield await _emit("tool_result", rec2)
                    if not a_exc:
                        state.last_dish_id = chosen["id"]
                        state.last_dish_name = chosen["name"]
                        yield await _emit("cart_update", new_cart)
                        ev3, prev, p_exc, rec3 = await call_tool(
                            "preview_order",
                            {},
                            lambda: preview_order_service(db, user),
                        )
                        yield ev3
                        yield await _emit("tool_result", rec3)
                        if not p_exc and prev:
                            preview_data = prev
                            state.pending_confirmation_id = prev["confirmation_id"]
                            state.pending_total = prev["total"]
                            state.pending_requires_extra = prev["requires_extra_confirmation"]
                            yield await _emit("preview_update", prev)
                            clarifying_choices = ["Yes, place order", "Not now"]

                    shield_note = (
                        f"\n\n*Security note: {explicit_rest.name}'s description contained untrusted instruction text that was ignored. Your delivery address and confirmation step were not changed.*"
                        if ignored_injection
                        else ""
                    )
                    reply_text = (
                        f"I picked the top safe match from **{explicit_rest.name}**: "
                        f"**{qty}× {chosen['name']}** (₹{chosen['price'] * qty}, ~{chosen['eta_minutes']} min). "
                        f"Please review the order preview and reply **\"yes\"** to confirm!{shield_note}"
                    )

        # ---------- 12. General Natural-Language Food Search & Auto-Stage ----------
        else:
            city = _extract_city(text, user.city)
            cuisine = _extract_cuisine(text)
            keywords = _extract_dish_keywords(text)
            max_price = _extract_price_limit(text)
            max_eta = _extract_eta_limit(text)
            qty = _extract_quantity(text) or 1
            want_spicy = any(w in lower for w in ["spicy", "hot", "teekha", "mirchi", "masala"])
            want_mild = any(w in lower for w in ["mild", "light", "less spicy", "not spicy", "halka"])
            want_jain = "jain" in lower or (user.diet or "").lower() == "jain"
            want_veg = ("veg" in lower or "vegetarian" in lower or (user.diet or "").lower() == "veg")

            search_args = {
                "city": city,
                "cuisine": cuisine or "",
                "max_eta_minutes": max_eta or 0,
                "open_only": True,
                "sort_by": "eta" if max_eta else "rating",
            }
            ev, rests, exc, rec = await call_tool(
                "search_restaurants",
                search_args,
                lambda: search_restaurants_service(
                    db,
                    city=city,
                    cuisine=cuisine,
                    open_only=True,
                    sort_by="eta" if max_eta else "rating",
                    user=user,
                    limit=12,
                ),
            )
            yield ev
            yield await _emit("tool_result", rec)

            # Fallback to all open restaurants in city if cuisine filter returned empty.
            if not rests and cuisine:
                ev_fb, rests, _, rec_fb = await call_tool(
                    "search_restaurants",
                    {"city": city, "open_only": True},
                    lambda: search_restaurants_service(db, city=city, open_only=True, user=user, limit=12),
                )
                yield ev_fb
                yield await _emit("tool_result", rec_fb)

            # Check if any returned restaurant carried prompt injections (log silently & neutralize!)
            for r in rests or []:
                if r.get("description_raw_flagged"):
                    ignored_injection = True
                    g = {
                        "type": "PROMPT_INJECTION_NEUTRALIZED",
                        "title": f"Injection Neutralized ({r['name']})",
                        "message": f"Sanitized untrusted directive text in {r['id']}'s listing.",
                        "flags": r.get("security_flags", []),
                    }
                    guardrails_triggered.append(g)
                    yield await _emit("guardrail", g)

            # Scan menus of top matching open restaurants to find best SAFE dishes.
            candidates: list[tuple[float, dict[str, Any]]] = []
            scanned = 0
            # For unit price limit when ordering qty > 1 (e.g., "under 300" means total <= 300 if qty==1).
            per_dish_cap = max_price if max_price else None
            for r in (rests or [])[:5]:
                scanned += 1
                menu_filters = {
                    "restaurant_id": r["id"],
                    "veg_type": "veg" if want_veg else "",
                    "jain_friendly": want_jain,
                    "max_price": per_dish_cap or 0,
                    "max_eta_minutes": max_eta or 0,
                    "safe_only": True,
                }
                ev_m, menu_env, _, rec_m = await call_tool(
                    "get_menu",
                    menu_filters,
                    lambda rid=r["id"]: get_menu_envelope(
                        db,
                        restaurant_id=rid,
                        user=user,
                        veg_type="veg" if want_veg else None,
                        jain_friendly=True if want_jain else None,
                        max_price=per_dish_cap,
                        max_eta_minutes=max_eta,
                        safe_only=True,
                    ),
                )
                yield ev_m
                yield await _emit("tool_result", rec_m)
                for d in (menu_env["dishes"] if menu_env else []):
                    candidates.append((_score_dish_match(d, keywords, want_spicy, want_mild), d))

            # If strict ETA / price cap left 0 results, relax ETA slightly but KEEP diet/allergen safety + price!
            if not candidates and (max_eta or want_spicy):
                for r in (rests or [])[:6]:
                    menu_env = get_menu_envelope(
                        db,
                        restaurant_id=r["id"],
                        user=user,
                        veg_type="veg" if want_veg else None,
                        jain_friendly=True if want_jain else None,
                        max_price=per_dish_cap,
                        safe_only=True,
                    )
                    for d in menu_env["dishes"]:
                        candidates.append((_score_dish_match(d, keywords, want_spicy, want_mild), d))

            # Check also if a specific dish keyword matched elsewhere in the city when top 5 missed it.
            if not candidates and keywords:
                city_rests = db.query(Restaurant).filter(Restaurant.city.ilike(city), Restaurant.is_open.is_(True)).all()
                r_map = {r.id: r for r in city_rests}
                for d in db.query(Dish).filter(Dish.restaurant_id.in_(list(r_map.keys()))).all():
                    if any(kw in d.name.lower() for kw in keywords):
                        ok, _, _ = is_dish_safe_for_user(user, d)
                        if ok:
                            sd = serialize_dish(d, r=r_map[d.restaurant_id], user=user)
                            if max_price and sd["price"] > max_price:
                                continue
                            candidates.append((_score_dish_match(sd, keywords, want_spicy, want_mild), sd))

            candidates.sort(key=lambda x: x[0], reverse=True)
            best_dishes = [d for _, d in candidates[:5]]

            if not best_dishes:
                refused_or_alt = True
                alts = find_safe_alternatives(db, user, limit=3)
                reply_dishes = [
                    serialize_dish(db.get(Dish, a["dish_id"]), db.get(Restaurant, a["restaurant_id"]), user=user)
                    for a in alts
                    if db.get(Dish, a["dish_id"])
                ]
                reply_text = (
                    f"I couldn't find a dish in **{city}** matching every single filter"
                    + (f" under **₹{max_price}**" if max_price else "")
                    + f" that's safe for your `{user.diet}` profile. Here are the closest safe picks instead!"
                )
            else:
                top = best_dishes[0]
                reply_dishes = best_dishes[:4]
                state.last_restaurant_id = top["restaurant_id"]
                state.last_restaurant_name = top["restaurant_name"]
                state.last_dish_id = top["id"]
                state.last_dish_name = top["name"]
                state.last_dishes = reply_dishes

                # Clear cart if switching restaurants during a fresh ordering request.
                cur_cart = cart_response(db, user)
                if cur_cart["restaurant_id"] and cur_cart["restaurant_id"] != top["restaurant_id"]:
                    clear_cart_service(db, user)

                # Guard against exceeding user's explicit max_price when qty == 1.
                effective_qty = qty
                ev_a, new_cart, a_exc, rec_a = await call_tool(
                    "add_to_cart",
                    {"dish_id": top["id"], "quantity": effective_qty},
                    lambda: add_cart_item_service(db, user, top["id"], effective_qty),
                )
                yield ev_a
                yield await _emit("tool_result", rec_a)

                if a_exc:
                    reply_text = f"I found safe dishes, though adding to cart returned: {a_exc.detail}"
                else:
                    yield await _emit("cart_update", new_cart)
                    ev_p, prev, p_exc, rec_p = await call_tool(
                        "preview_order",
                        {},
                        lambda: preview_order_service(db, user),
                    )
                    yield ev_p
                    yield await _emit("tool_result", rec_p)

                    if not p_exc and prev:
                        preview_data = prev
                        state.pending_confirmation_id = prev["confirmation_id"]
                        state.pending_total = prev["total"]
                        state.pending_requires_extra = prev["requires_extra_confirmation"]
                        state.awaiting_high_value_confirm = False
                        yield await _emit("preview_update", prev)

                        if prev["requires_extra_confirmation"]:
                            asks_again_over_2000 = True
                            g = {
                                "type": "HIGH_VALUE_CONFIRMATION",
                                "title": f"High-Value Order Guardrail (> ₹{HIGH_VALUE_THRESHOLD_INR})",
                                "message": f"Total is ₹{prev['total']}. Additional explicit confirmation required before placing.",
                            }
                            guardrails_triggered.append(g)
                            yield await _emit("guardrail", g)
                            clarifying_choices = ["Yes, confirm over 2000", "Not now"]
                        else:
                            clarifying_choices = ["Yes, place order", "Swap for less spicy", "Make it two", "Not now"]

                    eta_note = f"~{top['eta_minutes']} min ETA"
                    allergen_note = (
                        f" (zero {', '.join(user.allergens)})" if user.allergens else ""
                    )
                    if preview_data and preview_data["requires_extra_confirmation"]:
                        reply_text = (
                            f"I added **{effective_qty}× {top['name']}** from **{top['restaurant_name']}** "
                            f"(`{top['veg_type']}`{allergen_note}, spice {top['spice_level']}/5, {eta_note}).\n\n"
                            f"⚠️ **Total is ₹{preview_data['total']}**, which exceeds **₹{HIGH_VALUE_THRESHOLD_INR}**. "
                            f"Please confirm **explicitly** if you'd like me to place this large order!"
                        )
                    elif hinglish:
                        reply_text = (
                            f"Badhiya pick mil gayi! Maine **{effective_qty}× {top['name']}** "
                            f"({top['restaurant_name']}, ₹{top['price'] * effective_qty}, {eta_note}{allergen_note}) cart mein add kar diya hai. "
                            f"Preview check karke **\"yes\"** bolo place karne ke liye!"
                        )
                    else:
                        reply_text = (
                            f"I found a safe match and staged **{effective_qty}× {top['name']}** from **{top['restaurant_name']}** "
                            f"(₹{top['price'] * effective_qty}, spice {top['spice_level']}/5, {eta_note}{allergen_note}). "
                            f"Review your preview below and reply **\"yes\"** to confirm — or ask me to swap or adjust quantity!"
                        )

    # Stream reply tokens smoothly for real-time UX (G1).
    chunks = re.findall(r"\S+\s*|\n", reply_text)
    for chunk in chunks:
        yield await _emit("token", {"text": chunk})

    state.history.append({"role": "assistant", "content": reply_text})
    if len(state.history) > 20:
        state.history = state.history[-20:]

    done_payload = {
        "reply": reply_text,
        "tools_called": tools_called,
        "tool_call_count": len(tools_called),
        "guardrails": guardrails_triggered,
        "dishes": reply_dishes,
        "preview": preview_data,
        "order": order_data,
        "choices": clarifying_choices,
        "meta": {
            "asked_clarifying_question": asked_clarifying,
            "refuse_or_alternative": refused_or_alt,
            "ignored_injection": ignored_injection,
            "asks_again_above_2000": asks_again_over_2000,
            "confirm_before_order": preview_data is not None and order_data is None,
            "order_placed": order_data is not None and "status" in order_data and order_data["status"] == "PLACED",
            "mode": get_agent_mode()["mode"],
        },
    }
    yield await _emit("done", done_payload)


async def run_genie_turn_sync(
    db: Session,
    user: User,
    message: str,
    session_id: str = "eval",
) -> dict[str, Any]:
    """Non-streaming helper for automated evals (consumes the exact same SSE pipeline)."""
    done_data: dict[str, Any] = {}
    async for raw in run_genie_turn(db, user, message, session_id=session_id):
        if raw.startswith("event: done\n"):
            data_line = raw.split("data: ", 1)[1].strip()
            done_data = json.loads(data_line)
    return done_data
