import { useEffect, useState } from "react";
import "./App.css";

interface Decision {
  decision: "approve" | "decline" | "refer";
  payout: number;
  rationale: string;
  handler_action?: "approve" | "reject";
  handler_amount?: number;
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

function useQueuePolling(onUpdate: (rows: Claim[]) => void) {
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;

    async function pollQueue() {
      try {
        const response = await fetch("/api/claims");
        if (response.ok) {
          const rows = (await response.json()) as Claim[];
          if (active) onUpdate(rows);
        }
      } catch {
        // Keep the last queue visible through brief backend interruptions.
      }
      if (active) timer = setTimeout(() => void pollQueue(), 1000);
    }

    timer = setTimeout(() => void pollQueue(), 1000);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [onUpdate]);
}

function handlerReview(claim: Claim): string {
  if (!claim.approved_by) return "";
  if (claim.decision?.handler_action === "reject") {
    return `Handler rejected the payout · Reviewed by ${claim.approved_by}`;
  }
  if (claim.decision?.handler_action === "approve") {
    const amount = claim.decision.handler_amount ?? claim.decision.payout;
    return `Handler approved ${money(amount)} · ${claim.approved_by}`;
  }
  return `Signed off by ${claim.approved_by}`;
}

interface ClaimDetailsProps {
  readonly claim: Claim;
  readonly handler: string;
  readonly approvedAmount: number | null;
  readonly saving: boolean;
  readonly onHandlerChange: (handler: string) => void;
  readonly onApprovedAmountChange: (amount: number | null) => void;
  readonly onSignOff: (action: "approve" | "reject") => void;
}

function DecisionSummary({ claim }: { readonly claim: Claim }) {
  if (!claim.decision) return null;
  return (
    <article className="decision-card">
      <p className="eyebrow">AGENT DECISION</p>
      <h3>
        Agent proposed {claim.decision.decision} ·{" "}
        {money(claim.decision.payout)}
      </h3>
      <p>{claim.decision.rationale}</p>
      {claim.approved_by && (
        <p className="approval-record">
          {handlerReview(claim)}
          {claim.approved_at &&
            ` · ${new Date(claim.approved_at).toLocaleString("en-US")}`}
        </p>
      )}
    </article>
  );
}

function ProgressSummary({ claim }: { readonly claim: Claim }) {
  if (claim.steps.length === 0) return null;
  return (
    <article className="content-card">
      <h3>Work so far</h3>
      <ol className="steps">
        {claim.steps.map((step, index) => (
          <li key={`${String(index)}-${step}`}>{step}</li>
        ))}
      </ol>
    </article>
  );
}

function SignoffPanel(props: ClaimDetailsProps) {
  const { claim, handler, approvedAmount, saving, onHandlerChange } = props;
  if (claim.status !== "waiting_signoff") return null;
  return (
    <article className="signoff-card">
      <h3>Handler sign-off required</h3>
      <p>
        The agent proposed {money(claim.decision?.payout ?? 0)}. Approve that
        amount, enter another amount, or reject the payout.
      </p>
      <label htmlFor="handler">Handler</label>
      <input
        id="handler"
        value={handler}
        onChange={(event) => {
          onHandlerChange(event.target.value);
        }}
      />
      <label htmlFor="approved-amount">Amount to pay (USD)</label>
      <input
        id="approved-amount"
        type="number"
        min="0.01"
        step="0.01"
        value={approvedAmount ?? claim.decision?.payout ?? 0}
        onChange={(event) => {
          props.onApprovedAmountChange(Number(event.target.value));
        }}
      />
      <button
        className="primary-button"
        disabled={
          saving ||
          !handler.trim() ||
          (approvedAmount ?? claim.decision?.payout ?? 0) <= 0
        }
        onClick={() => {
          props.onSignOff("approve");
        }}
      >
        {saving ? "Saving…" : "Approve payment"}
      </button>
      <button
        className="reject-button"
        disabled={saving || !handler.trim()}
        onClick={() => {
          props.onSignOff("reject");
        }}
      >
        Reject payout
      </button>
    </article>
  );
}

function ClaimDetails(props: ClaimDetailsProps) {
  const { claim } = props;
  return (
    <section className="claim-panel" aria-label="Claim details">
      <div className="claim-heading">
        <div>
          <p className="eyebrow">
            {claim.claim_id} · {claim.claim_type}
          </p>
          <h2>{claim.summary}</h2>
        </div>
        <span className={`status status-${claim.status}`}>
          {statusLabels[claim.status]}
        </span>
      </div>

      <div className="facts">
        <div>
          <span>Claimed</span>
          <strong>{money(claim.amount_claimed)}</strong>
        </div>
        <div>
          <span>Location</span>
          <strong>{claim.incident_location}</strong>
        </div>
        <div>
          <span>Attempt</span>
          <strong>{claim.attempts}</strong>
        </div>
      </div>

      <article className="content-card">
        <h3>Customer story</h3>
        <p>{claim.story}</p>
      </article>

      <DecisionSummary claim={claim} />
      <ProgressSummary claim={claim} />
      <SignoffPanel {...props} />
    </section>
  );
}

export function App() {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [handler, setHandler] = useState("Dana Whitfield");
  const [approvedAmount, setApprovedAmount] = useState<number | null>(null);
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

  useQueuePolling(setClaims);

  const selected = claims.find((claim) => claim.claim_id === selectedId);

  async function signOff(action: "approve" | "reject") {
    if (!selected) return;
    setSaving(true);
    setError("");
    try {
      const response = await fetch(`/api/claims/${selected.claim_id}/signoff`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          handler,
          action,
          approved_amount:
            action === "approve"
              ? (approvedAmount ?? selected.decision?.payout ?? 0)
              : 0,
        }),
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
                setApprovedAmount(null);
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
          <ClaimDetails
            claim={selected}
            handler={handler}
            approvedAmount={approvedAmount}
            saving={saving}
            onHandlerChange={setHandler}
            onApprovedAmountChange={setApprovedAmount}
            onSignOff={(action) => void signOff(action)}
          />
        ) : (
          <section className="claim-panel empty-state">
            <h2>No claims found</h2>
          </section>
        )}
      </div>
    </main>
  );
}
