import { IconClock, IconPlus, IconShield, IconStar } from "./Icons";

function spiceLabel(level) {
  const n = Number(level || 0);
  if (n <= 0) return "Mild";
  if (n <= 2) return "Medium";
  if (n <= 3) return "Warm";
  return "Spicy";
}

export function DishCard({ dish, onAdd, busy, compact = false }) {
  const vegClass =
    dish.veg_type === "veg" ? "veg" : dish.veg_type === "egg" ? "egg" : "nonveg";
  const spice = Math.max(0, Math.min(5, Number(dish.spice_level || 0)));
  const blocked = dish.safe_for_user === false;

  return (
    <div className={`dish-card ${compact ? "compact" : ""} ${blocked ? "is-blocked" : ""}`}>
      <div className="dish-top">
        <div className="dish-tags">
          <span className={`fssai ${vegClass}`} title={dish.veg_type}>
            <span />
          </span>
          {dish.jain_friendly && <span className="tag tag-safe">Jain</span>}
          <span className="spice-meter" title={`Spice: ${spiceLabel(spice)} (${spice}/5)`}>
            {[1, 2, 3, 4, 5].map((i) => (
              <i key={i} className={i <= spice ? "on" : ""} />
            ))}
          </span>
        </div>
        <span className="dish-price">₹{dish.price}</span>
      </div>

      <h4 className="dish-title">{dish.name}</h4>

      <div className="dish-meta">
        <span className="meta-item rating">
          <IconStar size={11} /> {Number(dish.rating).toFixed(1)}
        </span>
        <span className="meta-sep">·</span>
        <span className="meta-item">
          <IconClock size={11} /> {dish.eta_minutes ? `${dish.eta_minutes} min` : `${dish.prep_minutes} min`}
        </span>
        {dish.restaurant_name && !compact && (
          <>
            <span className="meta-sep">·</span>
            <span className="meta-rest">{dish.restaurant_name}</span>
          </>
        )}
      </div>

      {compact && dish.restaurant_name && (
        <div className="dish-rest-line">{dish.restaurant_name}</div>
      )}

      {(dish.allergens || []).length > 0 && (
        <div className="dish-allergens">
          {dish.allergens.map((a) => (
            <span className="tag tag-amber" key={a}>
              {a.replace("_", " ")}
            </span>
          ))}
        </div>
      )}

      {blocked ? (
        <div className="dish-blocked" title={dish.blocked_reason}>
          <IconShield size={12} /> Blocked by profile
        </div>
      ) : (
        <button className="btn-add" disabled={busy} onClick={() => onAdd(dish)}>
          <IconPlus size={12} /> Add
        </button>
      )}
    </div>
  );
}
