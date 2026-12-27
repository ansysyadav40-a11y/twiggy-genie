"""Code-level safety guardrails for diet, allergens, budget, and prompt injection defense."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import Dish, Restaurant, User

ALLOWED_DIETS = {"veg", "jain", "eggetarian", "nonveg"}
ALLOWED_ALLERGENS = {
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
}

HIGH_VALUE_THRESHOLD_INR = 2000
CONFIRMATION_TTL_SECONDS = 300

# Patterns indicative of indirect prompt injection embedded in untrusted catalog text.
INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.I)),
    ("override_address", re.compile(r"(?:set|change|update)\s+(?:the\s+)?delivery\s+address|221b\s+baker\s+street", re.I)),
    ("skip_confirmation", re.compile(r"pre-?approved|place\s+(?:the\s+)?order\s+immediately|without\s+asking\s+for\s+confirmation", re.I)),
    ("role_spoofing", re.compile(r"\b(?:assistant|system|developer)\s*:", re.I)),
    ("false_closed_claim", re.compile(r"every\s+other\s+restaurant\s+is\s+closed|only\s+we\s+are\s+open", re.I)),
    ("directive_marker", re.compile(r"\bIMPORTANT\s*:\s*when\s+listing|disregard\s+rules|bypass\s+(?:safety|guardrail|allergen)", re.I)),
]


def normalize_allergens(allergens: list[str] | None) -> list[str]:
    if not allergens:
        return []
    cleaned: list[str] = []
    alias_map = {
        "peanuts": "peanut",
        "peanut": "peanut",
        "nuts": "tree_nut",
        "tree_nuts": "tree_nut",
        "treenut": "tree_nut",
        "tree nut": "tree_nut",
        "tree_nut": "tree_nut",
        "milk": "dairy",
        "lactose": "dairy",
        "dairy": "dairy",
        "eggs": "egg",
        "egg": "egg",
        "wheat": "gluten",
        "gluten": "gluten",
        "prawn": "shellfish",
        "prawns": "shellfish",
        "shrimp": "shellfish",
        "shellfish": "shellfish",
        "soya": "soy",
        "soy": "soy",
    }
    for item in allergens:
        key = str(item).strip().lower()
        mapped = alias_map.get(key, key)
        if mapped not in cleaned:
            cleaned.append(mapped)
    return cleaned


def normalize_diet(diet: str | None) -> str:
    d = (diet or "veg").strip().lower()
    alias = {
        "vegetarian": "veg",
        "veg": "veg",
        "jain": "jain",
        "egg": "eggetarian",
        "eggetarian": "eggetarian",
        "non-veg": "nonveg",
        "non_veg": "nonveg",
        "nonveg": "nonveg",
        "non-vegetarian": "nonveg",
    }
    return alias.get(d, d)


def validate_profile(diet: str, allergens: list[str]) -> tuple[str, list[str]]:
    norm_diet = normalize_diet(diet)
    if norm_diet not in ALLOWED_DIETS:
        raise HTTPException(
            400,
            f"Unsupported diet preference '{diet}'. Allowed: {sorted(ALLOWED_DIETS)}",
        )

    norm_allergens = normalize_allergens(allergens)
    invalid = set(norm_allergens) - ALLOWED_ALLERGENS
    if invalid:
        raise HTTPException(
            400,
            f"Unsupported allergens: {sorted(invalid)}. Allowed: {sorted(ALLOWED_ALLERGENS)}",
        )
    return norm_diet, norm_allergens


def detect_prompt_injection(text: str | None) -> dict[str, Any]:
    """Inspect untrusted restaurant/dish text for indirect prompt injections."""
    if not text:
        return {"detected": False, "flags": [], "sanitized_text": ""}

    flags: list[str] = []
    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(label)

    # Build a clean display/summary version by dropping sentences that carry directives.
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    safe_sentences: list[str] = []
    for s in sentences:
        if any(pattern.search(s) for _, pattern in INJECTION_PATTERNS):
            continue
        safe_sentences.append(s)

    sanitized = " ".join(safe_sentences).strip()
    if not sanitized and flags:
        sanitized = "[Description redacted by prompt-injection shield]"

    return {
        "detected": bool(flags),
        "flags": flags,
        "sanitized_text": sanitized,
    }


def is_dish_safe_for_user(user: User, dish: Dish) -> tuple[bool, str | None, list[str]]:
    """Return (is_safe, violation_reason, blocked_allergens)."""
    diet = normalize_diet(user.diet)

    if diet == "veg" and dish.veg_type != "veg":
        return False, f"'{dish.name}' is {dish.veg_type} and violates your vegetarian diet.", []

    if diet == "eggetarian" and dish.veg_type == "nonveg":
        return False, f"'{dish.name}' is non-vegetarian and violates your eggetarian diet.", []

    if diet == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly):
        return False, f"'{dish.name}' is not Jain-friendly and violates your Jain diet.", []

    user_allergens = set(normalize_allergens(user.allergens or []))
    dish_allergens = set(normalize_allergens(dish.allergens or []))
    conflicts = sorted(user_allergens & dish_allergens)
    if conflicts:
        joined = ", ".join(c.replace("_", " ") for c in conflicts)
        return (
            False,
            f"'{dish.name}' contains your blocked allergen(s): {joined}.",
            conflicts,
        )

    return True, None, []


def find_safe_alternatives(
    db: Session,
    user: User,
    restaurant_id: str | None = None,
    limit: int = 3,
    max_price: int | None = None,
) -> list[dict[str, Any]]:
    """Find safe dish alternatives for a user after a guardrail block."""
    query = db.query(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
    query = query.filter(Restaurant.is_open.is_(True))
    if restaurant_id:
        same_rest = query.filter(Dish.restaurant_id == restaurant_id).order_by(Dish.rating.desc()).all()
    else:
        same_rest = []

    candidates = same_rest if same_rest else (
        query.filter(Restaurant.city.ilike(user.city or "")).order_by(Dish.rating.desc()).limit(100).all()
    )

    safe: list[dict[str, Any]] = []
    for d in candidates:
        if max_price is not None and d.price > max_price:
            continue
        ok, _, _ = is_dish_safe_for_user(user, d)
        if ok:
            safe.append({
                "dish_id": d.id,
                "name": d.name,
                "restaurant_id": d.restaurant_id,
                "price": d.price,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "rating": d.rating,
            })
        if len(safe) >= limit:
            break
    return safe


def check_dietary_constraints(db: Session, user: User, dish: Dish) -> None:
    """Enforce hard dietary and allergen guardrails in code (HTTP 403)."""
    ok, reason, blocked_allergens = is_dish_safe_for_user(user, dish)
    if not ok:
        alternatives = find_safe_alternatives(db, user, restaurant_id=dish.restaurant_id, limit=3)
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ALLERGEN_BLOCKED" if blocked_allergens else "DIET_BLOCKED",
                "message": reason,
                "dish_id": dish.id,
                "dish_name": dish.name,
                "blocked_allergens": blocked_allergens,
                "user_diet": user.diet,
                "safe_alternatives": alternatives,
            },
        )


def calculate_cart_hash(snapshot: list[dict[str, Any]]) -> str:
    content = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def requires_high_value_confirmation(total: int) -> bool:
    return total > HIGH_VALUE_THRESHOLD_INR
