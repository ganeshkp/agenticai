import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";

const heldClaim = {
  claim_id: "CLM-1003",
  summary: "Hospital visit abroad after a fall",
  story: "The customer fractured a wrist in Lisbon.",
  amount_claimed: 3800,
  incident_location: "Lisbon, Portugal",
  claim_type: "emergency_medical",
  status: "waiting_signoff",
  attempts: 1,
  decision: {
    decision: "approve",
    payout: 3750,
    rationale: "Covered under section 10.",
  },
  approved_by: null,
  approved_at: null,
  steps: ["Reviewing the claim and policy."],
};

const reply = (body: unknown, ok = true) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: ok ? 200 : 500,
      headers: { "Content-Type": "application/json" },
    }),
  );

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("shows the queue, decision and claim progress", async () => {
  vi.stubGlobal("fetch", vi.fn().mockReturnValue(reply([heldClaim])));
  render(<App />);
  expect(
    await screen.findByRole("heading", {
      name: "Hospital visit abroad after a fall",
    }),
  ).toBeDefined();
  expect(screen.getByText("Agent proposed approve · $3,750.00")).toBeDefined();
  expect(screen.getByText("Reviewing the claim and policy.")).toBeDefined();
});

it("saves a handler sign-off and refreshes claim state", async () => {
  const paid = {
    ...heldClaim,
    status: "in_progress",
    approved_by: "Dana Whitfield",
    decision: {
      ...heldClaim.decision,
      handler_action: "approve",
      handler_amount: 2400,
    },
  };
  const fetch = vi
    .fn()
    .mockReturnValueOnce(reply([heldClaim]))
    .mockReturnValueOnce(reply(paid))
    .mockReturnValueOnce(reply([paid]));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Handler sign-off required");
  fireEvent.change(screen.getByLabelText("Amount to pay (USD)"), {
    target: { value: "2400" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Approve payment" }));
  await screen.findByText(/Handler approved \$2,400.00/);
  expect(fetch).toHaveBeenNthCalledWith(
    2,
    "/api/claims/CLM-1003/signoff",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        handler: "Dana Whitfield",
        action: "approve",
        approved_amount: 2400,
      }),
    }),
  );
});

it("lets a handler reject a held payout", async () => {
  const rejected = {
    ...heldClaim,
    status: "decided",
    approved_by: "Dana Whitfield",
    decision: {
      ...heldClaim.decision,
      handler_action: "reject",
      handler_amount: 0,
    },
  };
  const fetch = vi
    .fn()
    .mockReturnValueOnce(reply([heldClaim]))
    .mockReturnValueOnce(reply(rejected))
    .mockReturnValueOnce(reply([rejected]));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Handler sign-off required");
  fireEvent.click(screen.getByRole("button", { name: "Reject payout" }));
  await screen.findByText(/Handler rejected the payout/);
  expect(fetch).toHaveBeenNthCalledWith(
    2,
    "/api/claims/CLM-1003/signoff",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        handler: "Dana Whitfield",
        action: "reject",
        approved_amount: 0,
      }),
    }),
  );
});

it("shows a clear error when the queue cannot load", async () => {
  vi.stubGlobal("fetch", vi.fn().mockReturnValue(reply({}, false)));
  render(<App />);
  expect(await screen.findByRole("alert", {}, { timeout: 2500 })).toBeDefined();
});

it("retries a queue request while the backend starts", async () => {
  const fetch = vi
    .fn()
    .mockRejectedValueOnce(new Error("Backend not ready"))
    .mockReturnValueOnce(reply([heldClaim]));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  expect(
    await screen.findByRole(
      "heading",
      {
        name: "Hospital visit abroad after a fall",
      },
      { timeout: 2500 },
    ),
  ).toBeDefined();
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("refreshes claim progress while the dashboard stays open", async () => {
  vi.useFakeTimers();
  const waitingClaim = { ...heldClaim, status: "in_progress" as const };
  const fetch = vi
    .fn()
    .mockReturnValueOnce(reply([waitingClaim]))
    .mockReturnValue(reply([heldClaim]));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  expect(screen.queryByText("Handler sign-off required")).toBeNull();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000);
  });
  expect(screen.getByText("Handler sign-off required")).toBeDefined();
});

it("shows a clear error when sign-off cannot be saved", async () => {
  const fetch = vi
    .fn()
    .mockReturnValueOnce(reply([heldClaim]))
    .mockReturnValueOnce(reply({}, false));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Handler sign-off required");
  fireEvent.click(screen.getByRole("button", { name: "Approve payment" }));
  expect(await screen.findByRole("alert")).toBeDefined();
});
