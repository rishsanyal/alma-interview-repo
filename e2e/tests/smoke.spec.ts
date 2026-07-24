import { expect, test } from "@playwright/test";

const API_URL = process.env.API_URL ?? "http://localhost:8000";

/**
 * Chunk 2's acceptance test. There is no feature yet — what this proves is that
 * the topology works: the browser reaches `web`, `web` reaches `api` over the
 * compose network, and `api` reaches Postgres and Redis.
 *
 * Establishing this before any feature depends on it is the whole point of
 * chunk 2. When a chunk 6 test fails later, this one having passed is what says
 * the failure is the feature and not the plumbing.
 */
test.describe("stack smoke", () => {
  test("api liveness responds", async ({ request }) => {
    const response = await request.get(`${API_URL}/health`);

    expect(response.status()).toBe(200);
    expect(await response.json()).toMatchObject({ status: "ok", service: "alma-api" });
  });

  test("api readiness reports postgres and redis healthy", async ({ request }) => {
    const response = await request.get(`${API_URL}/health/ready`);

    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body.checks).toMatchObject({ postgres: "ok", redis: "ok" });
  });

  test("web renders and can reach the api server-side", async ({ page }) => {
    await page.goto("/");

    await expect(page.getByRole("heading", { name: "Alma" })).toBeVisible();
    // Proves container-to-container networking, not just that the page loaded.
    await expect(page.getByTestId("api-status")).toContainText("ok");
  });

  test("keyboard users get a skip link before anything else", async ({ page }) => {
    // Accessibility is a functional requirement here, not polish — persona
    // Miguel (knowledge/target-users.md). Asserting it from the first chunk
    // stops it becoming a chunk 9 retrofit.
    await page.goto("/");
    await page.keyboard.press("Tab");

    await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  });
});
