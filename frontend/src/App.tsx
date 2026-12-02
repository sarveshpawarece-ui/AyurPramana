import { useCallback, useEffect, useState } from "react";
import { VidyarthiQaPanel } from "./components/VidyarthiQaPanel";
import { ApiClientError, fetchHealth, getApiBaseUrl } from "./services/api";
import type { HealthResponse } from "./types/api";

type ConnectionState =
  | { kind: "loading" }
  | { kind: "connected"; data: HealthResponse }
  | { kind: "error"; message: string; statusCode?: number };

interface ModuleCard {
  name: string;
  badge: string;
  badgeVariant: "priority" | "planned";
  audience: string;
  description: string;
}

const MODULES: ModuleCard[] = [
  {
    name: "Vidyarthi Mode",
    badge: "MVP Development Priority",
    badgeVariant: "priority",
    audience: "Ayurveda Students & Researchers",
    description:
      "Planned for verse-level Q&A, cross-text classical comparisons, source-backed explanations, and evidence-aware abstention.",
  },
  {
    name: "Vaidya Copilot",
    badge: "Planned",
    badgeVariant: "planned",
    audience: "Qualified Practitioners",
    description:
      "Planned for structured clinical intake, Samprapti hypotheses, deterministic safety checks, and dual-coded summaries.",
  },
  {
    name: "Lokasvasthya Mode",
    badge: "Planned",
    badgeVariant: "planned",
    audience: "Public Wellness Seekers",
    description:
      "Planned for source-backed Dinacharya, Ritucharya, and wellness education without diagnosis or autonomous prescribing.",
  },
];

export function App() {
  const [connection, setConnection] = useState<ConnectionState>({ kind: "loading" });

  const checkHealth = useCallback(async () => {
    setConnection({ kind: "loading" });
    try {
      const data = await fetchHealth();
      setConnection({ kind: "connected", data });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setConnection({
          kind: "error",
          message: err.message,
          statusCode: err.statusCode,
        });
      } else {
        setConnection({
          kind: "error",
          message: "Unexpected error while checking backend health.",
        });
      }
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  return (
    <div className="page">
      <header className="hero">
        <p className="eyebrow">Team TECHHBUDDIES · Foundation Milestone</p>
        <h1>AyurPramana</h1>
        <p className="slogan">EVERY CLAIM CARRIES ITS PRAMANA.</p>
        <p className="subtitle">
          Evidence retrieval and safety pipeline infrastructure implemented; verified
          answers remain gated pending approved sources and clinical configuration.
        </p>
      </header>

      <main className="content">
        <VidyarthiQaPanel />

        <section className="status-panel" aria-live="polite">
          <div className="status-header">
            <div>
              <h2>Backend Connectivity Status</h2>
              <p className="muted">
                Target: <code>{getApiBaseUrl()}/api/v1/health</code>
              </p>
            </div>
            <button
              type="button"
              className="refresh-btn"
              onClick={() => void checkHealth()}
              disabled={connection.kind === "loading"}
            >
              {connection.kind === "loading" ? "Checking..." : "Re-check"}
            </button>
          </div>

          {connection.kind === "loading" && (
            <div className="status-box status-loading">
              <span className="dot" />
              <span>Checking backend health endpoint...</span>
            </div>
          )}

          {connection.kind === "connected" && (
            <div className="status-box status-ok">
              <div className="status-title">
                <span className="dot" />
                <strong>Connected</strong>
              </div>
              <dl className="health-grid">
                <div>
                  <dt>Application</dt>
                  <dd>{connection.data.app_name}</dd>
                </div>
                <div>
                  <dt>API Status</dt>
                  <dd>{connection.data.status}</dd>
                </div>
                <div>
                  <dt>Version</dt>
                  <dd>{connection.data.version}</dd>
                </div>
                <div>
                  <dt>Environment</dt>
                  <dd>{connection.data.environment}</dd>
                </div>
              </dl>
            </div>
          )}

          {connection.kind === "error" && (
            <div className="status-box status-error">
              <div className="status-title">
                <span className="dot" />
                <strong>
                  {connection.statusCode
                    ? `Backend Error (HTTP ${connection.statusCode})`
                    : "Backend Unreachable"}
                </strong>
              </div>
              <p className="error-detail">{connection.message}</p>
            </div>
          )}
        </section>

        <section className="modules-section">
          <h2>Planned System Modules</h2>
          <p className="muted">
            Module boundaries are defined in the architecture; AI inference, RAG, safety
            rules, and the Ayurveda corpus are not implemented yet.
          </p>
          <div className="modules-grid">
            {MODULES.map((mod) => (
              <article key={mod.name} className="module-card">
                <div className="module-card-top">
                  <h3>{mod.name}</h3>
                  <span
                    className={`badge ${
                      mod.badgeVariant === "priority" ? "badge-priority" : "badge-planned"
                    }`}
                  >
                    {mod.badge}
                  </span>
                </div>
                <p className="module-audience">{mod.audience}</p>
                <p className="module-desc">{mod.description}</p>
              </article>
            ))}
          </div>
        </section>
      </main>

      <footer className="footer">
        <p>
          AyurPramana Foundation Shell · Not a clinical or diagnostic tool. No classical
          corpus or AI inference is active in this build.
        </p>
      </footer>
    </div>
  );
}

export default App;
