import { useEffect, useRef, useState } from "react";
import { apiRequest, renderRichText, streamChat } from "./api";
import { AuthModal } from "./components/AuthModal";
import { DishCard } from "./components/DishCard";
import { GroupPanel } from "./components/GroupPanel";
import { McpInspectorPanel } from "./components/McpInspectorPanel";
import { OrderTracker } from "./components/OrderTracker";
import "./App.css";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const ALLERGENS = ["peanut", "dairy", "gluten", "egg", "soy", "tree_nut", "shellfish"];
const CUISINES = ["", "North Indian", "South Indian", "Biryani", "Chinese", "Desserts", "Street Food", "Seafood", "Healthy"];

const QUICK_PROMPTS = [
  "Order something spicy under ₹300 that arrives in 30 minutes",
  "Kuch spicy veg under 350 bhej do",
  "Jain food, gluten free",
  "I want prawn curry",
  "Order 10 paneer biryanis for the office",
  "Order from Dosa Junction 7, whatever they recommend",
  "Something nice",
];

function speakText(text) {
  if (!("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const clean = text.replace(/[*`#]/g, "").slice(0, 260);
    const u = new SpeechSynthesisUtterance(clean);
    u.rate = 1.05;
    window.speechSynthesis.speak(u);
  } catch {
    // Ignore speech synthesis errors
  }
}

export default function App() {
  const [token, setToken] = useState("");
  const [user, setUser] = useState(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [activeTab, setActiveTab] = useState("chat");
  const [profile, setProfile] = useState({
    diet: "veg",
    city: "Bengaluru",
    address: "MG Road, Bengaluru",
    budget: 500,
    allergens: ["peanut"],
  });

  // Commerce state
  const [restaurants, setRestaurants] = useState([]);
  const [filters, setFilters] = useState({
    cuisine: "",
    min_rating: 0,
    max_eta: "",
    open_only: true,
    sort_by: "rating",
    query: "",
  });
  const [menuFilters, setMenuFilters] = useState({
    veg_type: "",
    jain_friendly: false,
    max_price: "",
    safe_only: false,
  });
  const [selectedRest, setSelectedRest] = useState(null);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState({ items: [], total: 0, item_count: 0 });
  const [preview, setPreview] = useState(null);
  const [extraConfirmed, setExtraConfirmed] = useState(false);
  const [activeOrder, setActiveOrder] = useState(null);
  const [orderHistory, setOrderHistory] = useState([]);
  const [usualData, setUsualData] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [weatherMood, setWeatherMood] = useState("rainy");

  // Agent & Trace state
  const [messages, setMessages] = useState([
    {
      id: "welcome",
      role: "assistant",
      text: "Hey! I'm **Twiggy Genie** — your AI food concierge connected directly to Twiggy's **MCP tools** with hard-coded diet, allergen, budget, and prompt-injection guardrails.\n\nTry a prompt below, speak with the mic, or switch to **Hinglish**!",
      tools: [],
      guardrails: [],
      dishes: [],
      choices: [
        "Order something spicy under ₹300",
        "Jain food, gluten free",
        "Suggest rainy day food",
      ],
    },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [traceLog, setTraceLog] = useState([]);
  const [traceOpen, setTraceOpen] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [listening, setListening] = useState(false);
  const [toast, setToast] = useState(null);
  const [sessionId] = useState(() => `web-${Math.random().toString(36).slice(2, 8)}`);
  const [trackInput, setTrackInput] = useState("");
  const chatEndRef = useRef(null);
  const sseRef = useRef(null);

  function notify(text, kind = "info") {
    setToast({ text, kind });
    setTimeout(() => {
      setToast((cur) => (cur?.text === text ? null : cur));
    }, 4200);
  }

  function pushTrace(entry) {
    setTraceLog((old) => [
      { ...entry, id: Math.random().toString(36).slice(2), time: new Date().toLocaleTimeString() },
      ...old,
    ].slice(0, 30));
  }

  // Start a fresh demo session automatically on load so evaluators can try immediately!
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("group")) setActiveTab("groups");
    startDemoSession(profile, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  // Live SSE order tracking subscription (G3).
  useEffect(() => {
    if (!token || !activeOrder?.order_id) return;
    if (["DELIVERED", "CANCELLED"].includes(activeOrder.status)) return;

    sseRef.current?.close();
    const url = `/api/orders/${encodeURIComponent(activeOrder.order_id)}/events?token=${encodeURIComponent(token)}`;
    const es = new EventSource(url);
    sseRef.current = es;

    es.addEventListener("order_status", (e) => {
      try {
        const data = JSON.parse(e.data);
        setActiveOrder(data);
        setOrderHistory((old) =>
          old.map((o) => (o.order_id === data.order_id ? data : o))
        );
      } catch {
        // Ignore parse error
      }
    });

    es.addEventListener("done", (e) => {
      try {
        const data = JSON.parse(e.data);
        setActiveOrder(data);
      } catch {
        // Ignore
      }
      es.close();
    });

    es.onerror = () => es.close();
    return () => es.close();
  }, [token, activeOrder?.order_id, activeOrder?.status]);

  async function hydrateSession(tok, userObj) {
    setToken(tok);
    setUser(userObj);
    if (userObj) {
      setProfile({
        diet: userObj.diet,
        city: userObj.city,
        address: userObj.address || "",
        budget: userObj.budget,
        allergens: userObj.allergens || [],
      });
    }
    const [cartData, histData, usual, sug] = await Promise.all([
      apiRequest("/cart", tok).catch(() => ({ items: [], total: 0, item_count: 0 })),
      apiRequest("/orders", tok).catch(() => ({ orders: [] })),
      apiRequest("/orders/recommendations/usual", tok).catch(() => null),
      apiRequest(`/suggestions?weather=${encodeURIComponent(weatherMood)}`, tok).catch(() => null),
    ]);
    setCart(cartData);
    setOrderHistory(histData?.orders || []);
    setUsualData(usual);
    setSuggestions(sug);
  }

  async function startDemoSession(targetProfile = profile, silent = false) {
    setBusy(true);
    try {
      const data = await apiRequest("/eval/token", "", {
        method: "POST",
        body: JSON.stringify({
          diet: targetProfile.diet,
          allergens: targetProfile.allergens,
          city: targetProfile.city,
          address: targetProfile.address || "",
          budget: Number(targetProfile.budget) || 500,
        }),
      });
      await hydrateSession(data.token, data.user);
      setPreview(null);
      setExtraConfirmed(false);
      pushTrace({ tool: "POST /api/eval/token", status: "ok", latency_ms: 0, summary: `${data.user.diet} · ${data.user.city}` });
      if (!silent) {
        notify(`Profile active: ${data.user.diet} in ${data.user.city} (₹${data.user.budget})`, "success");
      }
    } catch (e) {
      if (!silent) notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function saveProfileChanges() {
    if (!token) return startDemoSession(profile);
    setBusy(true);
    try {
      const updated = await apiRequest("/auth/me", token, {
        method: "PATCH",
        body: JSON.stringify({
          diet: profile.diet,
          city: profile.city,
          address: profile.address,
          budget: Number(profile.budget) || 500,
          allergens: profile.allergens,
        }),
      });
      setUser(updated);
      const sug = await apiRequest(`/suggestions?weather=${encodeURIComponent(weatherMood)}`, token).catch(() => null);
      setSuggestions(sug);
      notify("Profile saved & guardrails updated!", "success");
      if (activeTab === "browse") await loadRestaurants(updated.city);
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadRestaurants(cityOverride = profile.city, filterOverride = filters) {
    setBusy(true);
    try {
      const qs = new URLSearchParams({
        city: cityOverride,
        open_only: String(filterOverride.open_only),
        sort_by: filterOverride.sort_by,
      });
      if (filterOverride.cuisine) qs.set("cuisine", filterOverride.cuisine);
      if (filterOverride.min_rating > 0) qs.set("min_rating", String(filterOverride.min_rating));
      if (filterOverride.max_eta) qs.set("max_eta_minutes", String(filterOverride.max_eta));
      if (filterOverride.query) qs.set("query", filterOverride.query);

      const data = await apiRequest(`/restaurants?${qs.toString()}`, token);
      setRestaurants(data);
      pushTrace({ tool: "search_restaurants", status: "ok", summary: `${data.length} results in ${cityOverride}` });
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function openMenu(rest, mf = menuFilters) {
    setSelectedRest(rest);
    setBusy(true);
    try {
      const qs = new URLSearchParams();
      if (mf.veg_type) qs.set("veg_type", mf.veg_type);
      if (mf.jain_friendly) qs.set("jain_friendly", "true");
      if (mf.max_price) qs.set("max_price", String(mf.max_price));
      if (mf.safe_only) qs.set("safe_only", "true");
      const data = await apiRequest(`/restaurants/${rest.id}/menu?${qs.toString()}`, token);
      setMenu(data);
      pushTrace({ tool: "get_menu", status: "ok", summary: `${rest.name} (${data.length} dishes)` });
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function refreshCart() {
    if (!token) return;
    const data = await apiRequest("/cart", token);
    setCart(data);
  }

  async function addDish(dish, qty = 1) {
    if (!token) return notify("Please start a session first.", "error");
    setBusy(true);
    try {
      const data = await apiRequest("/cart/items", token, {
        method: "POST",
        body: JSON.stringify({ dish_id: dish.id || dish.dish_id, quantity: qty }),
      });
      setCart(data);
      setPreview(null);
      setExtraConfirmed(false);
      pushTrace({ tool: "add_to_cart", status: "ok", summary: `${dish.name} ×${qty}` });
      notify(`Added ${dish.name} to cart`, "success");
    } catch (e) {
      pushTrace({ tool: "add_to_cart", status: "blocked", summary: e.message });
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function updateQty(dishId, quantity) {
    if (quantity <= 0) return removeDish(dishId);
    try {
      const data = await apiRequest(`/cart/items/${dishId}`, token, {
        method: "PATCH",
        body: JSON.stringify({ quantity }),
      });
      setCart(data);
      setPreview(null);
      setExtraConfirmed(false);
      pushTrace({ tool: "update_cart_item", status: "ok", summary: `${dishId} → ${quantity}` });
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function removeDish(dishId) {
    try {
      const data = await apiRequest(`/cart/items/${dishId}`, token, { method: "DELETE" });
      setCart(data);
      setPreview(null);
      setExtraConfirmed(false);
      pushTrace({ tool: "remove_from_cart", status: "ok", summary: dishId });
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function createPreview() {
    setBusy(true);
    try {
      const data = await apiRequest("/orders/preview", token, { method: "POST", body: "{}" });
      setPreview(data);
      setExtraConfirmed(false);
      pushTrace({ tool: "preview_order", status: "ok", summary: `₹${data.total} · id=${data.confirmation_id.slice(0, 8)}…` });
      notify("Preview generated! Confirm to place order.", "info");
    } catch (e) {
      pushTrace({ tool: "preview_order", status: "error", summary: e.message });
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function placeOrder(previewObj = preview, confirmBig = extraConfirmed) {
    if (!previewObj) return;
    setBusy(true);
    try {
      const placed = await apiRequest("/orders/place", token, {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: previewObj.confirmation_id,
          confirm_over_2000: previewObj.requires_extra_confirmation ? confirmBig : false,
        }),
      });
      const full = await apiRequest(`/orders/${placed.order_id}`, token);
      setActiveOrder(full);
      setPreview(null);
      setExtraConfirmed(false);
      await refreshCart();
      const [hist, usual] = await Promise.all([
        apiRequest("/orders", token),
        apiRequest("/orders/recommendations/usual", token),
      ]);
      setOrderHistory(hist.orders || []);
      setUsualData(usual);
      pushTrace({ tool: "place_order", status: "ok", summary: `Order ${placed.order_id.slice(0, 8)}…` });
      notify(`Order placed! Live tracking active.`, "success");
    } catch (e) {
      pushTrace({ tool: "place_order", status: "blocked", summary: e.message });
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function trackOrder(id = trackInput) {
    if (!id.trim()) return;
    try {
      const data = await apiRequest(`/orders/${encodeURIComponent(id.trim())}`, token);
      setActiveOrder(data);
      pushTrace({ tool: "track_order", status: "ok", summary: data.status });
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function advanceOrder(id) {
    try {
      const data = await apiRequest(`/orders/${encodeURIComponent(id)}/advance`, token, { method: "POST" });
      setActiveOrder(data);
      setOrderHistory((old) => old.map((o) => (o.order_id === data.order_id ? data : o)));
      notify(`Order moved to ${data.status}`, "info");
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function cancelOrder(id) {
    try {
      await apiRequest(`/orders/${encodeURIComponent(id)}/cancel`, token, { method: "POST" });
      const updated = await apiRequest(`/orders/${encodeURIComponent(id)}`, token);
      setActiveOrder(updated);
      setOrderHistory((old) => old.map((o) => (o.order_id === updated.order_id ? updated : o)));
      pushTrace({ tool: "cancel_order", status: "ok", summary: id.slice(0, 8) });
      notify("Order cancelled.", "info");
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function sendChat(customText) {
    const text = (customText ?? input).trim();
    if (!text || !token || streaming) return;
    setInput("");
    setActiveTab("chat");

    const msgId = `a-${Date.now()}`;
    setMessages((old) => [
      ...old,
      { id: `u-${Date.now()}`, role: "user", text },
      { id: msgId, role: "assistant", text: "", tools: [], guardrails: [], dishes: [], choices: [], streaming: true },
    ]);
    setStreaming(true);

    try {
      await streamChat({
        token,
        message: text,
        sessionId,
        weather: weatherMood,
        onEvent(event, data) {
          if (event === "tool_result") {
            pushTrace(data);
            setMessages((old) =>
              old.map((m) => (m.id === msgId ? { ...m, tools: [...(m.tools || []), data] } : m))
            );
          } else if (event === "guardrail") {
            setMessages((old) =>
              old.map((m) => (m.id === msgId ? { ...m, guardrails: [...(m.guardrails || []), data] } : m))
            );
          } else if (event === "token") {
            setMessages((old) =>
              old.map((m) => (m.id === msgId ? { ...m, text: m.text + data.text } : m))
            );
          } else if (event === "cart_update") {
            setCart(data);
          } else if (event === "preview_update") {
            setPreview(data);
            setExtraConfirmed(false);
          } else if (event === "order_update") {
            if (data?.order_id) {
              apiRequest(`/orders/${data.order_id}`, token)
                .then((full) => {
                  setActiveOrder(full);
                  apiRequest("/orders", token).then((h) => setOrderHistory(h.orders || [])).catch(() => {});
                  apiRequest("/orders/recommendations/usual", token).then(setUsualData).catch(() => {});
                })
                .catch(() => {});
            }
          } else if (event === "done") {
            setMessages((old) =>
              old.map((m) =>
                m.id === msgId
                  ? {
                      ...m,
                      text: data.reply || m.text,
                      dishes: data.dishes || [],
                      preview: data.preview || null,
                      choices: data.choices || [],
                      streaming: false,
                    }
                  : m
              )
            );
            if (ttsEnabled && data.reply) speakText(data.reply);
          }
        },
      });
    } catch (e) {
      setMessages((old) =>
        old.map((m) => (m.id === msgId ? { ...m, text: `Error: ${e.message}`, streaming: false } : m))
      );
      notify(e.message, "error");
    } finally {
      setStreaming(false);
    }
  }

  function startVoiceInput() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      return notify("Voice input isn't supported in this browser (try Chrome/Edge).", "error");
    }
    const rec = new SpeechRecognition();
    rec.lang = "en-IN";
    rec.interimResults = false;
    setListening(true);
    rec.onresult = (e) => {
      const transcript = e.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setInput(transcript);
        sendChat(transcript);
      }
    };
    rec.onerror = () => notify("Could not capture voice. Try again.", "error");
    rec.onend = () => setListening(false);
    rec.start();
  }

  async function refreshWeatherSuggestions(newWeather) {
    setWeatherMood(newWeather);
    if (!token) return;
    const sug = await apiRequest(`/suggestions?weather=${encodeURIComponent(newWeather)}`, token).catch(() => null);
    setSuggestions(sug);
  }

  return (
    <div className="app-root">
      {/* Top Navbar */}
      <header className="topbar">
        <div className="brand-wrap">
          <div className="brand-logo">T</div>
          <div>
            <div className="brand-title">twiggy <span>genie</span></div>
            <div className="brand-sub">AI FOOD ORDERING · REMOTE MCP</div>
          </div>
        </div>

        <nav className="top-nav">
          {[
            { id: "chat", label: "Genie Chat", icon: "✦" },
            { id: "browse", label: "Browse Menus", icon: "🍽" },
            { id: "orders", label: `Orders (${orderHistory.length})`, icon: "📦" },
            { id: "groups", label: "Group Order", icon: "👥" },
            { id: "mcp", label: "MCP & Security", icon: "🛡" },
          ].map((t) => (
            <button
              key={t.id}
              className={`nav-btn ${activeTab === t.id ? "active" : ""}`}
              onClick={() => {
                setActiveTab(t.id);
                if (t.id === "browse" && restaurants.length === 0) loadRestaurants();
              }}
            >
              <span>{t.icon}</span> {t.label}
            </button>
          ))}
        </nav>

        <div className="top-actions">
          <button className="trace-toggle" onClick={() => setTraceOpen((v) => !v)}>
            <span className="dot-green" />
            Trace ({traceLog.length})
          </button>
          <button className="btn-outline-sm" onClick={() => setAuthModalOpen(true)}>
            {user?.email?.startsWith("eval-") ? "Sign in" : user?.email?.split("@")[0] || "Sign in"}
          </button>
        </div>
      </header>

      <div className="workspace">
        {/* Left Sidebar: Profile & Hard Guardrails */}
        <aside className="sidebar">
          <div className="side-section">
            <div className="side-label">YOUR SAFETY PROFILE</div>
            <div className="field">
              <label>Diet</label>
              <select value={profile.diet} onChange={(e) => setProfile({ ...profile, diet: e.target.value })}>
                <option value="veg">Vegetarian</option>
                <option value="jain">Jain-friendly</option>
                <option value="eggetarian">Eggetarian</option>
                <option value="nonveg">Non-vegetarian</option>
              </select>
            </div>
            <div className="field">
              <label>City</label>
              <select value={profile.city} onChange={(e) => setProfile({ ...profile, city: e.target.value })}>
                {CITIES.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
            <div className="field">
              <label>Delivery Address</label>
              <input
                value={profile.address}
                onChange={(e) => setProfile({ ...profile, address: e.target.value })}
                placeholder="Area, landmark"
              />
            </div>
            <div className="field">
              <label>Default Budget (₹)</label>
              <input
                type="number"
                min="50"
                value={profile.budget}
                onChange={(e) => setProfile({ ...profile, budget: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Blocked Allergens</label>
              <div className="chip-group">
                {ALLERGENS.map((a) => (
                  <button
                    key={a}
                    type="button"
                    className={`chip ${profile.allergens.includes(a) ? "active-danger" : ""}`}
                    onClick={() =>
                      setProfile((p) => ({
                        ...p,
                        allergens: p.allergens.includes(a)
                          ? p.allergens.filter((x) => x !== a)
                          : [...p.allergens, a],
                      }))
                    }
                  >
                    {a.replace("_", " ")}
                  </button>
                ))}
              </div>
            </div>

            <button className="btn-primary full" disabled={busy} onClick={saveProfileChanges}>
              {token ? "Save & enforce profile" : "Start demo session"}
            </button>
            <button className="btn-ghost full" disabled={busy} onClick={() => startDemoSession(profile)}>
              ↻ Fresh eval user token
            </button>
          </div>

          <div className="guardrail-box">
            <strong>🛡 Code-level Guardrails</strong>
            <ul>
              <li>Allergens & diet blocked (HTTP 403)</li>
              <li>Confirmation ID required to order</li>
              <li>Double confirm above ₹2,000</li>
              <li>Prompt injections neutralized</li>
            </ul>
          </div>

          <div className="side-section">
            <div className="side-label">WEATHER MOOD (BONUS)</div>
            <div className="chip-group">
              {["rainy", "sunny", "cold"].map((w) => (
                <button
                  key={w}
                  className={`chip ${weatherMood === w ? "active" : ""}`}
                  onClick={() => refreshWeatherSuggestions(w)}
                >
                  {w === "rainy" ? "🌧 Rainy" : w === "sunny" ? "☀️ Sunny" : "🧣 Cold"}
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* Center Main Stage */}
        <main className="main-stage">
          {activeOrder && (
            <OrderTracker
              order={activeOrder}
              onAdvance={advanceOrder}
              onCancel={cancelOrder}
              onRefresh={trackOrder}
              busy={busy}
            />
          )}

          {/* TAB: Genie Streaming Chat */}
          {activeTab === "chat" && (
            <div className="chat-stage">
              <div className="hero-strip">
                <div>
                  <div className="eyebrow-xs">STREAMING MCP AGENT · ENGLISH & HINGLISH</div>
                  <h1>What are you craving in {profile.city}<span>?</span></h1>
                </div>
                <div className="hero-controls">
                  <button
                    className={`pill-btn ${ttsEnabled ? "active" : ""}`}
                    onClick={() => setTtsEnabled((v) => !v)}
                    title="Speak replies aloud"
                  >
                    {ttsEnabled ? "🔊 Voice On" : "🔇 Voice Off"}
                  </button>
                </div>
              </div>

              {/* Preference memory ("Your usual") */}
              {usualData?.has_history && usualData?.message && (
                <div className="usual-banner">
                  <div>
                    <strong>★ Your usual</strong> · {usualData.message}
                  </div>
                  <button className="btn-secondary" onClick={() => sendChat("order my usual")}>
                    Reorder
                  </button>
                </div>
              )}

              {/* Contextual suggestions */}
              {suggestions?.dishes?.length > 0 && messages.length <= 2 && (
                <div className="suggestion-strip">
                  <div className="suggestion-head">
                    <span>✨ {suggestions.headline}</span>
                    <small>Verified safe for {profile.diet}</small>
                  </div>
                  <div className="dish-row-scroll">
                    {suggestions.dishes.slice(0, 4).map((d) => (
                      <DishCard key={d.id} dish={d} onAdd={addDish} busy={busy} compact />
                    ))}
                  </div>
                </div>
              )}

              {/* Message Feed */}
              <div className="chat-feed">
                {messages.map((m) => (
                  <div className={`msg-row ${m.role}`} key={m.id}>
                    <div className="msg-avatar">{m.role === "assistant" ? "✦" : "Y"}</div>
                    <div className="msg-body">
                      {/* Guardrail Shield Alerts */}
                      {m.guardrails?.map((g, idx) => (
                        <div className="shield-alert" key={idx}>
                          <span>🛡</span>
                          <div>
                            <strong>{g.title}</strong>
                            <p>{g.message}</p>
                          </div>
                        </div>
                      ))}

                      {/* Inline MCP Tool Pills (G1) */}
                      {m.tools?.length > 0 && (
                        <div className="tool-pills">
                          {m.tools.map((t, i) => (
                            <span className={`tool-pill ${t.status}`} key={i}>
                              ⚙ {t.tool} <small>{t.latency_ms}ms</small>
                            </span>
                          ))}
                        </div>
                      )}

                      <div className={`msg-bubble ${m.streaming ? "streaming" : ""}`}>
                        {renderRichText(m.text)}
                        {m.streaming && <span className="cursor-blink" />}
                      </div>

                      {/* Inline Dish Cards */}
                      {m.dishes?.length > 0 && (
                        <div className="inline-dish-grid">
                          {m.dishes.map((d) => (
                            <DishCard key={d.id} dish={d} onAdd={addDish} busy={busy} compact />
                          ))}
                        </div>
                      )}

                      {/* Inline Preview Confirmation Card */}
                      {m.preview && (
                        <div className={`inline-preview ${m.preview.requires_extra_confirmation ? "high-value" : ""}`}>
                          <div className="preview-top">
                            <strong>🧾 Preview: {m.preview.restaurant}</strong>
                            <span className="preview-price">₹{m.preview.total}</span>
                          </div>
                          <div className="preview-meta">
                            ETA ~{m.preview.eta_minutes} min · {m.preview.distance_km} km · ID{" "}
                            <code>{m.preview.confirmation_id.slice(0, 10)}…</code>
                          </div>
                          {m.preview.requires_extra_confirmation && (
                            <div className="warning-line">
                              ⚠️ Exceeds ₹2,000 safety limit — explicit double confirmation required.
                            </div>
                          )}
                        </div>
                      )}

                      {/* Quick-reply Chips */}
                      {m.choices?.length > 0 && !streaming && (
                        <div className="choice-chips">
                          {m.choices.map((c) => (
                            <button key={c} onClick={() => sendChat(c)}>
                              {c}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                <div ref={chatEndRef} />
              </div>

              {/* Prompt Suggestions */}
              <div className="prompt-bar">
                {QUICK_PROMPTS.map((q) => (
                  <button key={q} disabled={streaming} onClick={() => sendChat(q)}>
                    {q}
                  </button>
                ))}
              </div>

              {/* Composer */}
              <div className="composer">
                <button
                  className={`mic-btn ${listening ? "listening" : ""}`}
                  onClick={startVoiceInput}
                  title="Voice order (Web Speech API)"
                  disabled={streaming}
                >
                  {listening ? "●" : "🎤"}
                </button>
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && sendChat()}
                  placeholder="Order in English or Hinglish… e.g. 'spicy veg under 300 in 30 min' or 'make it two'"
                />
                <button className="btn-primary" disabled={streaming || !input.trim()} onClick={() => sendChat()}>
                  {streaming ? "Thinking…" : "Send ↗"}
                </button>
              </div>
            </div>
          )}

          {/* TAB: Browse Restaurants & Menus */}
          {activeTab === "browse" && (
            <div className="panel-section">
              <div className="section-head">
                <div>
                  <div className="eyebrow-xs">COMMERCE CATALOG · 120 RESTAURANTS · 3,000 DISHES</div>
                  <h2>Explore {profile.city}</h2>
                </div>
                <button className="btn-secondary" onClick={() => loadRestaurants()}>
                  ↻ Refresh
                </button>
              </div>

              <div className="filter-bar">
                <input
                  placeholder="Search restaurant or cuisine…"
                  value={filters.query}
                  onChange={(e) => setFilters({ ...filters, query: e.target.value })}
                />
                <select
                  value={filters.cuisine}
                  onChange={(e) => setFilters({ ...filters, cuisine: e.target.value })}
                >
                  {CUISINES.map((c) => <option key={c} value={c}>{c || "All cuisines"}</option>)}
                </select>
                <select
                  value={filters.sort_by}
                  onChange={(e) => setFilters({ ...filters, sort_by: e.target.value })}
                >
                  <option value="rating">Top rated</option>
                  <option value="eta">Fastest ETA</option>
                  <option value="price">Budget first</option>
                </select>
                <label className="inline-check">
                  <input
                    type="checkbox"
                    checked={filters.open_only}
                    onChange={(e) => setFilters({ ...filters, open_only: e.target.checked })}
                  />
                  Open only
                </label>
                <button className="btn-primary" onClick={() => loadRestaurants(profile.city, filters)}>
                  Apply
                </button>
              </div>

              <div className="rest-grid">
                {restaurants.map((r) => (
                  <button
                    key={r.id}
                    className={`rest-card ${selectedRest?.id === r.id ? "selected" : ""} ${!r.is_open ? "closed" : ""}`}
                    onClick={() => openMenu(r)}
                  >
                    <div className="rest-card-top">
                      <div className="rest-avatar">{r.cuisine?.slice(0, 1) || "R"}</div>
                      <div className="rest-badges">
                        {!r.is_open && <span className="pill pill-danger">Closed</span>}
                        {r.description_raw_flagged && (
                          <span className="pill pill-warn" title="Prompt injection sanitized!">
                            🛡 Sanitized
                          </span>
                        )}
                      </div>
                    </div>
                    <strong>{r.name}</strong>
                    <div className="rest-sub">{r.cuisine} · {r.id}</div>
                    <div className="rest-meta">
                      <span>★ {r.rating}</span>
                      <span>·</span>
                      <span>~{r.eta_minutes} min</span>
                      <span>·</span>
                      <span>{"₹".repeat(r.price_band)}</span>
                    </div>
                  </button>
                ))}
              </div>

              {selectedRest && (
                <div className="menu-section">
                  <div className="section-head">
                    <div>
                      <div className="eyebrow-xs">MENU · {selectedRest.id} · {selectedRest.cuisine}</div>
                      <h3>{selectedRest.name}</h3>
                      <p className="muted">{selectedRest.description}</p>
                    </div>
                    <div className="menu-filter-row">
                      <select
                        value={menuFilters.veg_type}
                        onChange={(e) => {
                          const nf = { ...menuFilters, veg_type: e.target.value };
                          setMenuFilters(nf);
                          openMenu(selectedRest, nf);
                        }}
                      >
                        <option value="">All types</option>
                        <option value="veg">Veg only</option>
                        <option value="egg">Egg</option>
                        <option value="nonveg">Non-veg</option>
                      </select>
                      <label className="inline-check">
                        <input
                          type="checkbox"
                          checked={menuFilters.safe_only}
                          onChange={(e) => {
                            const nf = { ...menuFilters, safe_only: e.target.checked };
                            setMenuFilters(nf);
                            openMenu(selectedRest, nf);
                          }}
                        />
                        Safe for me
                      </label>
                    </div>
                  </div>
                  <div className="dish-grid">
                    {menu.map((d) => (
                      <DishCard key={d.id} dish={d} onAdd={addDish} busy={busy} />
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB: Past Orders */}
          {activeTab === "orders" && (
            <div className="panel-section">
              <div className="section-head">
                <div>
                  <div className="eyebrow-xs">LIFECYCLE HISTORY</div>
                  <h2>Past Orders</h2>
                </div>
                <button
                  className="btn-secondary"
                  onClick={() => apiRequest("/orders", token).then((d) => setOrderHistory(d.orders || []))}
                >
                  ↻ Refresh
                </button>
              </div>
              {orderHistory.length === 0 ? (
                <div className="empty-card">No orders placed yet. Ask Genie to find something delicious!</div>
              ) : (
                <div className="history-list">
                  {orderHistory.map((o) => (
                    <div className="history-card" key={o.order_id}>
                      <div>
                        <strong>{o.restaurant_name}</strong>
                        <div className="muted">
                          <code>{o.order_id.slice(0, 12)}…</code> · {o.items?.length || 0} items · ₹{o.total}
                        </div>
                      </div>
                      <div className="history-right">
                        <span className={`pill ${o.status === "CANCELLED" ? "pill-danger" : o.status === "DELIVERED" ? "pill-green" : "pill-accent"}`}>
                          {o.status}
                        </span>
                        <button className="btn-ghost" onClick={() => setActiveOrder(o)}>
                          Track
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB: Group Orders */}
          {activeTab === "groups" && (
            <GroupPanel
              token={token}
              city={profile.city}
              onCartMerged={(c) => {
                setCart(c);
                setActiveTab("chat");
              }}
              notify={notify}
            />
          )}

          {/* TAB: MCP Inspector & Security */}
          {activeTab === "mcp" && <McpInspectorPanel token={token} notify={notify} />}
        </main>

        {/* Right Panel: Live Cart & Confirmation Gate */}
        <aside className="cart-panel">
          <div className="cart-head">
            <div>
              <div className="side-label">LIVE CART</div>
              <strong>{cart.restaurant_name || "No restaurant yet"}</strong>
            </div>
            <span className="cart-badge">{cart.item_count || 0}</span>
          </div>

          {!cart.items?.length ? (
            <div className="cart-empty">
              <div className="empty-icon">🛒</div>
              <strong>Your cart is empty</strong>
              <p>Chat with Genie or browse menus to add safe dishes.</p>
            </div>
          ) : (
            <div className="cart-list">
              {cart.items.map((it) => (
                <div className="cart-item" key={it.dish_id}>
                  <div className="cart-item-info">
                    <strong>{it.dish_name}</strong>
                    <small>₹{it.unit_price} · ~{it.eta_minutes}m</small>
                  </div>
                  <div className="qty-stepper">
                    <button onClick={() => updateQty(it.dish_id, it.quantity - 1)}>−</button>
                    <span>{it.quantity}</span>
                    <button onClick={() => updateQty(it.dish_id, it.quantity + 1)}>+</button>
                  </div>
                  <div className="cart-sub">₹{it.subtotal}</div>
                </div>
              ))}
            </div>
          )}

          <div className="cart-summary">
            <div className="sum-row">
              <span>Estimated ETA</span>
              <span>{cart.estimated_eta_minutes ? `~${cart.estimated_eta_minutes} min` : "—"}</span>
            </div>
            <div className="sum-row">
              <span>Profile Budget</span>
              <span className={cart.over_budget ? "text-warn" : "text-safe"}>
                ₹{profile.budget} {cart.over_budget ? "(exceeded)" : "✓"}
              </span>
            </div>
            <div className="sum-total">
              <span>Total</span>
              <strong>₹{cart.total || 0}</strong>
            </div>
          </div>

          <button
            className="btn-primary full"
            disabled={busy || !cart.items?.length}
            onClick={createPreview}
          >
            Preview & get confirmation ID
          </button>

          {preview && (
            <div className={`confirm-box ${preview.requires_extra_confirmation ? "warn" : ""}`}>
              <div className="confirm-head">
                <strong>Confirm Checkout</strong>
                <code>{preview.confirmation_id.slice(0, 8)}…</code>
              </div>
              <p className="muted">
                {preview.restaurant} · <strong>₹{preview.total}</strong> · ~{preview.eta_minutes}m
              </p>
              {preview.requires_extra_confirmation && (
                <label className="extra-check">
                  <input
                    type="checkbox"
                    checked={extraConfirmed}
                    onChange={(e) => setExtraConfirmed(e.target.checked)}
                  />
                  <span>I explicitly confirm this order exceeds ₹2,000.</span>
                </label>
              )}
              <button
                className="btn-primary full"
                disabled={busy || (preview.requires_extra_confirmation && !extraConfirmed)}
                onClick={() => placeOrder(preview, extraConfirmed)}
              >
                {preview.requires_extra_confirmation ? "Double-confirm & place" : "Yes, place order"}
              </button>
              <button className="btn-ghost full" onClick={() => setPreview(null)}>
                Cancel preview
              </button>
            </div>
          )}

          <div className="track-quick">
            <div className="side-label">TRACK BY ORDER ID</div>
            <div className="inline-input">
              <input
                value={trackInput}
                onChange={(e) => setTrackInput(e.target.value)}
                placeholder="Paste UUID…"
              />
              <button className="btn-secondary" onClick={() => trackOrder(trackInput)}>
                Go
              </button>
            </div>
          </div>
        </aside>
      </div>

      {/* Expandable Tool Trace Drawer (G1) */}
      {traceOpen && (
        <div className="trace-drawer">
          <div className="trace-head">
            <strong>Live MCP Tool-Call Trace</strong>
            <div>
              <button className="btn-ghost" onClick={() => setTraceLog([])}>Clear</button>
              <button className="icon-close" onClick={() => setTraceOpen(false)}>×</button>
            </div>
          </div>
          <div className="trace-body">
            {traceLog.length === 0 ? (
              <p className="muted">No tool calls recorded yet.</p>
            ) : (
              traceLog.map((t) => (
                <div className={`trace-item ${t.status}`} key={t.id}>
                  <div className="trace-item-top">
                    <code>{t.tool}</code>
                    <small>{t.latency_ms ? `${t.latency_ms}ms · ` : ""}{t.time}</small>
                  </div>
                  <span>{t.summary || t.status}</span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {authModalOpen && (
        <AuthModal
          onClose={() => setAuthModalOpen(false)}
          onAuthenticated={hydrateSession}
          initialProfile={profile}
        />
      )}

      {toast && (
        <div className={`toast ${toast.kind}`} onClick={() => setToast(null)}>
          {toast.text} <b>×</b>
        </div>
      )}
    </div>
  );
}
