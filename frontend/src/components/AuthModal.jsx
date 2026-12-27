import { useState } from "react";
import { apiRequest } from "../api";
import { IconClose } from "./Icons";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const ALLERGENS = ["peanut", "dairy", "gluten", "egg", "soy", "tree_nut", "shellfish"];

export function AuthModal({ onClose, onAuthenticated, initialProfile }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [diet, setDiet] = useState(initialProfile.diet || "veg");
  const [city, setCity] = useState(initialProfile.city || "Bengaluru");
  const [address, setAddress] = useState(initialProfile.address || "");
  const [budget, setBudget] = useState(initialProfile.budget || 500);
  const [allergens, setAllergens] = useState(initialProfile.allergens || []);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const data =
        mode === "login"
          ? await apiRequest("/auth/login", "", {
              method: "POST",
              body: JSON.stringify({ email, password }),
            })
          : await apiRequest("/auth/register", "", {
              method: "POST",
              body: JSON.stringify({
                email,
                password,
                diet,
                city,
                address,
                budget: Number(budget),
                allergens,
              }),
            });
      onAuthenticated(data.access_token, data.user);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h3>{mode === "login" ? "Sign in to Twiggy Genie" : "Create your account"}</h3>
            <p>Your carts, orders, and dietary guardrails stay strictly private.</p>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <IconClose size={16} />
          </button>
        </div>

        <div className="segmented">
          <button className={mode === "login" ? "active" : ""} onClick={() => setMode("login")}>
            Sign in
          </button>
          <button className={mode === "register" ? "active" : ""} onClick={() => setMode("register")}>
            Create account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-form">
          <div className="field">
            <label>Email address</label>
            <input
              type="email"
              required
              placeholder="name@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Password</label>
            <input
              type="password"
              required
              minLength={mode === "register" ? 8 : 1}
              placeholder={mode === "register" ? "Minimum 8 characters" : "Enter password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          {mode === "register" && (
            <>
              <div className="two-col">
                <div className="field">
                  <label>Diet</label>
                  <select value={diet} onChange={(e) => setDiet(e.target.value)}>
                    <option value="veg">Vegetarian</option>
                    <option value="jain">Jain</option>
                    <option value="eggetarian">Eggetarian</option>
                    <option value="nonveg">Non-vegetarian</option>
                  </select>
                </div>
                <div className="field">
                  <label>City</label>
                  <select value={city} onChange={(e) => setCity(e.target.value)}>
                    {CITIES.map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="two-col">
                <div className="field">
                  <label>Delivery address</label>
                  <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Street, area" />
                </div>
                <div className="field">
                  <label>Default budget (₹)</label>
                  <input type="number" min="50" value={budget} onChange={(e) => setBudget(e.target.value)} />
                </div>
              </div>
              <div className="field">
                <label>Blocked allergens</label>
                <div className="chip-row">
                  {ALLERGENS.map((a) => (
                    <button
                      type="button"
                      key={a}
                      className={`chip ${allergens.includes(a) ? "chip-danger" : ""}`}
                      onClick={() =>
                        setAllergens((prev) =>
                          prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
                        )
                      }
                    >
                      {a.replace("_", " ")}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}

          {error && <div className="form-error">{error}</div>}

          <button className="btn-primary full" type="submit" disabled={busy}>
            {busy ? "Please wait..." : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
      </div>
    </div>
  );
}
