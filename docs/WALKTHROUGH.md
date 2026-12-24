# Product walkthrough — the 12-step demonstration journey

Everything shown is the fictional **Harborline Utilities** organisation monitoring the fictional **Calder Point
Coastal Power & Utilities Station** with synthetic data. Each step below is executed automatically by
`frontend/e2e/demo-journey.spec.ts` (Playwright, real browser, three different user roles), and the screenshots are
the ones that test captured.

Reproduce it:

```bash
cd backend && python -m app.seed.scenario --reset && uvicorn app.main:app --port 8000
cd frontend && npm run build && npm start        # or npm run dev
npx playwright test                              # rewrites docs/screenshots/
```

Sign in as `analyst@harborline.demo` / `demo-password` to follow along by hand.

---

## 1. Open the overview dashboard

![Overview](screenshots/01-overview.png)

Every number is a database query, not a constant: aircraft, data sources by health status, active missions, items
awaiting review, conflicts and open alerts. The alert list explains *why* each alert fired (e.g. an unexpected tide
gauge reading is reported with its deviation from the 24 h mean and the threshold used). The source-health table at
the bottom shows the seawall camera as **Stale**.

## 2. Select the facility on the map

![Operational picture](screenshots/02-operational-picture.png)

**Operational Picture** shows the AI-generated site picture, monitored areas and sectors, the restricted switchyard, drones,
sensors, observations, events and coverage. Filters (time window, area, category, verification status, source, free
text) change both the map and the synchronised timeline. Clicking a marker opens the record in the side panel —
here UAV-001, with its simulated telemetry age. The timeline shades **data gaps** where a continuous source stopped
reporting.

## 3. Review drone and sensor status

![Fleet & sources](screenshots/03-fleet-and-sources.png)

**Drone & Sensor Fleet** lists every source with type, status, last success, ingest lag, reliability and the reason
for its status. The north seawall camera is *Stale* because its mock adapter simulates a timeout; the regional
fire-service feed is *Unavailable* because no integration is configured. The detail drawer shows recent readings and
the observations that source produced.

## 4. Create a new observation

![New observation](screenshots/04-new-observation.png)

A human report is created through the form (category, title, area, location, timing). The platform classifies it as
an **Unverified report — treat as a lead**, records provenance (source, adapter, ingest lag), and links it to a
matching event or creates a new one. Human reports cannot be entered as "observed fact"; that status only comes from
analyst review.

## 5. Compare two aerial images

![Image comparison](screenshots/05-image-comparison.png)

In **Predictive Insights → Change detection** the analyst picks a before and after image of the coastal intake.
OpenCV co-registers them (ECC), normalises lighting in Lab space, differences them and extracts changed regions. The
result lists the method, parameters, alignment shift and every limitation of the technique.

## 6. Review detected changes and uncertainty

![Change review](screenshots/06-change-review-uncertainty.png)

The slider, side-by-side and **difference heatmap** views show the same regions. Each region shows a *change
magnitude* — explicitly "not a probability" — and confidence reads **"Not provided — pixel differencing has no
calibrated confidence"**. The original machine result is stored immutably next to any analyst decision.

## 7. Inspect a conflicting report

![Conflicting report](screenshots/07-conflicting-report.png)

EVT-203 "Smoke report at inverter row C" is **Conflicting**: two reports of smoke (one image-derived, one from a
field technician) versus a thermal pass that found no heat signature. Both sides are shown with their sources,
timing and information class; the banner states the platform **does not decide which is correct**. A related event
(vegetation clearing raising dust) is linked as a possible explanation, not a conclusion.

## 8. Create a simulated observation mission

![Wizard review](screenshots/08a-mission-wizard-review.png)
![Mission created](screenshots/08-mission-created.png)

Signed in as **Flight Operations**, the user runs the five-step wizard: objective, area, aircraft and data source,
constraints, reviewer. Objectives are screened for out-of-scope use. Creating the draft runs the planner, which
compares candidate routes; everything is bannered **SIMULATION ONLY — estimates are not certified flight plans and
nothing here controls an aircraft**.

## 9. Compare routes and battery estimates; approve; simulate

![Route comparison](screenshots/09a-route-comparison.png)
![Approved, simulated, assistant](screenshots/09-approved-simulation-assistant.png)

The comparison table shows distance, duration band, battery band, reserve, coverage, gap area and feasibility for
each candidate. The perimeter orbit is flagged (coverage below the required 90 %); the recommended lawnmower route
says *why* it was recommended and lists all assumptions (swath maths, wind triangle, energy model, what is not
modelled). The operator submits; the operator **cannot approve their own plan**, so the supervisor approves in a
separate session; the operator then starts the simulation (replayed position and battery). The assistant answers
"What assumptions were used in the battery estimate?" from the stored route, citing the mission, route and aircraft
IDs, and stating its uncertainty.

## 10. Review environmental risk indicators

![Risk indicators](screenshots/10-risk-indicators.png)

Three rule-based indicators (flood — coastal intake; fire weather — solar field; infrastructure — generation block)
each show the score, the **range of possible scores given missing or stale inputs**, every input with its value,
rule, contribution and freshness, and separate **historical / current / projected** explanations. The fire-weather
indicator lists *Missing inputs: Regional fire-service incidents* and widens its band accordingly. Projections are
labelled "rule output — not a fact".

## 11. Verify or reject a finding

![Finding verified](screenshots/11-finding-verified.png)

In the generation-block comparison, the heuristic suggested "fire and smoke indicators" for an orange object. The
analyst **recategorises** it to *construction change* with a reason (it is a shipping container), then **accepts** it
with evidence. The review history records both decisions; the machine category is preserved.

## 12. Generate and export an intelligence report

![Final report](screenshots/12-report-final.png)

The report builder assembles the 13 required sections from records for the solar field, links every item to its
evidence (25 provenance links here), and labels system-drafted text. The analyst writes conclusions, **finalises**
(the report becomes immutable) and exports **PDF** (with map snapshot and imagery), CSV or JSON. The PDF produced by
the test run is [screenshots/e2e-report.pdf](screenshots/e2e-report.pdf).

## Afterwards: audit trail

![Audit log](screenshots/13-audit-log.png)

The supervisor's **Audit Log** shows every step above — sign-ins, observation creation, mission create/submit/
approve/simulate, assistant query, finding recategorise/accept, report generate/finalise/export — with actor, entity
and summary. It can be filtered and exported to CSV.
