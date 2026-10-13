# Commercial plan: pricing hypothesis, discovery, budget, 90-day roadmap

Every number in this document is a **hypothesis to be tested**, not a finding. Prices checked online are dated and
sourced at the end. Nothing here has been validated with a customer yet.

## 1. The honest starting position

* **The software works on synthetic data. Nobody has paid for it yet.** The next 90 days should go mostly to customer
  evidence and real imagery, not features.
* **Government and defence buyers come last, not first.** They mean long procurement cycles, public-sector cloud
  certification (e.g. [FedRAMP](https://www.fedramp.gov/) in the US,
  [CSAP](https://aws.amazon.com/compliance/csap/) in Korea), on-prem demands and reputational dual-use risk. A solo
  founder with less than $5k can't carry any of that. The "critical infrastructure protection" demo scenario is fine as a
  story, but it shouldn't decide who we sell to first.
* **Solar inspection analytics is already crowded.** [Raptor Maps](https://raptormaps.com/),
  [Zeitview](https://www.zeitview.com/), [Sitemark](https://www.sitemark.com/) and
  [DroneDeploy](https://www.dronedeploy.com/) already sell inspection analytics. A generic "AI inspection platform"
  loses to them. The wedge has to be narrower than "solar".
* **Recommended wedge: small and mid-size inspection service providers who fly repeat inspections for several clients
  and still put reports together by hand.** The platform's real strengths are traceable reports, evidence provenance,
  change tracking across repeat visits, and human review with an audit trail. It isn't better detection AI, so
  don't sell it as that. A local, non-English market (e.g. Korean-language reports) may be underserved by US-centric
  tools. That is hypothesis H8 below and still unproven.
* **The binding constraint is founder time, not cash.** The plan assumes about 15 hours a week. With less, cut the
  roadmap rather than the discovery work.

## 2. Pricing hypothesis

**Value metric: active monitored sites, not seats.** Reports go to clients, reviewers and field crews. Per-seat
pricing would tax exactly the sharing that makes the product useful.

**Worked value estimate. All inputs are unvalidated assumptions (A1, A5):**

| Input | Assumption |
|---|---|
| Site reports per month (small provider) | 10 |
| Hours to assemble one report today | 6 h |
| Hours with the platform (comparison, evidence linking and report draft automated; analyst review remains) | 2.5 h |
| Loaded analyst cost | $45 / h |
| **Value created** | 10 × 3.5 h × $45 = **$1,575 / month** |
| Price at 20–30 % of value | $315–$470 / month |

| Tier (hypothesis) | Price | Includes | Who |
|---|---|---|---|
| **Paid pilot** | $1,500 once, 60 days, credited to year one on conversion | 1–2 sites, onboarding, import of 2 past inspections, custom report header | Every new customer. It filters out tyre-kickers and tests willingness to pay early. |
| **Team** | $390 / month, billed annually | up to 10 active sites, 5 editors, unlimited viewers, 100 comparisons / month, PDF/CSV/JSON | Small inspection providers |
| **Professional** | $1,290 / month, billed annually | up to 50 sites, 20 editors, API access, custom report templates, priority support | Mid-size providers, O&M teams |
| **Enterprise** | Custom (from ~$25k / year) | SSO, MFA enforcement, data residency, DPA, optional dedicated deployment | Only once SSO, S3 storage and the security gaps are closed. Not sold in year one. |

**Market anchor.** DroneDeploy lists *Flight & Analysis* at $349/month and *Ag Lite* at $159/month (billed
annually), with higher tiers on request. Raptor Maps and Zeitview don't publish prices. This product doesn't capture
or stitch imagery; it sits downstream of those tools. A buyer will compare it with "the feature my current tool might
add next year", so the price has to be justified by hours saved, not by features.

**Unit economics.** At the budget below, one $48/month VM serves the first 10–20 small tenants, so gross margin is not
the problem. Support time is. Three pilots are about the most one founder can run properly.

**Realistic year-one revenue:** 3 paid pilots ($4.5k) → 2 Team customers ≈ $9.4k ARR (the converting pilots' fees are
credited against it, so year-one cash ≈ $10.9k). That's enough to validate. It isn't enough to live on, and it
shouldn't be planned as if it were.

## 3. Customer-discovery plan (6 weeks, 30 conversations)

**Question to answer:** do small inspection providers pay to cut report assembly and repeat-inspection comparison
time, and will they upload client imagery to do it?

| Segment | Target | Why |
|---|---|---|
| Drone inspection service providers (solar, roofs, industrial) | 15 | Primary buyer and user |
| Solar O&M / asset owners who buy inspections | 8 | Check whether the buyer is actually the asset owner (H7) |
| Commercial property / facility managers | 7 | Adjacent segment; same report pain? |

**Finding people:** LinkedIn search by role, drone-pilot communities and forums, solar O&M industry groups,
university and industry contacts, trade-show attendee lists. Ask every interviewee for two referrals.

**Interview (30 min, no pitch until the last 5 minutes).** Ask about past behaviour, not opinions:
1. Walk me through your last inspection, from flight to delivered report. Which tools, and how long did each step take?
2. Who reads the report, and what did they push back on last time?
3. How do you compare this visit with the previous one at the same site today?
4. When did a finding get disputed? How did you prove what you saw?
5. What do you pay for software now, and who approved that purchase?
6. *(Last 5 min)* Show the comparison → finding review → report flow. Ask: "Would you run your next real inspection
   through this for $1,500 over 60 days?"

Log every interview in one spreadsheet: segment, tools, hours per step, pain ranking, data-sharing willingness and the
quotes. Don't summarise from memory.

**Decision rule at week 6**

| Outcome | Threshold |
|---|---|
| **Continue** | ≥ 10/30 name report assembly or repeat comparison as a top-3 pain *with a time or cost figure*, **and** ≥ 5 share real past data under NDA, **and** ≥ 2 agree to a paid pilot (or sign an LOI with a price) |
| **Pivot** | The pain sits in flight operations or capture, or the buyer turns out to be the asset owner who needs CMMS integration. Re-scope before building more. |
| **Stop** | Fewer than 3 will share data, or most already use an incumbent and are satisfied |

## 4. Assumptions to validate

| # | Assumption | Why it matters | How to test | Pass threshold |
|---|---|---|---|---|
| A1 | Report assembly takes ≥ 4 h per site today | Whole value case | Interview Q1 plus a timed observation during a pilot | Median ≥ 4 h |
| A2 | The same sites are inspected ≥ 2× a year | Change tracking is worthless without repeats | Interview Q3 | ≥ 60 % of providers |
| A3 | Providers may upload client imagery to a cloud tool | No data, no product | Ask for an NDA data share | ≥ 5 datasets |
| A4 | Heuristic change detection plus analyst review is useful on **real** RGB/thermal imagery | Only synthetic imagery has been tested | Label ≈ 200 regions from partner data | ≥ 70 % of flagged regions judged "worth a look"; misses documented |
| A5 | Willingness to pay ≥ $300/month | Pricing | Paid pilot conversion | ≥ 2 of 3 pilots convert |
| A6 | One founder can support 3 pilots at ~15 h/week | Delivery | Track support hours | ≤ 5 h/week per pilot |
| A7 | The buyer is the provider, not the asset owner | Sales motion | Ask who approves software spend | ≥ 60 % provider-approved |
| A8 | Local-language, local-market providers are underserved by incumbents | Wedge | Ask what they tried and why they dropped it | Recurring complaint about language, support or price |
| A9 | A new product name clears trademark search | Brand | Trademark database searches, then a short attorney opinion | No conflicting registration in the class |

## 5. Budget: first 12 months, under $5,000

| Item | Basis | 12-month cost |
|---|---|---|
| Production VM, 4 vCPU / 8 GB | DigitalOcean Basic $48/mo (checked Oct 2026) | $576 |
| Weekly backups of the production VM | 20 % of the droplet price | $115 |
| Staging VM, 2 vCPU / 4 GB | DigitalOcean Basic $24/mo (checked Oct 2026) | $288 |
| Off-site object storage for DB dumps and evidence | ~$5/mo entry tier *(verify)* | $60 |
| Domain + DNS | ~$15/yr *(estimate)* | $15 |
| Business email, 1 mailbox | ~$7/mo *(estimate)* | $84 |
| Uptime monitoring, error tracking, CI | Free tiers | $0 |
| Optional LLM API (off by default) | Hard monthly spend cap of $20 | $240 |
| Real imagery, if no partner shares data | Two half-day captures by a licensed pilot *(estimate; get quotes)* | $600 |
| Legal: terms of service, privacy policy, DPA template review | Fixed-fee review *(estimate; get quotes)* | $1,000 |
| Trademark clearance for a new name | Database searches are free; short attorney opinion *(estimate)* | $300 |
| Customer discovery: site visits and travel | 4–6 visits *(estimate)* | $400 |
| **Subtotal** | | **$3,678** |
| Contingency (15 %) | | $552 |
| **Total** | | **≈ $4,230** |

**Not included and not affordable in year one:** SOC 2 audit, penetration test (run the free OWASP ZAP baseline
scan instead), professional-liability insurance, company registration costs, drone hardware, paid advertising. If a
pilot customer requires insurance or a security questionnaire, price it into that deal.

## 6. 30 / 60 / 90-day roadmap

**Days 1–30: make it real-data ready, start learning**
1. Pick the new name (A9) and the home market; change `AAIP_APP_NAME`.
2. Hold 15 discovery interviews; get ≥ 2 real past inspection datasets under NDA.
3. Build real-data import: GeoTIFF orthomosaics (rasterio), JPEG EXIF GPS, radiometric thermal JPEG → temperature
   arrays.
4. Deploy staging with TLS, backups and a tested restore.
5. Close the gaps that block a pilot: password reset, account lockout, TOTP MFA.
6. *Exit:* 15 interviews logged; one real dataset runs through comparison → review → report end to end.

**Days 31–60: first paid pilot, measure the detector**
1. Hold the remaining 15 interviews; offer the paid pilot.
2. Label about 200 regions with a partner analyst; publish precision and misses (A4). Add a thermal hot-spot rule for
   solar (temperature delta against neighbouring modules).
3. Add a customer-branded report template, the S3 storage backend and tiled rendering for large rasters (COG).
4. *Exit:* ≥ 1 paid pilot running; detector accuracy measured on real data.

**Days 61–90: prove value, decide**
1. Run pilots 2–3. Measure report time before and after (A1); this is the number that sells.
2. Present Team/Professional prices to pilot users; record objections (A5).
3. Move comparisons to a background job queue (large images) and run a restore drill.
4. *Go / no-go:* continue if ≥ 2 paying customers **and** measured report time drops by ≥ 40 %. Otherwise pivot
   (section 3) or stop.

**Deliberately not on the roadmap:** government/defence sales, live drone control, video analytics, a mobile app, and
optimised multi-aircraft planning. The two-aircraft split stays a naive demo. Proper multi-agent path planning is
only worth building if pilot customers fly several aircraft at once over large sites.

## 7. Procurement and go-to-market risks

| Risk | Effect | Mitigation |
|---|---|---|
| Incumbent adds "good enough" reporting | Wedge disappears | Compete on provenance, review workflow, local language and support; stay downstream and import their exports |
| Clients forbid cloud upload of imagery | No data | Offer a single-tenant deployment (the Docker Compose stack) for a higher fee; DPA ready |
| Detector false positives erode trust | Churn | Never present magnitude as confidence; analyst review stays mandatory; publish measured accuracy |
| Security questionnaire from a larger customer | Deal stalls | Keep LIMITATIONS_AND_SECURITY.md current; close MFA/SSO before Enterprise |
| Dual-use perception from the name and scenario | Lost commercial buyers, extra scrutiny | Rename; position as inspection and monitoring; keep the use boundaries and refusals |
| Founder capacity | Pilots go badly | Cap at 3 pilots; cut features before cutting customer time |

## Sources (prices checked October 2026)

* DroneDeploy plan prices: [PricingSaaS — DroneDeploy](https://pricingsaas.com/companies/dronedeploy) (last seen
  28 Sep 2026)
* DigitalOcean Basic droplets: [s-4vcpu-8gb $48/mo](https://pcr.cloud-mercato.com/providers/digitalocean/flavors/s-4vcpu-8gb),
  [s-2vcpu-4gb $24/mo](https://pcr.cloud-mercato.com/providers/digitalocean/flavors/s-2vcpu-4gb)
* DigitalOcean backups (weekly 20 %, daily 30 % of droplet price):
  [DigitalOcean docs — Backups pricing](https://docs.digitalocean.com/products/backups/details/pricing/)
* Hetzner is cheaper per vCPU but repriced its cloud lines in 2026, so quote it at purchase time:
  [Northflank — Hetzner price increases](https://northflank.com/blog/hetzner-cloud-server-price-increases)
* Public "cost per inspection" figures online are inconsistent (e.g.
  [Averroes 2026](https://averroes.ai/blog/how-much-does-drone-solar-panel-inspection-cost-2026), whose per-MW table
  contradicts its own day rate). Treat willingness to pay as a discovery question, not a desk-research number.
* Public-sector certification: [FedRAMP](https://www.fedramp.gov/) ·
  [Korea CSAP overview (AWS)](https://aws.amazon.com/compliance/csap/)
