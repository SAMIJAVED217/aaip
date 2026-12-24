# Platform guide: an introduction to AAIP

New to the project? Start here. This guide explains what the Aegis Aerial Intelligence Platform (AAIP) is, who it is
for, how each part works, and how to run it. It links to the detailed documents where you need more depth.

**Contents:** [In one minute](#1-aaip-in-one-minute) · [The problem](#2-the-problem-it-addresses) ·
[Core ideas](#3-five-ideas-behind-the-design) · [Key terms](#4-key-terms) · [Modules](#5-the-three-modules) ·
[Screens](#6-screen-by-screen) · [Roles](#7-who-can-do-what) · [Example](#8-a-worked-example) ·
[How it is built](#9-how-it-is-built) · [Running it](#10-running-it) · [Limits](#11-what-is-real-and-what-is-not) ·
[Next steps](#12-where-to-go-next)

---

## 1. AAIP in one minute

AAIP is a web application for teams that inspect and monitor sites with drones, cameras and sensors. It brings that
information onto one map and timeline, helps plan inspection flights, highlights what changed between two visits, and
turns reviewed evidence into a report whose items trace back to their source records.

It is a working MVP. **All demo data is fictional and synthetic,
and the site pictures are AI-generated.** You can also bring in
your own photos, sensor readings, flight logs and camera snapshots. Nothing in the code can command an aircraft.

![Operational picture](screenshots/02-operational-picture.png)

## 2. The problem it addresses

An inspection team may have drone photos in one folder, sensor readings in another tool, field notes in messages and
the final report in a word processor. That makes three questions hard to answer:

1. What changed at this site since the last visit?
2. Which evidence supports this finding, and who checked it?
3. What do we still not know?

The first intended customers are small and mid-size inspection companies that visit the same sites repeatedly and
assemble reports by hand. This is a **hypothesis**: no customer has validated it yet. See
[BUSINESS_PLAN.md](BUSINESS_PLAN.md).

## 3. Five ideas behind the design

| Idea | What it means in the product |
|---|---|
| **People decide** | Software suggests; a person accepts, rejects or corrects. Mission authors cannot approve their own plans. |
| **Evidence stays traceable** | Report items link to their records and sources. The original machine result is kept when an analyst changes it. |
| **Uncertainty is visible** | Missing and stale inputs are shown. Change *magnitude* is never presented as confidence. |
| **Disagreement is preserved** | Conflicting reports appear side by side. Possible duplicates are flagged, never deleted. |
| **Simulated data is labelled** | Synthetic records carry a flag that reaches the user interface. |

## 4. Key terms

| Term | Meaning |
|---|---|
| **Organisation** | A customer account. Each one sees only its own records. |
| **Area** | A monitored site or zone on the map. Areas can be divided into sectors; restricted zones are avoided by routes. |
| **Source** | Anything that supplies data: a drone, camera, weather station, sensor, or person. |
| **Observation** | One recorded piece of information, such as "standing water near the intake". |
| **Event** | A situation built from related observations, which may support or contradict it. |
| **Comparison** | A before/after analysis of two images. |
| **Finding** | One changed region from a comparison, awaiting or carrying an analyst's decision. |
| **Mission** | A planned observation flight. In this MVP it is always simulated. |
| **Risk indicator** | A rule-based score that helps rank concern. It is not a prediction. |
| **Report** | A 13-section document assembled from records. It becomes immutable once finalised. |

Observations also carry an information class: *observed fact*, *model interpretation* or *unverified report*. A report
typed in by a person cannot be entered as an observed fact.

## 5. The three modules

### Module A: Unified dashboard — "What is happening?"

- An overview of aircraft, source health, active missions, alerts and items awaiting review.
- A map with filters for time, area, category, status, source and text, synchronised with a timeline.
- Data-gap detection, so silence from a sensor is not mistaken for "all clear".
- Source health: whether each feed is current, delayed, stale, offline or unavailable.
- Duplicate flagging and conflict detection between reports.

### Module B: Mission support — "How should we look?"

- A five-step wizard for objective, area, aircraft, constraints and reviewer.
- Four or five candidate routes compared on distance, time, battery, reserve and coverage.
- Every estimate lists its assumptions, including wind and anything the model leaves out.
- An approval workflow, followed by a simulated flight.
- An assistant that answers documented question types from your organisation's records and cites record IDs. It works
  without an external AI model; an optional one can rephrase answers, and is off by default.

Mission lifecycle:

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> AwaitingReview: submit
  AwaitingReview --> Draft: reject or revise
  AwaitingReview --> Approved: approve (not the author)
  Approved --> Draft: revise
  Approved --> SimulatedInProgress: start simulation
  SimulatedInProgress --> Completed: complete
  Completed --> ReportGenerated: generate report
```

Draft, awaiting-review and approved missions can also be cancelled.

### Module C: Predictive insights — "What changed, and what needs attention?"

**Change detection** compares two images in this order: align them, even out overall lighting, measure the difference,
extract regions, then suggest a category for each. An analyst reviews every region. The method uses OpenCV and
transparent colour and edge rules, not a trained AI model.

**Risk indicators** cover flooding, fire weather and infrastructure condition. Each shows its inputs, their weights and
a band of possible scores if missing or stale inputs turned out differently. Thresholds are set by hand and are not
calibrated against real outcomes.

## 6. Screen by screen

| Screen | Use it to |
|---|---|
| **Overview** | See the current state and what needs attention |
| **Operational Picture** | Explore the map and timeline |
| **Drone & Sensor Fleet** | Check source health and recent readings; connect real devices |
| **Mission Planning** | Create, compare, approve and simulate missions |
| **3D MAPF Solver** | Watch the multi-vehicle planners work on test problems, in 3D or on a flat map: survey sites, crossing drones, busy crossroads, city deliveries with timed no-fly zones, and flying cars that reach observation posts, watch and return. Up to 80 simulated vehicles, or 100 delivery drones. See [Multi-drone planning](MULTI_DRONE_PLANNING.md). |
| **Aerial Data Center** | Upload and browse imagery |
| **AI Analysis** | Ask the assistant, see observation summaries, and work through the review queue |
| **Predictive Insights** | Run comparisons, review findings, view risk indicators |
| **Intelligence Reports** | Build, finalise and export reports |
| **Alerts & Events** | Triage alerts, events and conflicting evidence |
| **Organization & Users** | See roles; administrators manage users |
| **Audit Log** | Review who did what (supervisors and administrators) |
| **Settings** | View thresholds and retention; administrators change them |

For screenshots of the full journey, see [WALKTHROUGH.md](WALKTHROUGH.md).

## 7. Who can do what

| Action | Viewer | Flight Operations | Analyst | Supervisor | Administrator |
|---|:-:|:-:|:-:|:-:|:-:|
| View dashboards and records | ✓ | ✓ | ✓ | ✓ | ✓ |
| Create observations | | ✓ | ✓ | ✓ | ✓ |
| Review observations and findings | | | ✓ | ✓ | ✓ |
| Upload imagery | | ✓ | ✓ | | ✓ |
| Connect devices and import data files | | | | | ✓ |
| Run comparisons and indicators | | | ✓ | ✓ | ✓ |
| Plan missions | | ✓ | | | ✓ |
| Approve missions | | | | ✓ | ✓ |
| Create and export reports | | | ✓ | ✓ | ✓ |
| View the audit log | | | | ✓ | ✓ |
| Manage users and settings | | | | | ✓ |

These rules are enforced by the backend, not just hidden in the interface. The source of truth is
[`backend/app/domain.py`](../backend/app/domain.py).

## 8. A worked example

Using the fictional Calder Point site:

1. An **analyst** opens the coastal area and compares a before and after image of the intake.
2. The platform marks a changed region and suggests flooding. The analyst checks it and records a decision.
3. **Flight Operations** plans a follow-up flight and compares the candidate routes.
4. A **supervisor** checks the assumptions and approves the plan. The flight is then simulated.
5. The analyst builds a report, writes the conclusions, finalises it and exports a PDF.
6. The audit log shows who did each step.

A simulated flight produces no new imagery or observations. With real operations, new photos would be uploaded and
compared at this point.

## 9. How it is built

```mermaid
flowchart LR
  U[Browser] --> W[Next.js web app]
  W -->|/api| A[FastAPI backend]
  A --> D[(PostgreSQL + PostGIS)]
  A --> F[(Image and evidence files)]
  S[Demo simulator] --> D
```

| Part | Technology | Where |
|---|---|---|
| Web app | Next.js, React, TypeScript, Tailwind, Leaflet | `frontend/src` |
| API | Python, FastAPI, SQLAlchemy | `backend/app/api` |
| Core logic | Planner, imaging, indicators, assistant, reports | `backend/app/services` |
| Database | PostgreSQL with PostGIS, Alembic migrations | `backend/alembic` |
| Demo data | Fictional organisations and two sites (a utility and a secure depot), with AI-generated pictures | `backend/app/seed` |
| Tests | pytest and Playwright | `backend/tests`, `frontend/e2e` |

Good files to read first: `backend/app/domain.py` (vocabulary, roles and workflow), `backend/app/models.py` (data
model), then the service for the feature you are changing. [ARCHITECTURE.md](ARCHITECTURE.md) explains the methods and
trade-offs; [API.md](API.md) lists the endpoints.

## 10. Running it

Docker is the simplest route because it supplies the database, Python and Node for you. On Windows, install Docker
Desktop first. Then, from the repository root in PowerShell:

```powershell
# First time only. Do not overwrite an existing .env.
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `POSTGRES_PASSWORD` and `AAIP_SECRET_KEY` in `.env` to long random values, then:

```powershell
docker compose up --build
```

Open <http://localhost:3000> and sign in as `analyst@harborline.demo` with the password `demo-password`. The
[README](../README.md#demo-accounts-password-demo-password) lists the other demo accounts and the setup without Docker.

- **Stop:** press `Ctrl+C`, or run `docker compose down`. Your data is kept.
- **Erase the local database and files:** `docker compose down -v`. This cannot be undone.

Demo accounts and passwords are public. Never use them in a deployment that holds real data.

## 11. What is real and what is not

| Works today | Simulated | Not built yet |
|---|---|---|
| Map, timeline, review workflows | The demo drone, camera, weather and sensor feeds | Direct drone-maker (such as DJI) and MQTT connections |
| Real photos, sensor readings, CSV files, camera snapshots | | Continuous video |
| Route comparison and approvals | Mission flights | Aircraft control (deliberately excluded) |
| Image comparison on uploaded images | Demo imagery | Accuracy measurement on real photos |
| Reports, roles, audit log | | Password reset, MFA, SSO |
| Local file storage | | S3 storage, Korean interface |

The platform is for lawful, human-supervised inspection and monitoring. It must not be used to identify or track people,
support weapons or plan attacks. Read [LIMITATIONS_AND_SECURITY.md](LIMITATIONS_AND_SECURITY.md) before using it with
any real data.

## 12. Where to go next

| You want to | Read |
|---|---|
| Learn it by doing, with practice photos | [HANDS_ON.md](HANDS_ON.md) |
| See the product in action | [WALKTHROUGH.md](WALKTHROUGH.md) |
| Connect your own photos, sensors, files or cameras | [REAL_DATA.md](REAL_DATA.md) |
| Check what is finished and tested | [FEATURE_STATUS.md](FEATURE_STATUS.md) |
| Change the code | [ARCHITECTURE.md](ARCHITECTURE.md) |
| See the plan for several drones at once | [MULTI_DRONE_PLANNING.md](MULTI_DRONE_PLANNING.md) |
| Call the API | [API.md](API.md) |
| Deploy it | [DEPLOYMENT.md](DEPLOYMENT.md) |
| Understand the business and roadmap | [BUSINESS_PLAN.md](BUSINESS_PLAN.md) |
| Learn how it was built | [BUILD_LOG.md](BUILD_LOG.md) |
