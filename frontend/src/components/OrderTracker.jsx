import { IconCheck, IconClock, IconRefresh } from "./Icons";

const STAGES = [
  { key: "PLACED", label: "Placed" },
  { key: "ACCEPTED", label: "Accepted" },
  { key: "PREPARING", label: "Preparing" },
  { key: "OUT_FOR_DELIVERY", label: "On the way" },
  { key: "DELIVERED", label: "Delivered" },
];

export function OrderTracker({ order, onAdvance, onCancel, onRefresh, busy }) {
  if (!order) return null;

  const isCancelled = order.status === "CANCELLED";
  const isDelivered = order.status === "DELIVERED";
  const curIdx = STAGES.findIndex((s) => s.key === order.status);
  const pct = isCancelled ? 0 : Math.max(0, (curIdx / (STAGES.length - 1)) * 100);

  return (
    <section className={`tracker ${isCancelled ? "is-cancelled" : isDelivered ? "is-delivered" : ""}`}>
      <div className="tracker-top">
        <div>
          <div className="tracker-eyebrow">
            <span className={isCancelled ? "dot dot-red" : isDelivered ? "dot dot-green" : "dot dot-live"} />
            {isCancelled ? "Order cancelled" : isDelivered ? "Order delivered" : "Live order tracking"}
          </div>
          <h3>{order.restaurant_name || order.restaurant || "Your Order"}</h3>
          <div className="tracker-meta">
            <code>{order.order_id?.slice(0, 8)}</code>
            <span>·</span>
            <strong>₹{order.total}</strong>
            {order.delivery_address && (
              <>
                <span>·</span>
                <span>{order.delivery_address}</span>
              </>
            )}
          </div>
        </div>
        <div className="tracker-eta">
          <span className="status-label">{order.status.replaceAll("_", " ")}</span>
          {!isCancelled && !isDelivered && order.remaining_eta_minutes > 0 && (
            <span className="eta-pill">
              <IconClock size={11} /> ~{order.remaining_eta_minutes} min
            </span>
          )}
        </div>
      </div>

      {!isCancelled ? (
        <div className="progress-track">
          <div className="progress-line">
            <div className="progress-fill" style={{ width: `${pct}%` }} />
          </div>
          <div className="progress-steps">
            {STAGES.map((stage, i) => {
              const done = curIdx > i || isDelivered;
              const current = curIdx === i && !isDelivered;
              return (
                <div
                  className={`p-step ${done ? "done" : ""} ${current ? "current" : ""}`}
                  key={stage.key}
                >
                  <span className="p-node">{done ? <IconCheck size={11} /> : i + 1}</span>
                  <span className="p-label">{stage.label}</span>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="tracker-cancel-note">This order was cancelled and will not be delivered.</div>
      )}

      <div className="tracker-actions">
        {!isCancelled && !isDelivered && (
          <button className="btn-soft" disabled={busy} onClick={() => onAdvance(order.order_id)}>
            Advance stage
          </button>
        )}
        <button className="btn-ghost-sm" disabled={busy} onClick={() => onRefresh(order.order_id)}>
          <IconRefresh size={12} /> Refresh
        </button>
        {order.can_cancel && (
          <button className="btn-danger-sm" disabled={busy} onClick={() => onCancel(order.order_id)}>
            Cancel order
          </button>
        )}
      </div>
    </section>
  );
}
