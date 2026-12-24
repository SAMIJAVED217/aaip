# Multi-drone planning

Status: **connected to the platform**. Missions can be planned for 2 to 6 drones, and the **3D MAPF Solver** screen shows the
planners at work on test problems, including flying cars. The solver is in `backend/app/swarm/`. Everything is simulated.

## Use it in the app

- **Missions:** open a Draft mission, tick the drones under *Plan with several drones* and press *Plan*. The map shows the
  search, then the finished plan with a playback bar. The plan becomes one more candidate route. Someone must select it, and
  another person must approve it. Recomputing the routes or editing the mission removes it.
- **3D MAPF Solver** (menu, for roles that can edit missions): choose a test problem and a planner, watch it work, play back the
  result at 1x to 30x, and compare runs in a table. Nothing is stored. The *3D view* shows Crazyflies that drive and fly,
  their paths and waypoints; click a vehicle's button to follow it. *Flat map* shows the same place and plan from above.
- **Scenery:** streets with crossings, lights and parking bays; a river where only flying helps; a solar field behind a sea
  wall whose lanes are coloured once flown; guarded facilities with camera posts and the ground each camera sees. Roads,
  buildings, closed areas, lanes and posts come from the problem and the plan. The rest is decoration that the planners do
  not know about: traffic lights, for example, control nothing.
- **City deliveries** (mission *Drones: city deliveries*): up to 100 drones of three sizes fly from three hubs to customers
  and back, with 0 to 4 no-fly zones that open and close. See [below](#city-deliveries-and-dtapp-iicr).
- **Fleet size in the lab:** 1 to 80 vehicles for the other missions. The towns and sites grow with the fleet. The all-at-once ILP is limited to 8.
  Missions still take 2 to 6 drones.

The solver often finishes in under a second, so its steps are shown more slowly. The log gives the real times.

![One flying car followed in the 3D view](screenshots/16-solver-lab-flying-car.png)

![Observation mission: guarded facilities, camera posts and the ground already observed](screenshots/20-observation-mission.png)

![Survey site on the flat map, with the flown lanes coloured](screenshots/19-survey-site-map.png)

## Run it

From the `aaip` folder, after `docker compose build backend`:

```
docker compose run --rm --no-deps --entrypoint python backend -m app.swarm demo --drones 3
docker compose run --rm --no-deps --entrypoint python backend -m app.swarm bench --family site --drones 2 4 --seeds 3 --methods sipp independent
docker compose run --rm --no-deps --entrypoint python backend -m app.swarm bench --family crossing --drones 10 20 40 --seeds 5 --methods sipp
```

`demo` ends with a `check` section; `"ok": true` means the independent checker found no problem. `solve` and `check` work
on JSON files, so a plan from another solver can be checked too. `--family` also accepts `town` (flying cars) or a MovingAI `.map` file.

## Goal

Plan several drones over one site so that together they cover it, stay apart in space and time, avoid restricted zones
and land with enough battery. Plans stay simulated and a person approves them.

## Two stages

| Stage | Question | Method |
|---|---|---|
| 1. Assign | Which drone surveys which lanes? | Integer linear program (ILP) |
| 2. Schedule | How does each drone fly there and back without conflict? | Safe Interval Path Planning (SIPP) in 3D |

**Stage 1, ILP.** Binary variables give each survey lane to one drone. Constraints: every required lane is covered
once, and each drone stays inside its battery and time limits. Objective: finish as early as possible (makespan), then
use the least energy. Lane order inside each drone's share is found separately, so stage 1 uses an estimate of transit
cost. Lanes that nobody can fly are reported, not hidden.

**Stage 2, SIPP.** Space is a 3D grid with several flight levels. Each cell stores the time intervals when it is safe.
Drones are planned one after another in priority order; each finished path removes intervals for the next. A cell is
unsafe when another drone is within the horizontal or vertical separation distance. Moves that swap or cross are
checked too.

Waiting is moved out of the air and onto the launch pad where that is safe, without finishing later.

Prioritised SIPP is fast but **not complete or optimal**: a bad priority order can fail when a solution exists. The
planner tries several orders, then reports failure honestly. Conflict-Based Search (CBS) with SIPP at the low level is
the natural next step and gives an optimal baseline on small cases.

## Independent check

A separate validator replays every plan in continuous time and measures the smallest separation, restricted-zone
entries, speeds, lane coverage and battery reserve. It uses none of the solver's geometry (only the energy formula is
shared). It also repeats the separation test with the drones' timing shifted by up to the buffer. The command line runs it
on every plan, and the app refuses to store a mission plan that fails.

## What is reused and what is written here

| Part | Source |
|---|---|
| ILP solving | Existing solver: HiGHS, through SciPy. Only the model (lanes, drones, batteries) is ours. |
| Shortest static routes | SciPy's Dijkstra |
| SIPP search | Written here, from the published algorithm |

Open SIPP and CBS projects exist, such as [SIPP-IP](https://github.com/PathPlanning/SIPP-IP),
[AA-SIPP(m)](https://github.com/jian-dong/aa-sipp-m) and [CaBooSe](https://github.com/vcoppe/caboose). From their
descriptions, none covers survey lanes, batteries and cylinder-shaped 3D separation together. Their code and licences were
not reviewed in detail. They remain candidates for the CBS step and for comparison.

## Related work: Araki et al., ICRA 2017

[Multi-robot Path Planning for a Swarm of Robots that Can Both Fly and Drive](https://hdl.handle.net/1721.1/132592) uses
prioritised SIPP and a separate ILP on 3D graphs.

| Paper | Here |
|---|---|
| Algorithm 1, SIPP with time and energy in the cost; keeps the earliest and the cheapest arrival | `flycar.py`. Keeps every arrival that is not worse in both, so it never keeps less than the paper does. |
| Algorithm 2, successors; other robots' parking nodes are closed | Same rule |
| Algorithm 3, one time-expanded ILP for all robots | `flow_ilp.py`: flow, completion, meeting, head-on and battery constraints, solved by HiGHS |
| Waypoint nodes so that every move takes one time step | Moves may last several steps instead |
| Climbing also costs potential energy | Climbing uses hover power; potential energy is left out |
| Town of 4.2 x 2.1 m, two road networks, a narrow flight corridor, 8 cars | Same size and idea; the street plan, heights and separations are ours |
| Flying 0.3 m/s at 7.83 W, driving 0.1 m/s at 0.60 W | Same values |
| Suggested future work: robots that travel to a place, collect data and return | `observe.py`, see below |

The all-at-once ILP leaves out moves that would cost a vehicle more than a set margin above its cheapest trip. If the
best plan found stays inside that margin, it is optimal for the chosen clock step and time limit; otherwise the margin
grows and it is solved again.

## Reach, observe, return

Flying cars start from one base. An ILP chooses observation posts on the roads that together see the most open ground
(0.6 m camera range; buildings block the view). The cars take the posts, all watch for 5 seconds, move to the next posts,
and go home. A new trip starts only when every car has finished watching. The checker then examines the complete mission.
It observes places. The model contains no people or vehicles to follow.

## City deliveries and DTAPP-IICR

After Sow et al., *Multi UAVs Preflight Planning in a Shared and Dynamic Airspace* ([arXiv 2602.12055](https://arxiv.org/abs/2602.12055)).
DTAPP-IICR is the authors' method. The code here was written from the paper and contains none of their program, because
their repository has no licence file and builds on MAPF-LNS2, whose licence does not allow commercial use without
permission. Results measured here are results of this implementation, not of theirs.

| Step | What happens | Where |
|---|---|---|
| 1 | Plan every round trip by departure time: out, 10 s at the customer, back. Other drones are ignored, zones and buildings are not. | `dtapp.py`, `plan_city` |
| 2 | Find all pairs of drones that come too close | `Traffic.conflicts` |
| 3 | Take a group of up to 10 drones in or near a conflict and replan them one by one; meeting another drone costs 60 s | `_group`, `Search.trip` |
| 4 | Keep the new plans if there are no more conflicts than before; repeat until none are left or 60 s have passed | `plan_city` |

- **Rule:** the free space between two drones, hull to hull, is at least 1.5 m at every moment. Zones count for the whole
  body of the drone. As in the paper, a drone may stay on its own hub place and at its customer while a zone is closed.
- **Other planners for this mission:** *Priority planning* treats earlier drones as walls and gives up when one drone finds
  no way. *No coordination* shows what goes wrong without planning.
- **Independent check:** `city_check.py` shares no geometry with the planner. It checks distances, buildings, zones, speeds,
  departure times and the stop at the customer in continuous time.
- **Differences from the paper:** the distance estimate goes round buildings; a conflict has a fixed price instead of being
  worse than any delay; drones may hover or leave later in steps of 1 s; a failed search is repeated without directional
  pruning. The city is generated (300 x 300 m, cells of 5 m), not the paper's map. Wind and battery limits are not modelled.
- **Not built yet:** the paper's comparison methods CBS and ECBS, and a comparison with the authors' own program.

Measured on 24 December 2026, 6 cities per row, 2 zones, one processor core:

| Drones | Conflicts without coordination | DTAPP-IICR safe | Mean / longest planning time | Priority planning safe | Mean / longest planning time |
|---|---|---|---|---|---|
| 10 | 0 to 2 | 6/6 | 0.4 / 0.6 s | 6/6 | 0.5 / 0.6 s |
| 25 | 0 to 3 | 6/6 | 1.7 / 4.3 s | 6/6 | 1.7 / 3.3 s |
| 50 | 7 to 16 | 6/6 | 2.9 / 7.0 s | 6/6 | 2.6 / 6.3 s |
| 100 | 38 to 53 | 6/6 | 8.8 / 12.6 s | 6/6 | 6.2 / 7.5 s |

The total flight time of both planners differs by less than 1%. In these cities the repair has no advantage over
priority planning. The next section shows when it does.

### When does the repair beat priority planning?

**When drones may not wait on the ground.** If every drone can wait on its own hub place until the way is free, priority
planning hardly ever gets stuck, however crowded the city is. If drones must take off on time and can only wait in the
air, planning in one fixed order runs into dead ends, and the repair does not.

Drones **must leave on time** (10 cities per row, 60 s limit per city; number of cities solved, all checked as safe):

| Case | Priority planning, one order | Priority planning, new random orders until the limit | DTAPP-IICR |
|---|---|---|---|
| 100 drones, departures within 70 s | 3 | 8 | **10** |
| 100 drones, within 20 s | 0 | 6 | **10** |
| 100 drones, all at once | 3 | 5 | **10** |
| 100 drones, within 20 s, 5 layers of air instead of 10 | 1 | 9 | **10** |
| 100 drones, all at once, 4 layers | 2 | 8 | **10** |
| 200 drones, larger city, within 70 s | 1 | 1 | **5** (8 with the variant below) |

Drones **may wait on the ground** (the setting of the app):

| Case | Priority planning | Mean time | DTAPP-IICR | Mean time |
|---|---|---|---|---|
| 100 drones, the same five kinds of city | 50 of 50 | 7 to 12 s | 50 of 50 | 12 to 17 s |
| 200 drones, larger city, 120 s limit | 5 of 5 | 29 s | 5 of 5 | 51 s |
| 300 drones, larger city, 120 s limit | 3 of 3 | 66 s | 2 of 3 | 103 s |

- **Variant:** when the first plans already avoid earlier drones where they can (`alone_first=False`), the repair has far
  fewer conflicts left (0 to 13 instead of 100 to 171 with 200 drones). It was faster in every on-time case.
- **Quality:** where both planners solved a city, their total flight times differed by less than 1% on average.
- **Speed is the limit:** every DTAPP-IICR failure here was the time limit, with conflicts still left. This is Python; the
  authors' program is C++.
- **Not the paper's experiment:** these are our generated cities and our rules, so the numbers can't be compared with the
  paper's. "Must leave on time" is an option of the study, not of the app. Times were measured with about 15 runs side by
  side on one computer, so they are longer than for a single run.

Raw data: [on time](study/city-on-time.csv), [waiting allowed](study/city-ground-wait.csv). Repeat it with
`python -m app.swarm.city_study --set "on time" --seeds 10 --workers 8 --out result.csv`.

![A hundred delivery drones in the 3D view](screenshots/18-solver-city-deliveries.png)

## Measured results

Generated test problems, 23 December 2026, single-threaded solver. "Safe" is the independent checker's verdict.

**Survey sites** (400 x 300 m, 5 problems per row)

| Drones | Method | Safe | Conflicting pairs | Finish (s) | Solve time (s) |
|---|---|---|---|---|---|
| 2 | ILP + SIPP | 5/5 | 0 | 435.5 | 0.5 |
| 2 | Each drone alone | 2/5 | 3 | 435.5 | 0.2 |
| 4 | ILP + SIPP | 5/5 | 0 | 279.3 | 6.6 |
| 4 | Each drone alone | 0/5 | 16 | 278.5 | 4.5 |
| 8 | ILP + SIPP | 5/5 | 0 | 181.0 | 11.7 |
| 8 | Each drone alone | 0/5 | 38 | 179.9 | 9.1 |

- Avoiding conflicts delayed the finish by about 1 second at most, on average.
- ILP shares finished 4 to 6% earlier than equal neighbouring blocks, but used 9 to 17% more total flying time. The ILP aims
  for the earliest finish, so this is a real trade-off.
- Most of the solving time is the ILP. It stops after 2,000 search nodes, so its answer is good but not proven best for 4 or
  more drones.

**Crossing traffic** (random starts and goals, 16 x 16 cells, 3 levels, 10% blocked, 15 problems per row)

| Drones | Solved and safe | Solve time (s) |
|---|---|---|
| 10 | 15/15 | 0.3 |
| 20 | 15/15 | 0.8 |
| 40 | 15/15 | 2.8 |
| 60 | 14/15 | 5.0 |

The one failure was reported as "no plan"; no unsafe plan was returned as solved. An earlier run compared SIPP with
space-time A* using 1-second steps: A* expanded 9 to 130 times more states and finished 8 to 22% later. Much of that delay
comes from rounding to whole seconds, so smaller steps would narrow it at a higher cost.

**Flying cars** (4.2 x 2.1 m town, 3 layouts per row, 80% weight on energy, clock steps of 0.5 s for the ILP)

| Cars | Planner | Safe | Mission time (s) | Energy (Wh) | Planning time (s) |
|---|---|---|---|---|---|
| 4 | One by one (SIPP) | 3/3 | 29.4 | 0.057 | 0.1 |
| 4 | All at once (ILP) | 3/3, proven optimal | 35.8 | 0.057 | 0.4 to 3.0 |
| 8 | One by one (SIPP) | 3/3 | 32.2 | 0.113 | 0.3 to 0.4 |
| 8 | All at once (ILP) | 3/3, proven optimal | 39.7 | 0.113 | 2.3 to 7.0 |

- "Proven optimal" holds for the ILP's own clock. Rounding every move up to whole steps makes its cars slower than SIPP's.
  Steps of 0.25 s narrow the gap, but one of three 8-car layouts then hit the 30 s limit. The lab uses them for up to 5 cars.
- This town has little cross traffic. The busy town below was built for the cost comparison with the paper.
- Mean planning times in the paper were 0.106 s and 1.25 s; hardware and maps differ, so the numbers are not comparable.

**SIPP and ILP in a busy town** (single-lane streets, 12 crossroads, 24 December 2026)

![Extra cost caused by traffic](study/extra-cost.png)

360 random problems: 3 to 8 cars, three energy weights, 20 problems each. Both planners used the same 0.5 s clock, the
same rule (one car per place) and the same cost formula. All plans passed the independent checker, and no proven ILP plan
cost more than a SIPP plan. "Extra cost" is the cost above driving alone, the only part a planner can influence.

| 3 to 6 cars, 80 problems per row | SIPP, 1 order | SIPP, best of 20 | ILP | ILP against 1 order | ILP against 20 orders |
|---|---|---|---|---|---|
| 60% weight on energy | 1.25 | 0.70 | 0.69 | -45% | -1% |
| 70% weight on energy | 1.01 | 0.55 | 0.53 | -47% | -3% |
| 80% weight on energy | 0.68 | 0.38 | 0.37 | -46% | -4% |

- **Planning together nearly halves the cost of traffic** compared with one fixed priority order. Trying 20 orders gets
  almost all of that gain. For the whole trip, the ILP saves 3 to 4%.
- **The paper's 91% lower cost is not reproduced.** Maps, cost scales and priority orders differ, so this does not show that
  the paper is wrong.
- **Fig. 6 of the paper is reproduced:** with one order, low-priority cars fly over traffic. With 8 cars and a 60% energy
  weight that happened in 19 of 20 problems, against 13 with the ILP or 20 orders.
- **The ILP stops scaling at 7 to 8 cars.** All 180 problems with 3 to 5 cars but one were proven optimal, and only 9 of 60
  with 8 cars. Where the 40 s limit stopped it, its result is the best plan found, which is often SIPP's.

![Planning time](study/planning-time.png)

Every trial had a processor core of its own. The raw numbers are in `docs/study/busy-town.csv`. To repeat them:

```
docker compose run --rm --no-deps --user root -v ./docs/study:/o --entrypoint python backend -m app.swarm.study --weights 0.6 0.7 0.8 --cars 3 4 5 6 7 8 --limit 40 --workers 20 --out /o/busy-town.csv
python tools/swarm_study_charts.py docs/study docs/study
```

Use fewer workers than your computer has cores.

**80 vehicles** (one layout each, SIPP, first safe order; all passed the checker)

| Problem | Planning time (s) | Mission time (s) |
|---|---|---|
| Busy crossroads | 1 | 104 |
| Survey site (equal lane blocks; 58 lanes, so some drones stay parked) | 3 | 133 |
| Cross the town | 7 | 75 |
| Crossing paths | 7 | 52 |
| Reach, observe (2 rounds), return: 98% of the ground | 16 | 194 |

Above 10 vehicles the lab takes the first order that works, so these plans are safe but not the cheapest.

## DTAPP-IICR in the other missions

The repair idea is not tied to deliveries, so `repair.py` applies it to the other missions with a search of its own: SIPP
where coming too close has a price instead of being forbidden. Each mission is treated in its own way:

| Mission | What one trip is | Rule for conflicts |
|---|---|---|
| Busy crossroads | From start to goal; a car may drive, wait or fly, weighing time against energy | One car per place and clock step, the same as for SIPP and the ILP |
| Cross the town | The same, with parts of the town joined only by air | Distance, with room for timing errors |
| Survey a site | The lanes are shared out first; a repair may also fly a drone's lanes in the opposite order | Distance |
| Reach, observe, return | A car's whole mission: every stop of 5 s and the way home. No car waits for the team between rounds | Distance |

Measured on 24 December 2026: 10 layouts per row, one core per run, 8 runs side by side, 60 s limit. All 120 DTAPP-IICR
plans and all 120 SIPP plans passed the independent check. Differences are means against SIPP on the same layouts; minus is
better. The cost combines time and energy (80% energy).

| Mission | Vehicles | Conflicts repaired | Cost | Total time | Energy | Planning time, DTAPP-IICR / SIPP |
|---|---|---|---|---|---|---|
| Busy crossroads | 4 | 0 to 4 | +2.6% | +3.1% | +1.6% | 0.02 / 0.02 s |
| Busy crossroads | 20 | 15 to 33 | -0.4% | -0.2% | -0.6% | 0.1 / 0.1 s |
| Busy crossroads | 80 | 137 to 186 | +0.3% | +1.9% | -3.0% | 2.5 / 0.8 s |
| Cross the town | 4 | 0 to 3 | +0.5% | +1.1% | +0.2% | 0.03 / 0.1 s |
| Cross the town | 20 | 5 to 21 | -1.2% | +0.1% | -2.4% | 0.3 / 0.3 s |
| Cross the town | 80 | 73 to 115 | +0.4% | -0.2% | +0.8% | 5.4 / 5.3 s |
| Survey a site | 4 | 3 to 6 | | -0.5% | -0.7% | 2.1 / 3.2 s |
| Survey a site | 20 | 14 to 27 | | -0.5% | -0.1% | 1.5 / 0.8 s |
| Survey a site | 80 | 35 to 55 | | -0.4% | -0.3% | 3.6 / 2.3 s |
| Reach, observe (2 rounds), return | 4 | 0 to 3 | -6.4% | -14.5% | +0.3% | 0.1 / 0.3 s |
| Reach, observe (2 rounds), return | 20 | 5 to 19 | -11.0% | -30.4% | +2.7% | 6.2 / 5.9 s |
| Reach, observe (2 rounds), return | 80 | 78 to 104 | -13.1% | -37.7% | +2.0% | 16.5 / 13.5 s |

- **Where it helps:** reach, observe, return. Most of that gain comes from planning whole missions, so that cars no longer
  wait for each other between rounds, not from the repair alone. The mission itself ends 3% to 15% sooner.
- **Where it does not:** at crossroads with 4 cars, plans cost 2.9% more than the ILP's proven optimum on average (at most
  9.9%); SIPP, which tries several orders, 0.3% (at most 1.1%). In the town the ILP uses a coarser clock, so its costs
  can't be compared directly.
- **Large fleets:** above 10 vehicles the search leans towards the goal (`HURRY`), which is much faster but may take
  slightly dearer paths.
- **Not covered:** *Crossing paths* still uses SIPP only.

Raw data: [all runs](study/repair-missions.csv). Repeat them with `python -m app.swarm.repair_study --out study.csv`.

## Order of work

1. **Done:** solver, validator and tests, with a command-line benchmark.
2. **Done:** mission planning for 2 to 6 drones, live solver view, playback and simulation.
3. **Done:** flying cars, the paper's ILP, and observation missions, in the 3D MAPF Solver.
   City deliveries with DTAPP-IICR were added on 24 December 2026, and the same method for the crossroads, town, survey and
   observation missions; ECBS and CBS are next.
4. **Done:** 3D view, fleets of up to 80 in the lab, and a repeated SIPP and ILP comparison in a busy town.
5. Next: CBS + SIPP as an optimal method for more than 8 vehicles.

## Limits to state clearly

- Wind is included in mission plans as one constant value. No band for stronger wind is computed, unlike single-drone routes.
- Turns and acceleration take no time. Terrain is flat, and buildings on real sites are not modelled.
- One camera spacing serves the whole team: the narrowest camera decides it, so a mixed team may fly more lanes.
- Launch pads are placed next to the area's launch point, not at the drones' own docks.
- An organization can run one solver job at a time. Running jobs are lost if the server restarts; stored plans are not.
- Planning one at a time can miss a solution. A test keeps an example: two drones meeting in a corridor with one side pocket.
- Trees, ponds and the look of the buildings in the 3D view are decoration; heights and positions are the solver's.
- No code sends commands to an aircraft or a robot.
