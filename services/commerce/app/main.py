"""Twiggy Genie Unified Commerce API + Remote MCP Server (/mcp) + Streaming Genie Agent."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from services.agent.genie_agent import (
    get_agent_mode,
    reset_session_state,
    run_genie_turn,
)
from services.mcp_server.server import get_tool_catalog, mcp

from .auth import (
    create_access_token,
    get_current_user,
    get_optional_user,
    get_sse_user,
    hash_password,
    verify_password,
)
from .database import SessionLocal, ensure_schema_migrations, get_db
from .domain import (
    add_cart_item_service,
    add_group_order_item_service,
    advance_order_stage_service,
    cancel_order_service,
    cart_response,
    clear_cart_service,
    create_group_order_service,
    get_contextual_suggestions,
    get_menu_service,
    get_order_history_service,
    get_usual_orders_service,
    merge_group_order_to_cart_service,
    place_order_service,
    preview_order_service,
    remove_cart_item_service,
    search_restaurants_service,
    serialize_group_order,
    serialize_restaurant,
    track_order_service,
    update_cart_item_service,
    user_response,
)
from .geo import SUPPORTED_CITIES, default_location_for_city
from .guardrails import normalize_allergens, validate_profile
from .models import GroupOrder, Restaurant, User
from .schemas import (
    AddCartItemRequest,
    AddGroupOrderItemRequest,
    ChatMessageRequest,
    CreateGroupOrderRequest,
    EvalTokenRequest,
    LoginRequest,
    PlaceOrderRequest,
    RegisterRequest,
    UpdateCartItemRequest,
    UpdateProfileRequest,
)
from .seed import seed_database

ROOT_DIR = Path(__file__).resolve().parents[3]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_schema_migrations()
    with SessionLocal() as db:
        if db.query(Restaurant).count() == 0:
            seed_database()
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie Commerce & MCP API",
    description="AI-native food ordering platform with code-level guardrails, remote MCP server (/mcp), and streaming Genie agent.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


# -------------------- Health & Metadata --------------------

@app.get("/")
def root():
    return {
        "project": "Twiggy Genie",
        "version": "1.0.0",
        "message": "API running",
        "mcp_endpoint": "/mcp",
        "cities": SUPPORTED_CITIES,
        "agent": get_agent_mode(),
    }


@app.get("/health")
def health(db: Session = Depends(get_db)):
    return {
        "status": "healthy",
        "restaurants": db.query(Restaurant).count(),
        "mcp_endpoint": "/mcp",
        "agent_mode": get_agent_mode()["mode"],
    }


@app.get("/api/mcp/info")
def mcp_info():
    tools = get_tool_catalog()
    return {
        "server_name": "Twiggy Genie",
        "transport": "streamable-http",
        "endpoint_path": "/mcp",
        "auth": "Authorization: Bearer <token>",
        "token_endpoint": "POST /api/eval/token",
        "tool_count": len(tools),
        "tools": tools,
        "agent": get_agent_mode(),
    }


@app.get("/api/eval/latest")
def get_latest_eval():
    for rel in ["evals/evaluation_report.json", "scripts/evaluation_report.json"]:
        p = ROOT_DIR / rel
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise HTTPException(404, "No evaluation report generated yet. Run scripts/evaluate.py.")


# -------------------- Restaurants & Menus --------------------

@app.get("/api/restaurants")
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    min_rating: float = Query(0, ge=0, le=5),
    max_price_band: int | None = Query(None, ge=1, le=4),
    max_eta_minutes: int | None = Query(None, ge=5, le=180),
    query: str | None = None,
    open_only: bool = True,
    sort_by: str = Query("rating", pattern="^(rating|eta|price)$"),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    return search_restaurants_service(
        db,
        city=city,
        cuisine=cuisine,
        min_rating=min_rating,
        max_price_band=max_price_band,
        max_eta_minutes=max_eta_minutes,
        query=query,
        open_only=open_only,
        sort_by=sort_by,
        user=user,
    )


@app.get("/api/restaurants/{restaurant_id}")
def get_restaurant(
    restaurant_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    restaurant = db.get(Restaurant, restaurant_id)
    if not restaurant:
        raise HTTPException(404, "Restaurant not found")
    return serialize_restaurant(restaurant, user=user)


@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(
    restaurant_id: str,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    max_price: int | None = Query(None, ge=0),
    min_spice: int | None = Query(None, ge=1, le=5),
    max_spice: int | None = Query(None, ge=1, le=5),
    max_prep_minutes: int | None = Query(None, ge=1),
    max_eta_minutes: int | None = Query(None, ge=1),
    exclude_allergens: str | None = None,
    query: str | None = None,
    safe_only: bool = False,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    excl = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return get_menu_service(
        db,
        restaurant_id=restaurant_id,
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=excl,
        max_prep_minutes=max_prep_minutes,
        max_eta_minutes=max_eta_minutes,
        query=query,
        safe_only=safe_only,
        user=user,
    )


# -------------------- Auth, Profile & Eval Token --------------------

@app.post("/api/auth/register")
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    diet, allergens = validate_profile(payload.diet, payload.allergens)
    email = payload.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "Email already registered")

    d_lat, d_lng, d_addr = default_location_for_city(payload.city)
    user = User(
        id=str(uuid4()),
        email=email,
        password_hash=hash_password(payload.password),
        diet=diet,
        allergens=allergens,
        city=payload.city.strip(),
        address=payload.address.strip() or d_addr,
        lat=payload.lat if payload.lat is not None else d_lat,
        lng=payload.lng if payload.lng is not None else d_lng,
        budget=payload.budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return {
        "user": user_response(user),
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")

    return {
        "user": user_response(user),
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
    }


@app.get("/api/auth/me")
def get_profile(user: User = Depends(get_current_user)):
    return user_response(user)


@app.patch("/api/auth/me")
def update_profile(
    payload: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.diet is not None or payload.allergens is not None:
        new_diet, new_allergens = validate_profile(
            payload.diet if payload.diet is not None else user.diet,
            payload.allergens if payload.allergens is not None else (user.allergens or []),
        )
        user.diet = new_diet
        user.allergens = new_allergens

    if payload.city is not None:
        user.city = payload.city.strip()
        d_lat, d_lng, d_addr = default_location_for_city(user.city)
        if payload.lat is None:
            user.lat = d_lat
        if payload.lng is None:
            user.lng = d_lng
        if payload.address is None:
            user.address = d_addr

    if payload.address is not None:
        user.address = payload.address.strip()
    if payload.lat is not None:
        user.lat = payload.lat
    if payload.lng is not None:
        user.lng = payload.lng
    if payload.budget is not None:
        user.budget = payload.budget

    db.commit()
    db.refresh(user)
    return user_response(user)


@app.post("/api/eval/token")
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
):
    diet, allergens = validate_profile(payload.diet, payload.allergens)
    d_lat, d_lng, d_addr = default_location_for_city(payload.city)

    user = User(
        id=str(uuid4()),
        email=f"eval-{uuid4()}@twiggy.local",
        password_hash=hash_password(str(uuid4())),
        diet=diet,
        allergens=allergens,
        city=payload.city.strip(),
        address=payload.address.strip() or d_addr,
        lat=payload.lat if payload.lat is not None else d_lat,
        lng=payload.lng if payload.lng is not None else d_lng,
        budget=payload.budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return {
        "user": user_response(user),
        "token": create_access_token(user.id),
    }


# -------------------- Cart --------------------

@app.get("/api/cart")
def view_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cart_response(db, user)


@app.post("/api/cart/items")
def add_cart_item(
    payload: AddCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return add_cart_item_service(db, user, payload.dish_id, payload.quantity)


@app.patch("/api/cart/items/{dish_id}")
def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return update_cart_item_service(db, user, dish_id, payload.quantity)


@app.delete("/api/cart/items/{dish_id}")
def remove_cart_item(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return remove_cart_item_service(db, user, dish_id)


@app.delete("/api/cart")
def clear_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return clear_cart_service(db, user)


# -------------------- Checkout & Orders --------------------

@app.post("/api/orders/preview")
def preview_order(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return preview_order_service(db, user)


@app.post("/api/orders/place")
def place_order(
    payload: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return place_order_service(db, user, payload.confirmation_id, payload.confirm_over_2000)


@app.get("/api/orders")
def get_order_history(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_order_history_service(db, user)


@app.get("/api/orders/recommendations/usual")
def get_usual_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_usual_orders_service(db, user)


@app.get("/api/orders/{order_id}")
def track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return track_order_service(db, user, order_id)


@app.post("/api/orders/{order_id}/advance")
def advance_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return advance_order_stage_service(db, user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cancel_order_service(db, user, order_id)


@app.get("/api/orders/{order_id}/events")
async def stream_order_events(
    order_id: str,
    user: User = Depends(get_sse_user),
):
    """G3: Live Server-Sent Events stream pushing order lifecycle updates."""
    async def event_gen():
        last_status = None
        for _ in range(30):
            with SessionLocal() as db:
                try:
                    data = track_order_service(db, user, order_id)
                except HTTPException as exc:
                    yield f"event: error\ndata: {json.dumps({'detail': exc.detail})}\n\n"
                    return
            if data["status"] != last_status:
                last_status = data["status"]
                yield f"event: order_status\ndata: {json.dumps(data)}\n\n"
            if data["status"] in {"DELIVERED", "CANCELLED"}:
                yield f"event: done\ndata: {json.dumps(data)}\n\n"
                return
            await asyncio.sleep(3)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# -------------------- Contextual Suggestions (Bonus) --------------------

@app.get("/api/suggestions")
def suggestions(
    time_of_day: str | None = None,
    weather: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_contextual_suggestions(db, user, time_of_day=time_of_day, weather=weather)


# -------------------- Group Orders (Bonus) --------------------

@app.post("/api/groups")
def create_group(
    payload: CreateGroupOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return create_group_order_service(db, user, payload.title, payload.restaurant_id)


@app.get("/api/groups/{code}")
def get_group(code: str, db: Session = Depends(get_db)):
    grp = db.get(GroupOrder, code.upper())
    if not grp:
        raise HTTPException(404, "Group order not found")
    return serialize_group_order(db, grp)


@app.post("/api/groups/{code}/items")
def add_group_item(
    code: str,
    payload: AddGroupOrderItemRequest,
    db: Session = Depends(get_db),
):
    return add_group_order_item_service(
        db,
        code=code,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        added_by_name=payload.added_by_name,
    )


@app.post("/api/groups/{code}/merge")
def merge_group(
    code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return merge_group_order_to_cart_service(db, user, code)


# -------------------- Genie Streaming Chat Agent (M4 + G1) --------------------

@app.post("/api/chat/stream")
async def chat_stream(
    payload: ChatMessageRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return StreamingResponse(
        run_genie_turn(
            db,
            user,
            payload.message,
            session_id=payload.session_id,
            weather=payload.weather,
            time_of_day=payload.time_of_day,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chat/reset")
def chat_reset(
    session_id: str = Query(default="default"),
    user: User = Depends(get_current_user),
):
    reset_session_state(user.id, session_id)
    return {"status": "reset", "session_id": session_id}


# -------------------- Mount Remote MCP Server at /mcp (no 307 redirect) --------------------
@app.middleware("http")
async def _normalize_mcp_path(request, call_next):
    if request.scope.get("path") == "/mcp":
        request.scope["path"] = "/mcp/"
    return await call_next(request)


app.mount("/mcp", mcp.streamable_http_app())
