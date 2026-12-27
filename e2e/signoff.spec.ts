import { expect, test } from "@playwright/test";

test("handler sign-off reaches the agent service", async ({
  page,
  request,
}) => {
  await request.post("http://127.0.0.1:8010/api/claims/CLM-1003/start");
  const decision = await request.post(
    "http://127.0.0.1:8010/api/claims/CLM-1003/decision",
    {
      data: {
        decision: "approve",
        payout: 3750,
        rationale: "Covered under section 10.",
      },
    },
  );
  expect(decision.ok()).toBeTruthy();

  await page.goto("/");
  await page.getByRole("button", { name: /CLM-1003/ }).click();
  await expect(page.getByText("Handler sign-off required")).toBeVisible();
  await page.getByRole("button", { name: "Sign off payout" }).click();
  await expect(page.getByText(/Signed off by Dana Whitfield/)).toBeVisible();
  await expect
    .poll(async () => {
      const response = await request.get("http://127.0.0.1:8003/received");
      return (await response.json()) as {
        claim_id: string;
        handler: string;
      }[];
    })
    .toContainEqual({ claim_id: "CLM-1003", handler: "Dana Whitfield" });
});
