import { useState } from "react";
import { apiRequest } from "../api";

export function GroupPanel({ token, city, onCartMerged, notify }) {
  const [title, setTitle] = useState("Team Sprint Lunch");
  const [joinCode, setJoinCode] = useState("");
  const [group, setGroup] = useState(null);
  const [friendName, setFriendName] = useState("Aarav");
  const [dishId, setDishId] = useState("");
  const [sampleDishes, setSampleDishes] = useState([]);
  const [busy, setBusy] = useState(false);

  async function loadSampleDishes(restId = null) {
    try {
      let targetRestId = restId;
      if (!targetRestId) {
        const rests = await apiRequest(`/restaurants?city=${encodeURIComponent(city)}&open_only=true`, token);
        if (rests.length) targetRestId = rests[0].id;
      }
      if (!targetRestId) return;
      const menu = await apiRequest(`/restaurants/${targetRestId}/menu?safe_only=true`, token);
      setSampleDishes(menu.slice(0, 10));
      if (menu.length) setDishId(menu[0].id);
    } catch (e) {
      notify(e.message, "error");
    }
  }

  async function createGroup() {
    setBusy(true);
    try {
      const data = await apiRequest("/groups", token, {
        method: "POST",
        body: JSON.stringify({ title }),
      });
      setGroup(data);
      await loadSampleDishes(data.restaurant_id);
      notify(`Group order created! Share code ${data.code}`, "success");
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadGroup(codeToLoad = joinCode) {
    if (!codeToLoad.trim()) return;
    setBusy(true);
    try {
      const data = await apiRequest(`/groups/${encodeURIComponent(codeToLoad.trim().toUpperCase())}`, token);
      setGroup(data);
      await loadSampleDishes(data.restaurant_id);
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function addFriendItem() {
    if (!group || !dishId) return;
    setBusy(true);
    try {
      const data = await apiRequest(`/groups/${group.code}/items`, "", {
        method: "POST",
        body: JSON.stringify({
          dish_id: dishId,
          quantity: 1,
          added_by_name: friendName || "Friend",
        }),
      });
      setGroup(data);
      notify(`${friendName} added an item to ${group.code}!`, "success");
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function mergeToCart() {
    if (!group) return;
    setBusy(true);
    try {
      const cart = await apiRequest(`/groups/${group.code}/merge`, token, { method: "POST" });
      setGroup((g) => ({ ...g, status: "MERGED" }));
      onCartMerged(cart);
      notify("Group items merged into your cart! Ready to preview.", "success");
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel-section">
      <div className="section-head">
        <div>
          <div className="eyebrow-xs">BONUS FEATURE · COLLABORATIVE CART</div>
          <h2>Group Orders</h2>
          <p>Create a shared link so friends add dishes — host diet & allergen guardrails still apply automatically.</p>
        </div>
      </div>

      <div className="group-grid">
        <div className="card">
          <h4>Start a new group order</h4>
          <label>Group title</label>
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
          <button className="btn-primary full" disabled={busy || !token} onClick={createGroup}>
            Create shared link
          </button>
        </div>

        <div className="card">
          <h4>Join by share code</h4>
          <label>Code (e.g. TG-A1B2C3)</label>
          <div className="inline-input">
            <input value={joinCode} onChange={(e) => setJoinCode(e.target.value)} placeholder="TG-XXXXXX" />
            <button className="btn-secondary" disabled={busy} onClick={() => loadGroup()}>
              Join
            </button>
          </div>
        </div>
      </div>

      {group && (
        <div className="card group-active">
          <div className="group-top">
            <div>
              <span className="pill pill-accent">{group.status}</span>
              <h3>{group.title}</h3>
              <p className="muted">
                Share link: <code>{`${window.location.origin}/?group=${group.code}`}</code>
                {" · "}Code: <strong>{group.code}</strong>
              </p>
            </div>
            <div className="group-total">
              <small>{group.item_count} items</small>
              <strong>₹{group.total}</strong>
            </div>
          </div>

          {group.status === "OPEN" && (
            <div className="group-add-bar">
              <input
                value={friendName}
                onChange={(e) => setFriendName(e.target.value)}
                placeholder="Friend's name"
              />
              <select value={dishId} onChange={(e) => setDishId(e.target.value)}>
                {sampleDishes.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} (₹{d.price}) · {d.veg_type}
                  </option>
                ))}
              </select>
              <button className="btn-secondary" disabled={busy} onClick={addFriendItem}>
                + Add as friend
              </button>
            </div>
          )}

          {group.items.length === 0 ? (
            <div className="empty-inline">No items added yet. Try adding one as a friend above!</div>
          ) : (
            <div className="group-items">
              {group.items.map((it) => (
                <div className="group-item-row" key={it.id}>
                  <div>
                    <strong>{it.dish_name}</strong>
                    <small>Added by {it.added_by_name} · Qty {it.quantity}</small>
                  </div>
                  <strong>₹{it.subtotal}</strong>
                </div>
              ))}
            </div>
          )}

          {group.status === "OPEN" && group.items.length > 0 && (
            <button className="btn-primary full" disabled={busy} onClick={mergeToCart}>
              Merge group order into my cart →
            </button>
          )}
        </div>
      )}
    </div>
  );
}
