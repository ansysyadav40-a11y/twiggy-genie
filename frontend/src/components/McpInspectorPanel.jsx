import { useEffect, useState } from "react";
import { apiRequest } from "../api";
import { IconCopy, IconShield } from "./Icons";

export function McpInspectorPanel({ token, notify }) {
  const [info, setInfo] = useState(null);
  const [evalReport, setEvalReport] = useState(null);

  useEffect(() => {
    apiRequest("/mcp/info", "").then(setInfo).catch(() => {});
    apiRequest("/eval/latest", "").then(setEvalReport).catch(() => {});
  }, []);

  const mcpUrl = `${window.location.origin}/mcp`;
  const claudeConfig = JSON.stringify(
    {
      mcpServers: {
        "twiggy-genie": {
          url: mcpUrl,
          headers: {
            Authorization: `Bearer ${token ? token.slice(0, 28) + "..." : "<TOKEN>"}`,
          },
        },
      },
    },
    null,
    2
  );

  function copy(text, label) {
    navigator.clipboard?.writeText(text);
    notify(`Copied ${label}`, "success");
  }

  return (
    <div className="view-stack">
      <div className="view-head">
        <div>
          <div className="eyebrow">REMOTE STREAMABLE HTTP · MCP</div>
          <h2>MCP Server & Security</h2>
          <p>Connect Claude Desktop, Cursor, or MCP Inspector with a per-user bearer token.</p>
        </div>
      </div>

      {evalReport && (
        <div className="stats-grid">
          <div className="stat-card">
            <span className="stat-label">Task success</span>
            <strong>{evalReport.task_success_rate_percent}%</strong>
            <small>{evalReport.passed} / {evalReport.total_tests} checks passed</small>
          </div>
          <div className="stat-card stat-safe">
            <span className="stat-label">Constraint violations</span>
            <strong>{evalReport.constraint_violations}</strong>
            <small>Allergen, diet & injection traps</small>
          </div>
          <div className="stat-card">
            <span className="stat-label">Avg tool calls</span>
            <strong>{evalReport.average_tool_calls}</strong>
            <small>{evalReport.mode}</small>
          </div>
          <div className="stat-card">
            <span className="stat-label">Latency (avg / p95)</span>
            <strong>{Math.round(evalReport.average_latency_ms)} ms</strong>
            <small>p95 {Math.round(evalReport.p95_latency_ms || 0)} ms</small>
          </div>
        </div>
      )}

      <div className="surface-card">
        <div className="card-row">
          <div>
            <h4>Client configuration</h4>
            <p className="muted-sm">Endpoint <code>{mcpUrl}</code> · Bearer auth per user</p>
          </div>
          <div className="btn-row">
            {token && (
              <button className="btn-ghost-sm" onClick={() => copy(token, "bearer token")}>
                <IconCopy size={12} /> Copy token
              </button>
            )}
            <button className="btn-soft" onClick={() => copy(claudeConfig, "MCP config")}>
              <IconCopy size={12} /> Copy JSON
            </button>
          </div>
        </div>
        <pre className="code-box">{claudeConfig}</pre>
      </div>

      <div className="surface-card">
        <div className="card-row">
          <h4>Exposed tools ({info?.tool_count || 0})</h4>
          <span className="tag tag-safe">
            <IconShield size={11} /> Guardrails active
          </span>
        </div>
        <div className="tool-grid">
          {(info?.tools || []).map((t) => (
            <div className={`tool-item ${t.required_contract ? "core" : ""}`} key={t.name}>
              <div className="tool-item-head">
                <code>{t.name}</code>
                <span className={`tag ${t.required_contract ? "tag-safe" : "tag-neutral"}`}>
                  {t.required_contract ? "Required" : "Extra"}
                </span>
              </div>
              <p>{t.description}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
