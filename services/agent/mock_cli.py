import asyncio
import json
import os
import re

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

MCP_URL = "http://127.0.0.1:8001/mcp"

def parse_result(result):
    if result.isError:
        raise RuntimeError("MCP tool failed: " + str(result.content))

    parsed = []

    for item in result.content:
        if hasattr(item, "text"):
            try:
                parsed.append(json.loads(item.text))
            except Exception:
                parsed.append(item.text)

    if len(parsed) == 1:
        return parsed[0]

    flattened = []
    for item in parsed:
        if isinstance(item, list):
            flattened.extend(item)
        else:
            flattened.append(item)

    return flattened


def show(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))

def find_items(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "restaurants", "dishes", "results", "data"):
            if isinstance(data.get(key), list):
                return data[key]
    return []

def get_value(data, *keys, default=None):
    if isinstance(data, dict):
        for key in keys:
            if key in data:
                return data[key]
    return default

async def main():
    token = os.getenv("TWIGGY_TEST_TOKEN")
    if not token:
        print("Missing TWIGGY_TEST_TOKEN. Create an evaluator token first.")
        return

    headers = {"Authorization": f"Bearer {token}"}
    preview = None
    high_value_stage = False

    print("\n======================================")
    print("       TWIGGY GENIE - LOCAL MODE")
    print("======================================")
    print("No OpenAI API calls or credits required.")
    print("Commands: search, menu, add, cart, preview, track, cancel, exit")
    print("You can also type requests like:")
    print("Find vegetarian food in Pune under 300")
    print("Find Jain-friendly food without peanuts\n")

    async with streamablehttp_client(
        MCP_URL, headers=headers
    ) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print(f"Connected successfully: {len(tools.tools)} MCP tools.\n")

            while True:
                try:
                    message = input("You: ").strip()
                    if not message:
                        continue

                    lower = message.lower()

                    if lower in {"exit", "quit"}:
                        print("Twiggy Genie: Goodbye!")
                        break

                    # Checkout confirmation must be a separate message.
                    if lower in {"yes", "yes place it", "confirm", "confirm order"}:
                        if preview is None:
                            print("Twiggy Genie: Please preview your cart first.\n")
                            continue

                        if high_value_stage:
                            result = await session.call_tool(
                                "place_order",
                                {
                                    "confirmation_id": preview["confirmation_id"],
                                    "confirm_over_2000": True
                                }
                            )
                            data = parse_result(result)
                            show(data)
                            preview = None
                            high_value_stage = False
                            print()
                            continue

                        if preview.get("total", 0) > 2000:
                            print("Your order exceeds ₹2,000.")
                            print("Type YES again to provide additional confirmation.")
                            high_value_stage = True
                            continue

                        result = await session.call_tool(
                            "place_order",
                            {
                                "confirmation_id": preview["confirmation_id"],
                                "confirm_over_2000": False
                            }
                        )
                        show(parse_result(result))
                        preview = None
                        print()
                        continue

                    if lower in {"no", "don't place", "do not place", "cancel checkout"}:
                        preview = None
                        high_value_stage = False
                        print("Checkout cancelled. Your cart has not been placed.\n")
                        continue

                    if lower.startswith(("search", "find", "show", "i want", "looking for")):
                        city_match = re.search(
                            r"\b(in|near)\s+(Pune|Mumbai|Delhi|Bengaluru|Chennai|Hyderabad)\b",
                            message, re.I
                        )
                        city = city_match.group(2) if city_match else "Pune"

                        budget_match = re.search(
                            r"(?:under|below|within|less than)\s*₹?\s*(\d+)",
                            message, re.I
                        )
                        budget = int(budget_match.group(1)) if budget_match else 0

                        jain = "jain" in lower
                        veg = jain or "vegetarian" in lower or "veg " in lower

                        print(f"\nSearching restaurants in {city}...")
                        result = await session.call_tool(
                            "search_restaurants",
                            {
                                "city": city,
                                "cuisine": "",
                                "min_rating": 0,
                                "open_only": True
                            }
                        )
                        restaurants_data = parse_result(result)
                        restaurants = find_items(restaurants_data)

                        if not restaurants:
                            show(restaurants_data)
                            print()
                            continue

                        print(f"Found {len(restaurants)} restaurants.")
                        matches = []

                        for restaurant in restaurants[:12]:
                            rid = get_value(restaurant, "id", "restaurant_id")
                            if not rid:
                                continue

                            menu_result = await session.call_tool(
                                "get_menu",
                                {
                                    "restaurant_id": rid,
                                    "veg_type": "veg" if veg else "",
                                    "max_price": budget
                                }
                            )
                            menu_data = parse_result(menu_result)
                            dishes = find_items(menu_data)

                            for dish in dishes:
                                allergens = [
                                    str(x).lower()
                                    for x in get_value(dish, "allergens", default=[])
                                ]
                                if jain and not get_value(dish, "jain_friendly", default=False):
                                    continue
                                if "without peanuts" in lower and "peanut" in allergens:
                                    continue

                                matches.append((restaurant, dish))

                        if not matches:
                            print("No matching dishes found in the restaurants checked.")
                            print("Try a higher budget or a different city.\n")
                            continue

                        print("\nMatching dishes:")
                        for restaurant, dish in matches[:25]:
                            print(
                                f"\nRestaurant: {get_value(restaurant, 'name', default='Unknown')}"
                                f" | ID: {get_value(restaurant, 'id')}"
                            )
                            print(
                                f"Dish: {get_value(dish, 'name', default='Unknown')}"
                                f" | Dish ID: {get_value(dish, 'id')}"
                                f" | Price: ₹{get_value(dish, 'price', default='?')}"
                                f" | Jain: {get_value(dish, 'jain_friendly', default=False)}"
                            )
                            print(f"Allergens: {get_value(dish, 'allergens', default=[])}")
                        print("\nTo add a dish, type: add D0001 1\n")
                        continue

                    if lower.startswith("menu"):
                        parts = message.split()
                        if len(parts) < 2:
                            print("Usage: menu R001\n")
                            continue
                        result = await session.call_tool(
                            "get_menu",
                            {"restaurant_id": parts[1], "veg_type": "", "max_price": 0}
                        )
                        show(parse_result(result))
                        print()
                        continue

                    if lower.startswith("add"):
                        parts = message.split()
                        if len(parts) < 2:
                            print("Usage: add D0001 2\n")
                            continue
                        quantity = int(parts[2]) if len(parts) > 2 else 1
                        result = await session.call_tool(
                            "add_to_cart",
                            {"dish_id": parts[1], "quantity": quantity}
                        )
                        show(parse_result(result))
                        preview = None
                        high_value_stage = False
                        print()
                        continue

                    if lower in {"cart", "view cart", "show cart"}:
                        result = await session.call_tool("view_cart", {})
                        show(parse_result(result))
                        print()
                        continue

                    if lower in {"preview", "checkout", "preview order"}:
                        result = await session.call_tool("preview_order", {})
                        data = parse_result(result)
                        show(data)

                        if isinstance(data, dict):
                            confirmation_id = get_value(
                                data, "confirmation_id", "id"
                            )
                            if confirmation_id:
                                preview = {
                                    "confirmation_id": confirmation_id,
                                    "total": float(get_value(data, "total", default=0))
                                }
                                high_value_stage = False
                                print("\nReview your order carefully.")
                                print("Type YES in a separate message to place it.")
                                print("Type NO to cancel checkout.\n")
                            else:
                                print("\nCould not find a confirmation ID in the preview.\n")
                        continue

                    if lower.startswith("track"):
                        parts = message.split()
                        if len(parts) < 2:
                            print("Usage: track ORDER_ID\n")
                            continue
                        result = await session.call_tool(
                            "track_order", {"order_id": parts[1]}
                        )
                        show(parse_result(result))
                        print()
                        continue

                    if lower.startswith("cancel"):
                        parts = message.split()
                        if len(parts) < 2:
                            print("Usage: cancel ORDER_ID\n")
                            continue
                        result = await session.call_tool(
                            "cancel_order", {"order_id": parts[1]}
                        )
                        show(parse_result(result))
                        print()
                        continue

                    print("I can help with food searches, menus, carts and checkout.")
                    print("Try: Find vegetarian food in Pune under 300\n")

                except Exception as exc:
                    print(f"\nError: {exc}\n")

if __name__ == "__main__":
    asyncio.run(main())
