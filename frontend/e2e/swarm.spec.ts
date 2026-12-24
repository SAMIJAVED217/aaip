import { expect, test, type Page } from "@playwright/test";

const SHOTS = process.env.E2E_SCREENSHOT_DIR;

async function login(page: Page, email: string) {
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
  await page.locator("#email").fill(email);
  await page.locator("#password").fill("demo-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
}
const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };

test("several drones are planned live, checked and played back", async ({ page, browser }) => {
  await login(page, "operator@harborline.demo");
  const made = await page.request.post("/api/missions", {
    data: {
      name: "Browser team mission", objective_type: "infrastructure_inspection", objective: "Inspect the seawall service road for standing water",
      area_id: "AREA-COAST", planned_start: new Date(Date.now() + 3 * 3600_000).toISOString(), aircraft_id: "UAV-001", required_coverage_pct: 80,
    },
  });
  expect(made.status(), await made.text()).toBe(201);
  await page.goto(`/missions/${(await made.json()).id}`);
  const team = page.getByRole("group", { name: "Drones in the team" });
  await expect(team.getByRole("checkbox").first()).toBeDisabled();
  const third = team.getByRole("checkbox").nth(2);
  await third.check();
  await page.getByRole("button", { name: "Plan 3 drones" }).click();
  await expect(page.getByTestId("solver-log")).toContainText("ILP shared");
  await page.waitForTimeout(1500);
  await shot(page, "team-solving");
  await expect(page.getByText("Team plan ready")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/Map — Team plan — 3 drones/)).toBeVisible();
  await page.getByRole("slider", { name: "Time in the plan" }).fill("0");
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await expect(page.getByTestId("playback-clock")).not.toHaveText(/^0:00/);
  await page.waitForTimeout(6000);
  await shot(page, "team-playing");
  await expect(page.getByText("Closest pair at a similar height now").or(page.getByText("All drones are separated by height"))).toBeVisible();

  // the usual review applies: another person approves, then the simulation moves every drone
  await page.getByRole("row", { name: /Team plan/ }).getByRole("button", { name: "Select" }).click();
  await expect(page.getByText("Route selected")).toBeVisible();
  const url = `/api${new URL(page.url()).pathname}/transition`;
  expect((await page.request.post(url, { data: { action: "submit", note: "" } })).status()).toBe(200);
  const boss = await (await browser.newContext()).newPage();
  await login(boss, "supervisor@harborline.demo");
  expect((await boss.request.post(url, { data: { action: "approve", note: "" } })).status()).toBe(200);
  expect((await page.request.post(url, { data: { action: "start_simulation", note: "" } })).status()).toBe(200);
  await page.reload();
  await expect(page.getByText(/m high · battery/)).toHaveCount(3);
  await page.waitForTimeout(2500);
  await shot(page, "team-simulation");
});

test("3D MAPF Solver: reach, observe, return", async ({ page }) => {
  await login(page, "operator@harborline.demo");
  await page.getByRole("link", { name: "3D MAPF Solver" }).click();
  await page.getByRole("button", { name: "Run the solver" }).click();
  await expect(page.getByTestId("solver-log")).toContainText("observation posts");
  await page.waitForTimeout(2500);
  await shot(page, "lab-solving");
  await expect(page.getByText("checked: safe")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("lab-vehicle")).toHaveCount(6);
  await page.waitForTimeout(6000);
  await shot(page, "lab-observing");
  // the 3D picture moves with the plan, can follow one vehicle, and the flat map stays available
  const stage = page.getByTestId("lab-3d");
  await page.getByTestId("lab-vehicle").first().click();
  const before = await stage.screenshot();
  await page.waitForTimeout(1500);
  expect((await stage.screenshot()).equals(before)).toBe(false);
  await shot(page, "lab-follow");
  await page.getByRole("button", { name: "Flat map" }).click();
  await expect(page.getByTestId("lab-scene")).toBeVisible();
  await page.getByRole("button", { name: "3D view" }).click();
  await expect(stage.locator("canvas")).toBeVisible();
  const slider = page.getByRole("slider", { name: "Time in the plan" });
  await slider.press("End");
  await expect(page.getByTestId("observed")).toHaveText(/^(9\d|100)/);
});

test("3D MAPF Solver compares planners and shows conflicts without coordination", async ({ page }) => {
  await login(page, "operator@harborline.demo");
  await page.goto("/solver-lab");
  await page.locator("#lab-scenario").selectOption("busy");
  await page.locator("#lab-n").fill("4");
  for (const [method, seen] of [["ilp", "Proven"], ["sipp", "checked: safe"]] as const) {
    await page.locator("#lab-method").selectOption(method);
    await page.getByRole("button", { name: "Run the solver" }).click();
    await page.getByRole("button", { name: "Skip to result" }).click({ timeout: 4_000 }).catch(() => {}); // may already have finished
    await expect(page.getByText(seen, { exact: false }).first()).toBeVisible({ timeout: 40_000 });
  }
  await page.locator("#lab-method").selectOption("independent");
  await page.locator("#lab-n").fill("8");
  await page.getByRole("button", { name: "Run the solver" }).click();
  await expect(page.getByText(/\d+ conflicts/).first()).toBeVisible({ timeout: 60_000 });
  await shot(page, "lab-compare");
});

for (const [scenario, hint] of [["busy", "one car per place"], ["town", "weighing time against energy"], ["site", "opposite order"], ["observe", "No car waits"]] as const) {
  test(`3D MAPF Solver repairs conflicts: ${scenario}`, async ({ page }) => {
    await login(page, "operator@harborline.demo");
    await page.goto("/solver-lab");
    await page.locator("#lab-scenario").selectOption(scenario);
    await page.locator("#lab-method").selectOption("dtapp");
    await expect(page.getByText(hint)).toBeVisible();
    await page.getByRole("button", { name: "Run the solver" }).click();
    await page.getByRole("button", { name: "Skip to result" }).click({ timeout: 10_000 }).catch(() => {});
    await expect(page.getByText("checked: safe")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("solver-log")).toContainText("to repair");
    await expect(page.getByText(/^\d+ in \d+ rounds$/)).toBeVisible();
    await expect(page.getByTestId("lab-vehicle")).toHaveCount(6);
    await shot(page, `scenery-3d-${scenario}`);
    // the flat map shows the same place: scenery, observation posts and flown lanes
    await page.getByRole("button", { name: "Flat map" }).click();
    await expect(page.getByTestId("lab-scenery")).toBeVisible();
    await expect(page.getByTestId("lab-post")).toHaveCount(scenario === "observe" ? 12 : 0);
    await page.getByRole("slider", { name: "Time in the plan" }).press("End");
    if (scenario === "site") await expect.poll(() => page.getByTestId("lane-flown").count()).toBeGreaterThan(8);
    if (scenario === "observe") {
      await expect(page.getByTestId("observed")).toHaveText(/^(9\d|100)/);
    }
    await shot(page, `repair-${scenario}`);
  });
}

test("viewers don't get the 3D MAPF Solver", async ({ page }) => {
  await login(page, "viewer@harborline.demo");
  await expect(page.getByRole("link", { name: "3D MAPF Solver" })).toHaveCount(0);
  await page.goto("/solver-lab");
  await expect(page.getByText("Your role can't run the solver")).toBeVisible();
});

test("3D MAPF Solver plans and draws eighty flying cars", async ({ page }) => {
  await login(page, "operator@harborline.demo");
  await page.goto("/solver-lab");
  await page.locator("#lab-scenario").selectOption("town");
  await page.locator("#lab-n").fill("80");
  await page.getByRole("button", { name: "Run the solver" }).click();
  await page.getByRole("button", { name: "Skip to result" }).click({ timeout: 30_000 }).catch(() => {});
  await expect(page.getByText("checked: safe")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("lab-vehicle")).toHaveCount(80);
  await page.waitForTimeout(6000);
  await shot(page, "lab-eighty");
});

test("3D MAPF Solver repairs the conflicts of a hundred delivery drones", async ({ page }) => {
  await login(page, "operator@harborline.demo");
  await page.goto("/solver-lab");
  // every planner is listed; the ones that don't fit the mission are greyed out and say why
  const planners = page.locator("#lab-method option");
  await expect(planners).toHaveCount(5);
  await expect(planners.and(page.locator(":enabled"))).toHaveCount(3);
  await expect(planners.filter({ hasText: "Priority planning" })).toHaveText(/city deliveries only/);
  await page.locator("#lab-scenario").selectOption("city");
  await expect(page.locator("#lab-method")).toHaveValue("dtapp");
  await expect(planners.and(page.locator(":enabled"))).toHaveCount(3);
  await expect(planners.filter({ hasText: "Priority planning" })).not.toHaveText(/only/);
  await page.locator("#lab-n").fill("100");
  await page.getByRole("button", { name: "Run the solver" }).click();
  await expect(page.getByTestId("lab-3d")).toBeVisible();
  await page.waitForTimeout(6000);
  await shot(page, "city-solving");
  await page.getByRole("button", { name: "Skip to result" }).click({ timeout: 30_000 }).catch(() => {});
  await expect(page.getByText("checked: safe")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("solver-log")).toContainText("Repair round");
  await expect(page.getByText(/^[1-9]\d* in \d+ rounds$/)).toBeVisible();
  await expect(page.getByTestId("lab-vehicle")).toHaveCount(100);
  const slider = page.getByRole("slider", { name: "Time in the plan" });
  await slider.fill("55");
  await page.waitForTimeout(3000);
  await shot(page, "city-flying");
  await page.getByRole("button", { name: "Flat map" }).click();
  await expect(page.getByTestId("lab-scene").getByTestId("lab-vehicle")).toHaveCount(100);
  await shot(page, "city-map");
});
