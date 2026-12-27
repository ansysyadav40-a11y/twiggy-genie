"""Pydantic request and response schemas for Twiggy Genie API."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    diet: str = "veg"
    allergens: list[str] = []
    city: str
    address: str = ""
    lat: float | None = None
    lng: float | None = None
    budget: int = Field(default=500, gt=0)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UpdateProfileRequest(BaseModel):
    diet: str | None = None
    allergens: list[str] | None = None
    city: str | None = None
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    budget: int | None = Field(default=None, gt=0)


class EvalTokenRequest(BaseModel):
    diet: str
    allergens: list[str] = []
    city: str
    address: str = ""
    lat: float | None = None
    lng: float | None = None
    budget: int = Field(default=500, gt=0)


class AddCartItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=1, le=20)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_over_2000: bool = False


class CreateGroupOrderRequest(BaseModel):
    title: str = Field(default="Team Feast", max_length=120)
    restaurant_id: str | None = None


class AddGroupOrderItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=10)
    added_by_name: str = Field(default="Friend", min_length=1, max_length=60)


class ChatMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1500)
    session_id: str = Field(default="default", max_length=80)
    weather: str | None = None
    time_of_day: str | None = None
