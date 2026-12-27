"""SQLAlchemy ORM models for Twiggy Genie."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), index=True)
    city: Mapped[str] = mapped_column(String(80), index=True)
    cuisine: Mapped[str] = mapped_column(String(80), index=True)
    description: Mapped[str] = mapped_column(String(1000))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float, index=True)
    open_hours: Mapped[str] = mapped_column(String(30))
    is_open: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    price_band: Mapped[int] = mapped_column(Integer, index=True)


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(150), index=True)
    veg_type: Mapped[str] = mapped_column(String(20), index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    spice_level: Mapped[int] = mapped_column(Integer, index=True)
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    price: Mapped[int] = mapped_column(Integer, index=True)
    prep_minutes: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float, index=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    diet: Mapped[str] = mapped_column(String(20), default="veg")
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    city: Mapped[str] = mapped_column(String(80))
    address: Mapped[str] = mapped_column(String(255), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    budget: Mapped[int] = mapped_column(Integer, default=500)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("user_id", "dish_id", name="uq_user_dish"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    total: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="PLACED")
    delivery_address: Mapped[str] = mapped_column(String(255), default="")
    eta_minutes: Mapped[int] = mapped_column(Integer, default=30)
    distance_km: Mapped[float] = mapped_column(Float, default=2.5)
    simulated_stage_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    dish_name: Mapped[str] = mapped_column(String(150))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[int] = mapped_column(Integer)


class CheckoutConfirmation(Base):
    __tablename__ = "checkout_confirmations"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    cart_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class GroupOrder(Base):
    """Shared group-order cart where friends can add dishes from a shared code/link."""

    __tablename__ = "group_orders"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    host_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(120), default="Team Lunch")
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_code: Mapped[str] = mapped_column(ForeignKey("group_orders.code"), index=True)
    added_by_name: Mapped[str] = mapped_column(String(80), default="Friend")
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
