import { useEffect, useState } from "react";
import "./App.css";

interface Decision {
  decision: "approve" | "decline" | "refer";
  payout: number;
  rationale: string;
}

interface Claim {
  claim_id: string;
  summary: string;
  story: string;
  amount_claimed: number;
  incident_location: string;
  claim_type: string;
  status: "waiting" | "in_progress" | "waiting_signoff" | "decided";
  attempts: number;
  decision: Decision | null;
  approved_by: string | null;
  approved_at: string | null;
  steps: string[];
}

const statusLabels: Record<Claim["status"], string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_signoff: "Waiting for sign-off",
  decided: "Decided",
};

const money = (amount: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
  }).format(amount);

async function loadQueue(): Promise<Claim[]> {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    try {
      const response = await fetch("/api/claims");
      if (!response.ok) throw new Error("Claims could not be loaded.");
      return (await response.json()) as Claim[];
    } catch (error) {
      if (attempt === 7) throw error;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
  throw new Error("Claims could not be loaded.");
}

export function App() {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [handler, setHandler] = useState("Dana Whitfield");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function refresh() {
    setClaims(await loadQueue());
  }

  useEffect(() => {
    let active = true;
    async function loadClaims() {
      try {
        const rows = await loadQueue();
        if (active) {
          setClaims(rows);
          if (rows.length > 0) setSelectedId(rows[0].claim_id);
        }
      } catch {
        if (active) setError("Claims could not be loaded.");
      }
    }
    void loadClaims();
    return () => {
      active = false;
    };
  }, []);

  const selected = claims.find((claim) => claim.claim_id === selectedId);

  async function signOff() {
    if (!selected) return;
    setSaving(true);
    setError("");
    try {
      const response = await fetch(`/api/claims/${selected.claim_id}/signoff`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ handler }),
      });
      if (!response.ok) throw new Error("Sign-off could not be saved.");
      await refresh();
    } catch {
      setError("Sign-off could not be saved. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <div>
          <p className="eyebrow">UNDERCOVER TRAVEL INSURANCE</p>
          <h1>Claims desk</h1>
        </div>
        <p className="queue-count">{claims.length} claims in queue</p>
      </header>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="workspace">
        <section className="queue" aria-label="Claims queue">
          <div className="section-heading">
            <h2>Queue</h2>
            <span>
              {claims.filter((claim) => claim.status !== "decided").length} open
            </span>
          </div>
          {claims.map((claim) => (
            <button
              className={`queue-item ${selectedId === claim.claim_id ? "selected" : ""}`}
              key={claim.claim_id}
              onClick={() => {
                setSelectedId(claim.claim_id);
              }}
              type="button"
            >
              <span className="queue-item-top">
                <strong>{claim.claim_id}</strong>
                <span className={`status status-${claim.status}`}>
                  {statusLabels[claim.status]}
                </span>
              </span>
              <span className="claim-summary">{claim.summary}</span>
              <span className="claim-amount">
                Claimed {money(claim.amount_claimed)}
              </span>
            </button>
          ))}
        </section>

        {selected ? (
          <section className="claim-panel" aria-label="Claim details">
            <div className="claim-heading">
              <div>
                <p className="eyebrow">
                  {selected.claim_id} · {selected.claim_type}
                </p>
                <h2>{selected.summary}</h2>
              </div>
              <span className={`status status-${selected.status}`}>
                {statusLabels[selected.status]}
              </span>
            </div>

            <div className="facts">
              <div>
                <span>Claimed</span>
                <strong>{money(selected.amount_claimed)}</strong>
              </div>
              <div>
                <span>Location</span>
                <strong>{selected.incident_location}</strong>
              </div>
              <div>
                <span>Attempt</span>
                <strong>{selected.attempts}</strong>
              </div>
            </div>

            <article className="content-card">
              <h3>Customer story</h3>
              <p>{selected.story}</p>
            </article>

            {selected.decision && (
              <article className="decision-card">
                <p className="eyebrow">AGENT DECISION</p>
                <h3>
                  {selected.decision.decision} ·{" "}
                  {money(selected.decision.payout)}
                </h3>
                <p>{selected.decision.rationale}</p>
                {selected.approved_by && (
                  <p className="approval-record">
                    Signed off by {selected.approved_by}
                    {selected.approved_at &&
                      ` · ${new Date(selected.approved_at).toLocaleString("en-US")}`}
                  </p>
                )}
              </article>
            )}

            {selected.steps.length > 0 && (
              <article className="content-card">
                <h3>Work so far</h3>
                <ol className="steps">
                  {selected.steps.map((step, index) => (
                    <li key={`${String(index)}-${step}`}>{step}</li>
                  ))}
                </ol>
              </article>
            )}

            {selected.status === "waiting_signoff" && (
              <article className="signoff-card">
                <h3>Handler sign-off required</h3>
                <p>
                  The payout is over $1,000. Sign off to let the agent finish
                  payment.
                </p>
                <label htmlFor="handler">Handler</label>
                <input
                  id="handler"
                  value={handler}
                  onChange={(event) => {
                    setHandler(event.target.value);
                  }}
                />
                <button
                  className="primary-button"
                  disabled={saving || !handler.trim()}
                  onClick={() => {
                    void signOff();
                  }}
                >
                  {saving ? "Saving…" : "Sign off payout"}
                </button>
              </article>
            )}
          </section>
        ) : (
          <section className="claim-panel empty-state">
            <h2>No claims found</h2>
          </section>
        )}
      </div>
    </main>
  );
}
