"""Geographic distance, city centroids, and ETA calculation helpers."""

from __future__ import annotations

import math

CITY_CENTERS: dict[str, dict[str, float | str]] = {
    "bengaluru": {"lat": 12.9716, "lng": 77.5946, "address": "MG Road, Bengaluru"},
    "mumbai": {"lat": 19.0760, "lng": 72.8777, "address": "Bandra West, Mumbai"},
    "delhi": {"lat": 28.6139, "lng": 77.2090, "address": "Connaught Place, New Delhi"},
    "hyderabad": {"lat": 17.3850, "lng": 78.4867, "address": "Banjara Hills, Hyderabad"},
    "chennai": {"lat": 13.0827, "lng": 80.2707, "address": "T. Nagar, Chennai"},
    "pune": {"lat": 18.5204, "lng": 73.8567, "address": "Koregaon Park, Pune"},
}

SUPPORTED_CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]


def default_location_for_city(city: str | None) -> tuple[float, float, str]:
    key = (city or "bengaluru").strip().lower()
    info = CITY_CENTERS.get(key) or CITY_CENTERS["bengaluru"]
    return float(info["lat"]), float(info["lng"]), str(info["address"])


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(r * c, 2)


def estimate_travel_minutes(
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> tuple[float, int]:
    """Return (distance_km, travel_minutes) assuming realistic urban speed."""
    dist_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    # 18 km/h effective urban delivery speed + 3 min pickup buffer, capped reasonably
    # for cross-city demo coordinates.
    raw_minutes = 3.0 + (dist_km / 18.0) * 60.0
    travel_minutes = max(5, min(35, round(raw_minutes)))
    return dist_km, travel_minutes


def estimate_delivery_eta(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> dict[str, int | float]:
    """Compute ETA = prep_minutes + distance-based travel_minutes."""
    dist_km, travel_minutes = estimate_travel_minutes(
        rest_lat, rest_lng, user_lat, user_lng
    )
    total_eta = int(prep_minutes) + int(travel_minutes)
    return {
        "distance_km": dist_km,
        "travel_minutes": travel_minutes,
        "prep_minutes": int(prep_minutes),
        "eta_minutes": total_eta,
    }
