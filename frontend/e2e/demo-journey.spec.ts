import { expect, test, type Browser, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

// The 12-step demonstration journey from the build brief, executed in a real browser against
// the running stack with the fictional seed data. Screenshots go to docs/screenshots/.

const SHOTS = process.env.E2E_SCREENSHOT_DIR ?? path.resolve(__dirname, "../../docs/screenshots");
fs.mkdirSync(SHOTS, { recursive: true });
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });

async function login(browser: Browser, email: string): Promise<Page> {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
  await page.locator("#email").fill(email);
  await page.locator("#password").fill("demo-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  return page;
}

test.describe.configure({ mode: "serial" });

let analyst: Page;
let operator: Page;
let supervisor: Page;
let missionUrl = "";

test.beforeAll(async ({ browser }) => {
  analyst = await login(browser, "analyst@harborline.demo");
  operator = await login(browser, "operator@harborline.demo");
  supervisor = await login(browser, "supervisor@harborline.demo");
});

test("unauthenticated users are redirected to sign in", async ({ browser }) => {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/missions");
  await page.waitForURL(/\/login/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("1. open the overview dashboard", async () => {
  await analyst.goto("/");
  await expect(analyst.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(analyst.getByText("Open alerts")).toBeVisible();
  await expect(analyst.getByText("Fixed Camera North (seawall)").first()).toBeVisible();
  await expect(analyst.locator("[data-testid=ops-map] .leaflet-container")).toBeVisible();
  await shot(analyst, "01-overview");
});

test("2. select the fictional facility on the map", async () => {
  await analyst.goto("/operational-picture");
  await expect(analyst.locator("[data-testid=ops-map] .leaflet-container")).toBeVisible();
  await analyst.getByLabel("Monitored area", { exact: true }).selectOption({ label: "Area 3" });
  await expect(analyst.getByText(/observations · \d+ events in view/)).toBeVisible();
  await analyst.getByLabel("Search", { exact: true }).fill("OBS-1047");
  await analyst.getByRole("button", { name: "Go" }).click();
  await analyst.getByRole("button", { name: "Observation OBS-1047" }).click();
  await expect(analyst.getByRole("heading", { name: /Thermal pass: no heat signature/ })).toBeVisible();
  await expect(analyst.getByText("reports absence").first()).toBeVisible();
  // clicking map markers opens the matching record
  await analyst.getByRole("button", { name: "Clear search" }).click();
  await analyst.locator("path.obs-OBS-1046").dispatchEvent("click");
  await expect(analyst.getByRole("heading", { name: "Smoke seen near inverter row C" })).toBeVisible();
  await analyst.locator("path.event-EVT-203").dispatchEvent("click");
  await expect(analyst.getByRole("heading", { name: "Smoke report at inverter row C" })).toBeVisible();
  await analyst.locator(".drone-icon", { hasText: "001" }).dispatchEvent("click");
  await expect(analyst.getByRole("heading", { name: /UAV-001/ })).toBeVisible();
  await shot(analyst, "02-operational-picture");
});

test("3. review drone and sensor status", async () => {
  await analyst.goto("/fleet");
  await expect(analyst.getByRole("heading", { name: "Drone & Sensor Fleet" })).toBeVisible();
  const row = analyst.locator("tr", { hasText: "Fixed Camera North (seawall)" });
  await expect(row.getByText("Stale")).toBeVisible();
  await expect(analyst.locator("tr", { hasText: "Regional fire-service feed" }).getByText("Unavailable")).toBeVisible();
  await row.click();
  await expect(analyst.getByText("simulated outage").first()).toBeVisible();
  await shot(analyst, "03-fleet-and-sources");
  await analyst.keyboard.press("Escape");
});

test("4. open (create) a new observation", async () => {
  await analyst.goto("/events");
  await analyst.getByRole("button", { name: "New observation" }).click();
  const dlg = analyst.getByRole("dialog");
  await dlg.getByLabel("Category").selectOption("flooding");
  await dlg.getByLabel("Title").fill("E2E: water pooling beside the intake pump house");
  await dlg.getByLabel(/^Area/).selectOption({ label: "Area 2 — Coastal Intake & Seawall" });
  await dlg.getByRole("button", { name: "Create observation" }).click();
  await analyst.waitForURL(/\/observations\/OBS-/);
  await expect(analyst.getByRole("heading", { name: /E2E: water pooling/ })).toBeVisible();
  await expect(analyst.getByText("Unverified report — treat as a lead")).toBeVisible();
  await shot(analyst, "04-new-observation");
});

test("5. compare two aerial images", async () => {
  await analyst.goto("/insights");
  await analyst.getByLabel("Before image").selectOption("IMG-COAST-T72");
  await analyst.getByLabel("After image").selectOption("IMG-COAST-T46");
  await analyst.getByRole("button", { name: "Run comparison" }).click();
  await analyst.waitForURL(/\/insights\/comparisons\/CMP-/, { timeout: 60_000 });
  await expect(analyst.getByText(/Findings \(\d+\)/)).toBeVisible();
  await expect(analyst.getByText("Computed (OpenCV)").first()).toBeVisible();
  await shot(analyst, "05-image-comparison");
});

test("6. review detected changes and uncertainty", async () => {
  await analyst.getByLabel("Before/after slider").fill("25");
  await expect(analyst.getByText("Not provided — pixel differencing has no calibrated confidence")).toBeVisible();
  await analyst.getByRole("button", { name: "Difference heatmap" }).click();
  await expect(analyst.getByText(/Lab-space difference/)).toBeVisible();
  await analyst.getByRole("button", { name: "Slider" }).click();
  await analyst.getByRole("button", { name: /Region 1:/ }).click();
  await expect(analyst.getByText("Original machine result (immutable)")).toBeVisible();
  await shot(analyst, "06-change-review-uncertainty");
});

test("7. inspect a conflicting report", async () => {
  await analyst.goto("/events?tab=conflicts");
  await expect(analyst.getByText("Smoke report at inverter row C").first()).toBeVisible();
  await analyst.goto("/events/EVT-203");
  await expect(analyst.getByText(/Contradicting evidence \(\d+\)/)).toBeVisible();
  await expect(analyst.getByText("Thermal pass: no heat signature or smoke at inverter row C")).toBeVisible();
  await expect(analyst.getByText(/does not decide which is correct/)).toBeVisible();
  await shot(analyst, "07-conflicting-report");
});

test("8. create a simulated observation mission", async () => {
  await operator.goto("/missions/new");
  await operator.locator("#name").fill("E2E seawall follow-up inspection");
  await operator.locator("#objective").fill("Re-inspect the service road and culvert D-2 after debris clearing");
  await operator.getByRole("button", { name: "Next" }).click();
  await operator.locator("#area_id").selectOption("AREA-COAST");
  await operator.getByRole("button", { name: "Next" }).click();
  await operator.locator("#aircraft_id").selectOption("UAV-001");
  await operator.getByRole("button", { name: "Next" }).click();
  await expect(operator.getByText(/Operational restrictions configured/)).toBeVisible();
  await operator.getByRole("button", { name: "Next" }).click();
  await operator.locator("#reviewer_id").selectOption("USR-SUPER");
  await shot(operator, "08a-mission-wizard-review");
  await operator.getByRole("button", { name: "Create draft & simulate routes" }).click();
  await operator.waitForURL(/\/missions\/MSN-/, { timeout: 60_000 });
  missionUrl = operator.url();
  await expect(operator.getByText("SIMULATION ONLY").first()).toBeVisible();
  await shot(operator, "08-mission-created");
});

test("9. compare candidate routes and battery estimates; approve; simulate", async () => {
  await expect(operator.getByText("Candidate route comparison (simulated)")).toBeVisible();
  await expect(operator.getByText("Battery used (band)")).toBeVisible();
  await operator.locator("tr", { hasText: "Perimeter orbit" }).click();
  await expect(operator.getByText(/Coverage \d+% is below the required 90%/).first()).toBeVisible();
  await operator.locator("tr", { hasText: "recommended" }).first().click();
  await expect(operator.getByText("Method & assumptions")).toBeVisible();
  await shot(operator, "09a-route-comparison");
  await operator.getByRole("button", { name: "Submit", exact: true }).click();
  await operator.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
  await expect(operator.getByText("Awaiting Review").first()).toBeVisible();
  // separation of duties: the author cannot approve
  await supervisor.goto(missionUrl);
  await supervisor.getByRole("button", { name: "Approve" }).click();
  await supervisor.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
  await expect(supervisor.locator("span", { hasText: /^Approved$/ }).first()).toBeVisible();
  await operator.reload();
  await operator.getByRole("button", { name: "Start Simulation" }).click();
  await operator.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
  await operator.getByRole("tab", { name: "Simulation" }).click();
  await expect(operator.getByText("Simulated battery")).toBeVisible();
  await operator.getByRole("tab", { name: "Assistant" }).click();
  await operator.getByLabel("Ask the assistant").fill("What assumptions were used in the battery estimate?");
  await operator.getByLabel("Ask the assistant").press("Enter");
  await expect(operator.getByText(/Battery estimate for/)).toBeVisible();
  await shot(operator, "09-approved-simulation-assistant");
});

test("10. review environmental risk indicators", async () => {
  await analyst.goto("/insights?tab=forecasts");
  await expect(analyst.getByText(/Flood indicator — Area 2/)).toBeVisible();
  await expect(analyst.getByText(/Fire Weather indicator — Area 3/)).toBeVisible();
  await expect(analyst.getByText(/Missing inputs: Regional fire-service incidents/)).toBeVisible();
  await expect(analyst.getByText("Projected (rule output — not a fact)").first()).toBeVisible();
  await shot(analyst, "10-risk-indicators");
});

test("11. verify or reject a finding", async () => {
  await analyst.goto("/insights/comparisons/CMP-GEN-01");
  await analyst.getByRole("button", { name: /fire and smoke indicators/i }).first().click();
  await analyst.getByRole("button", { name: "Recategorize" }).click();
  await analyst.getByLabel("Corrected category").selectOption("construction_change");
  await analyst.getByPlaceholder("What evidence supports this decision?").fill("Orange object is a shipping container; no heat or smoke");
  await analyst.getByRole("button", { name: "Record decision" }).click();
  await expect(analyst.getByText("Fire Smoke → Construction Change")).toBeVisible();
  await expect(analyst.getByText("Machine category")).toBeVisible();
  await analyst.getByRole("button", { name: "Accept" }).click();
  await analyst.getByPlaceholder("What evidence supports this decision?").fill("Container and two site cabins visible in UAV-003 survey imagery");
  await analyst.getByRole("button", { name: "Record decision" }).click();
  await expect(analyst.getByText("Accepted").first()).toBeVisible();
  await shot(analyst, "11-finding-verified");
});

test("12. generate and export an intelligence report", async () => {
  await analyst.goto("/reports");
  await analyst.getByRole("button", { name: "New report" }).click();
  const dlg = analyst.getByRole("dialog");
  await dlg.getByLabel("Title").fill("E2E solar field assessment");
  await dlg.getByLabel("Monitored area").selectOption({ label: "Area 3 — Solar Field & Access Road" });
  await dlg.getByRole("button", { name: "Generate draft" }).click();
  await analyst.waitForURL(/\/reports\/RPT-/);
  await expect(analyst.getByText("10. Conflicting or missing evidence")).toBeVisible();
  await analyst.getByLabel("Analyst conclusions").fill(
    "Smoke at inverter row C is unconfirmed: the thermal pass (OBS-1047) found no heat. The visual plume is more consistent with dust from vegetation clearing (EVT-208).",
  );
  await analyst.getByRole("button", { name: "Finalise report" }).click();
  await expect(analyst.getByText("final").first()).toBeVisible();
  const [download] = await Promise.all([analyst.waitForEvent("download"), analyst.getByTestId("export-pdf").click()]);
  const file = await download.path();
  expect(fs.readFileSync(file!).subarray(0, 4).toString()).toBe("%PDF");
  fs.copyFileSync(file!, path.join(SHOTS, "e2e-report.pdf"));
  await shot(analyst, "12-report-final");
});

test("audit log records the journey", async () => {
  await supervisor.goto("/audit");
  await expect(supervisor.getByText("report.export").first()).toBeVisible();
  await expect(supervisor.getByText("mission.approve").first()).toBeVisible();
  await shot(supervisor, "13-audit-log");
});
