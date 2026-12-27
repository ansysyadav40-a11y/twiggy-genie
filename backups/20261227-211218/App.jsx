
import { useEffect, useState } from "react";
import "./App.css";

const API = "/api";

export default function App() {
  const [token, setToken] = useState("");
  const [profile, setProfile] = useState({
    diet: "veg", city: "Pune", budget: 500, allergens: []
  });
  const [restaurants, setRestaurants] = useState([]);
  const [selected, setSelected] = useState(null);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState({ items: [], total: 0, item_count: 0 });
  const [preview, setPreview] = useState(null);
  const [order, setOrder] = useState(null);
  const [orderId, setOrderId] = useState("");
  const [message, setMessage] = useState("");
  const [chat, setChat] = useState([
    { role: "assistant", text: "Welcome to Twiggy Genie! Start a demo session, then ask me to find food in your city." }
  ]);
  const [busy, setBusy] = useState(false);
  const [trace, setTrace] = useState([]);

  async function request(path, options = {}) {
    const response = await fetch(`${API}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers
      }
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail || data);
      throw new Error(detail || `HTTP ${response.status}`);
    }
    return data;
  }

  function logTool(name, status = "Completed") {
    setTrace(old => [{ name, status, time: new Date().toLocaleTimeString() }, ...old].slice(0, 8));
  }

  async function startDemo() {
    setBusy(true);
    try {
      const data = await request("/eval/token", {
        method: "POST",
        body: JSON.stringify({
          diet: profile.diet,
          allergens: profile.allergens,
          city: profile.city,
          budget: Number(profile.budget)
        })
      });
      setToken(data.token);
      setChat(old => [...old, {
        role: "assistant",
        text: `Demo session ready. Your profile is ${profile.diet}, in ${profile.city}, with a ₹${profile.budget} budget.`
      }]);
      logTool("Create demo user token");
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function loadRestaurants(city = profile.city) {
    if (!token) return setMessage("Start your demo session first.");
    setBusy(true);
    setMessage("");
    try {
      const data = await request(`/restaurants?city=${encodeURIComponent(city)}&open_only=true`);
      setRestaurants(data);
      setSelected(null);
      setMenu([]);
      logTool("search_restaurants");
      setChat(old => [...old, {
        role: "assistant",
        text: `Found ${data.length} open restaurants in ${city}. Select a restaurant to explore its menu.`
      }]);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function openMenu(restaurant) {
    setBusy(true);
    setSelected(restaurant);
    try {
      const data = await request(`/restaurants/${restaurant.id}/menu`);
      setMenu(data);
      logTool("get_menu");
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function refreshCart() {
    if (!token) return;
    const data = await request("/cart");
    setCart(data);
  }

  async function addDish(dish) {
    setBusy(true);
    setMessage("");
    try {
      await request("/cart/items", {
        method: "POST",
        body: JSON.stringify({ dish_id: dish.id, quantity: 1 })
      });
      await refreshCart();
      logTool("add_to_cart");
      setChat(old => [...old, {
        role: "assistant",
        text: `${dish.name} added to your cart.`
      }]);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function removeDish(dishId) {
    try {
      await request(`/cart/items/${dishId}`, { method: "DELETE" });
      await refreshCart();
      setPreview(null);
      logTool("remove_from_cart");
    } catch (e) {
      setMessage(e.message);
    }
  }

  async function createPreview() {
    setBusy(true);
    setMessage("");
    try {
      const data = await request("/orders/preview", {
        method: "POST", body: JSON.stringify({})
      });
      setPreview(data);
      logTool("preview_order");
      setChat(old => [...old, {
        role: "assistant",
        text: `Order preview ready: ₹${data.total}. Review the items and confirm below.`
      }]);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function placeOrder() {
    if (!preview) return;
    setBusy(true);
    setMessage("");
    try {
      const data = await request("/orders/place", {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: preview.confirmation_id,
          confirm_over_2000: preview.total > 2000
        })
      });
      setOrder(data);
      setOrderId(data.order_id);
      setPreview(null);
      await refreshCart();
      logTool("place_order");
      setChat(old => [...old, {
        role: "assistant",
        text: `Your order has been placed successfully. Order ID: ${data.order_id}`
      }]);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function trackOrder(id = orderId) {
    if (!id.trim()) return setMessage("Enter an order ID.");
    setBusy(true);
    try {
      const data = await request(`/orders/${encodeURIComponent(id)}`);
      setOrder(data);
      setOrderId(id);
      logTool("track_order");
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function cancelOrder() {
    if (!orderId) return;
    setBusy(true);
    try {
      const data = await request(`/orders/${encodeURIComponent(orderId)}/cancel`, {
        method: "POST", body: JSON.stringify({})
      });
      setOrder(old => ({ ...old, status: data.status }));
      logTool("cancel_order");
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function sendMessage() {
    const text = message.trim();
    if (!text) return;
    setMessage("");
    setChat(old => [...old, { role: "user", text }]);

    const cityMatch = text.match(/\b(in|near)\s+(Pune|Mumbai|Delhi|Bengaluru|Chennai|Hyderabad)\b/i);
    const city = cityMatch ? cityMatch[2] : profile.city;
    const lower = text.toLowerCase();

    if (lower.includes("cart")) {
      await refreshCart();
      setChat(old => [...old, { role: "assistant", text: "I've refreshed your cart. Check the cart panel." }]);
    } else if (lower.includes("track") && orderId) {
      await trackOrder(orderId);
    } else if (
      lower.includes("find") || lower.includes("restaurant") ||
      lower.includes("food") || lower.includes("jain") ||
      lower.includes("vegetarian") || lower.includes("menu")
    ) {
      await loadRestaurants(city);
    } else {
      setChat(old => [...old, {
        role: "assistant",
        text: "I can search restaurants, show menus, add dishes to your cart, preview checkout and track orders. Try: Find vegetarian food in Pune."
      }]);
    }
  }

  useEffect(() => {
    if (token) refreshCart().catch(() => {});
  }, [token]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">T</div>
          <div><strong>twiggy genie</strong><small>YOUR PERSONAL FOOD ASSISTANT</small></div>
        </div>
        <div className="top-status"><span className="online-dot" /> Commerce API</div>
      </header>

      <main className="layout">
        <aside className="sidebar">
          <div className="side-heading">YOUR PROFILE</div>
          <label>Diet preference</label>
          <select value={profile.diet} onChange={e => setProfile({ ...profile, diet: e.target.value })}>
            <option value="veg">Vegetarian</option>
            <option value="jain">Jain</option>
            <option value="eggetarian">Eggetarian</option>
            <option value="nonveg">Non-vegetarian</option>
          </select>
          <label>City</label>
          <select value={profile.city} onChange={e => setProfile({ ...profile, city: e.target.value })}>
            {["Pune", "Mumbai", "Delhi", "Bengaluru", "Chennai", "Hyderabad"].map(c =>
              <option key={c}>{c}</option>
            )}
          </select>
          <label>Budget (₹)</label>
          <input type="number" min="1" value={profile.budget}
            onChange={e => setProfile({ ...profile, budget: e.target.value })} />
          <label>Allergens</label>
          <div className="allergen-grid">
            {["peanut", "dairy", "gluten", "egg", "soy", "tree_nut", "shellfish"].map(a =>
              <label className="check" key={a}>
                <input type="checkbox" checked={profile.allergens.includes(a)}
                  onChange={e => setProfile(p => ({
                    ...p,
                    allergens: e.target.checked
                      ? [...p.allergens, a]
                      : p.allergens.filter(x => x !== a)
                  }))} />
                {a.replace("_", " ")}
              </label>
            )}
          </div>
          <button className="primary full" disabled={busy} onClick={startDemo}>
            {token ? "Refresh demo profile" : "Start demo session"}
          </button>
          <div className="session-state">
            <span className={token ? "online-dot" : "offline-dot"} />
            {token ? "Authenticated session" : "No active session"}
          </div>
          <div className="side-note">Diet and allergen restrictions are enforced by the backend, not just the interface.</div>
        </aside>

        <section className="main-content">
          <div className="welcome">
            <div>
              <div className="eyebrow">SMART FOOD ORDERING</div>
              <h1>What are you craving<span>?</span></h1>
              <p>Discover food that fits your preferences, budget and dietary needs.</p>
            </div>
            <div className="welcome-art">✳</div>
          </div>

          <section className="chat-card">
            <div className="section-title"><span>✦</span> Genie assistant <small>LOCAL DEMO MODE</small></div>
            <div className="chat-messages">
              {chat.map((m, i) =>
                <div className={`chat-line ${m.role}`} key={i}>
                  <div className="chat-avatar">{m.role === "assistant" ? "T" : "Y"}</div>
                  <div className="chat-bubble">{m.text}</div>
                </div>
              )}
            </div>
            <div className="chat-input">
              <input value={message} onChange={e => setMessage(e.target.value)}
                onKeyDown={e => e.key === "Enter" && sendMessage()}
                placeholder="Try: Find vegetarian food in Pune..." />
              <button onClick={sendMessage} disabled={busy}>Send ↗</button>
            </div>
            <div className="quick-prompts">
              <button onClick={() => loadRestaurants()}>Find restaurants</button>
              <button onClick={refreshCart}>View my cart</button>
            </div>
          </section>

          <section className="results-section">
            <div className="section-title">Restaurants <small>{restaurants.length} RESULTS</small></div>
            {restaurants.length === 0 ? (
              <div className="empty-state">Start a session and search to discover restaurants.</div>
            ) : (
              <div className="restaurant-grid">
                {restaurants.map(r =>
                  <button className={`restaurant-card ${selected?.id === r.id ? "selected" : ""}`}
                    key={r.id} onClick={() => openMenu(r)}>
                    <div className="restaurant-art">{r.cuisine?.slice(0, 1) || "F"}</div>
                    <div className="restaurant-info">
                      <strong>{r.name}</strong>
                      <span>{r.cuisine} · {r.city}</span>
                      <div className="restaurant-meta">★ {r.rating} <span>·</span> Price band {r.price_band}</div>
                    </div>
                    <span className="arrow">↗</span>
                  </button>
                )}
              </div>
            )}
          </section>

          {selected && (
            <section className="results-section">
              <div className="section-title">{selected.name} <small>MENU</small></div>
              <div className="menu-grid">
                {menu.map(d =>
                  <div className="dish-card" key={d.id}>
                    <div className="dish-top">
                      <span className={d.veg_type === "nonveg" ? "food-dot nonveg" : "food-dot"} />
                      <span>{d.veg_type} {d.jain_friendly ? "· Jain-friendly" : ""}</span>
                      <strong>₹{d.price}</strong>
                    </div>
                    <h3>{d.name}</h3>
                    <p>★ {d.rating} · {d.prep_minutes} min prep</p>
                    <button className="add-button" disabled={busy} onClick={() => addDish(d)}>+ Add to cart</button>
                  </div>
                )}
              </div>
            </section>
          )}

          {order && (
            <section className="order-card">
              <div className="section-title">Order tracking <small>LIVE STATUS</small></div>
              <h3>{order.status}</h3>
              <p>Order ID: <code>{order.order_id}</code></p>
              <p>Total: ₹{order.total}</p>
              <div className="tracking-actions">
                <button onClick={() => trackOrder()}>Refresh status</button>
                <button className="danger-button" onClick={cancelOrder}>Cancel order</button>
              </div>
            </section>
          )}
        </section>

        <aside className="cart-panel">
          <div className="cart-heading">
            <div><span className="section-title">Your cart</span><small>{cart.item_count || 0} ITEMS</small></div>
            <span className="cart-icon">▣</span>
          </div>
          {!cart.items?.length ? (
            <div className="cart-empty"><div>♧</div><strong>Your cart is empty</strong><p>Add dishes from a restaurant menu to get started.</p></div>
          ) : (
            <div className="cart-items">
              {cart.items.map(item =>
                <div className="cart-item" key={item.dish_id}>
                  <div><strong>{item.dish_name}</strong><small>Qty {item.quantity} × ₹{item.unit_price}</small></div>
                  <div className="cart-price">₹{item.subtotal}<button onClick={() => removeDish(item.dish_id)}>×</button></div>
                </div>
              )}
            </div>
          )}
          <div className="cart-total"><span>Subtotal</span><strong>₹{cart.total || 0}</strong></div>
          <button className="primary full" disabled={busy || !cart.items?.length} onClick={createPreview}>
            Review order
          </button>

          {preview && (
            <div className="preview-box">
              <strong>Confirm your order</strong>
              <p>{preview.restaurant}</p>
              <p>{preview.items?.length} line items</p>
              <div className="preview-total">Total: ₹{preview.total}</div>
              {preview.requires_extra_confirmation && <p className="warning">This order exceeds ₹2,000 and requires explicit confirmation.</p>}
              <button className="primary full" disabled={busy} onClick={placeOrder}>Yes, place order</button>
              <button className="secondary full" onClick={() => setPreview(null)}>Not now</button>
            </div>
          )}

          <div className="track-box">
            <strong>Track an order</strong>
            <input value={orderId} onChange={e => setOrderId(e.target.value)} placeholder="Paste order ID" />
            <button className="secondary full" onClick={() => trackOrder()}>Track order</button>
          </div>
          <div className="secure-note">✓ Secure checkout · Confirmation required</div>
        </aside>
      </main>

      <footer>
        <div>TWIGGY GENIE <span>·</span> AI-POWERED FOOD COMMERCE</div>
        <div>Local demo · No external AI API calls</div>
      </footer>

      {trace.length > 0 && (
        <div className="trace-panel">
          <strong>Tool activity</strong>
          {trace.slice(0, 4).map((t, i) =>
            <div key={i}><span className="online-dot" /> {t.name} <small>{t.time}</small></div>
          )}
        </div>
      )}
      {busy && <div className="busy-indicator">Working…</div>}
      {message && <div className="toast" onClick={() => setMessage("")}>{message} <b>×</b></div>}
    </div>
  );
}
