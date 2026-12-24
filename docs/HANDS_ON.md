# Hands-on training

Work through these exercises in order and you will have used every main part of AAIP. Allow about an hour.

The files are in the [`practice`](../practice) folder. The photos are AI-generated pictures of a site that does not
exist, with a position and time added so they behave like drone photos. They teach you the product; they do **not**
prove how accurate it is on real photos.

Open <http://localhost:3000>. Every demo account uses the password `demo-password`.

| Account | Use it for |
|---|---|
| `analyst@harborline.demo` | Photos, comparisons, reviews, reports |
| `operator@harborline.demo` | Planning missions |
| `supervisor@harborline.demo` | Approving missions, audit log |
| `admin@harborline.demo` | Connecting devices, importing files, users |

## Exercise 1: Upload photos (analyst)

1. Open **Aerial Data Center → Upload imagery**.
2. Select all nine files in `practice/photos` and upload them.

**Check:**
- The message says *Uploaded 9 photos · 8 on the map*.
- Open `01-coast-day1-normal`. The position and capture time came from the photo.
- Open `09-no-gps-no-time`. It has neither, and AAIP says so instead of guessing.
- On **Operational Picture**, the uploaded photos appear as blue dots.

## Exercise 2: Compare photos (analyst)

Open **Predictive Insights**. Choose a before and an after image, then **Run comparison**. Drag the slider to see both.

| Before | After | What you should see | What it teaches |
|---|---|---|---|
| 03 solar day 1 | 04 solar day 2 | About 5% changed; the largest region is the smoke | A clear, correct result |
| 03 solar day 1 | 05 solar day 3 | 0% changed, no findings | Different light alone should not raise a finding |
| 06 yard day 1 | 07 yard day 2 | About 9% changed, 2 regions, no specific label | It found the crane and container but can't name them |
| 01 coast day 1 | 02 coast day 2 | About 16% changed, 15 regions; some water is labelled smoke | It finds the change, but labels can be wrong |
| 06 yard day 1 | 08 different angle | A warning, then about 44% changed, 27 regions | Photos from different angles give useless results |

**Remember:** the system finds *where* something changed. A person decides *what* it is.

## Exercise 3: Review findings (analyst)

1. Open the coast comparison from exercise 2 and select **Region 2** (*possible fire and smoke*). It is really water.
2. Choose **Recategorize**, pick flooding, write a reason and select **Record decision**.
3. Now choose **Accept**, write what you can see, and record that too.

**Check:** the review history shows both decisions, and *Machine category* still shows the original label.

## Exercise 4: Import a flight log and weather (administrator)

1. Open **Drone & Sensor Fleet → Connect real data**. Name it `Practice drone log`, choose **Drone position / flight
   log**, and create it. Close the key window; you don't need the key for a file.
2. Select the new source, then **Import CSV**. Choose `practice/data/flight-log.csv` and enter `PRACTICE-1` as the drone
   name.
3. Select **Check file**, then import.
4. Repeat with a **Weather station** and `practice/data/weather.csv`.

**Check:**
- The flight log has 40 good rows and 1 rejected row (*lat/lon is out of range*). The bad row is there on purpose.
- The weather file has 24 good rows.
- The source shows **Stale**. That is correct: old data must not look live.

## Exercise 5: Plan and approve a mission (operator, then supervisor)

1. As the operator, open **Mission Planning**, start a new mission and go through the steps to **Create draft &
   simulate routes**.
2. Compare the routes on time, battery left, restricted zones and coverage. Then **Submit**.
3. As the supervisor, open the same mission and **Approve** it.
4. As the operator again, choose **Start Simulation**.

**Check:** the operator can't approve the mission, and routes that break a rule say why. No real aircraft is controlled.

## Exercise 6: Make a report (analyst)

1. Open **Intelligence Reports → New report**, choose Area 3 and generate a draft.
2. Read section 10, *Conflicting or missing evidence*. Write your conclusions, finalise, and export the PDF.
3. As the supervisor, open **Audit Log** and find each step you took.

## Exercise 7: Watch over a secure site

A second fictional organisation, **Ridgeline Secure Depot**, shows the platform protecting its operator's own site.
Sign in as `analyst@ridgeline.demo` (same password).

1. On **Overview**, read the alerts, then open the south perimeter comparison from **Predictive Insights**.
2. Drag the slider and find three things: a gap in the fence and two parked vehicles. Correct any wrong labels.
3. Open **Alerts & Events** and read *Possible gap in the south fence*. The sensor and the drone suggest damage, but the
   night patrol said the fence was intact.
4. Read the event about the yard. The crane matches a booked delivery; the container does not.
5. As `supervisor@ridgeline.demo`, open the mission *South fence re-check*, compare the routes and approve or return it.

**Check:** you can say what is known, what is only possible, and who should check it next. The vehicles being near the
gap does not prove a link, and AAIP never says who anyone is.

## Exercise 8: Fly a team and use the 3D MAPF Solver (operator, then supervisor)

1. Open **Mission Planning** and create a mission for the coastal area with UAV-001, or open one that is still a Draft.
2. Under *Plan with several drones*, tick UAV-002 and UAV-004 and press **Plan 3 drones**. Watch the solver share out the
   lanes and search for each path.
3. Press **Play** on the map. Check that the closest pair stays above 15 m and that every drone has battery left.
4. Select the team plan and submit it. Sign in as the supervisor, approve it, and start the simulation as the operator.
5. Open **3D MAPF Solver** and press **Run the solver**. Six flying cars leave one base, fly over the gap, watch the ground and
   return. The green area should reach about 100%.
6. Click **CF1** under the 3D view to follow one car. Watch its wheels on the road and its rotors in the air.
7. Choose *Flying cars: busy crossroads* with 6 cars. Run it with SIPP, then with the ILP, and compare the two rows.
8. Choose *No coordination* with 8 cars. Red bubbles show where cars would collide. That is why the planner is needed.
9. Choose SIPP with **80** cars. Every plan is checked before it is shown as safe.
10. Choose *Drones: city deliveries* with **100** drones. Watch the log: the first plans contain conflicts, and each repair
    round removes some until none are left. Then play it back; a red block is a no-fly zone while it is closed.
11. Choose *Flying cars: reach, observe, return* and run it with SIPP, then with DTAPP-IICR. Compare *Mission time*: with
    DTAPP-IICR each car moves on as soon as its own observation is done. Switch to *Flat map* to see what each camera sees.

## You are in command when you can answer these

- Which photo pairs are worth comparing, and which are not?
- Where do you correct a wrong label, and is the original kept?
- Why is a source *Stale*?
- Who can approve a mission, and who can't?
- Which claims in a report come from a person, and which from the system?

## Running the platform yourself

Run these in PowerShell from the repository folder.

| To | Command |
|---|---|
| Start | `docker compose up -d` |
| Check it is running | `docker compose ps` |
| See recent errors | `docker compose logs --tail 50 backend` |
| Stop, keeping your data | `docker compose down` |
| Rebuild after a code change | `docker compose up -d --build` |

To go back to the original demo, run `docker compose exec backend python -m app.seed.scenario --reset`. **This erases
everything in the app, including your uploads.**

## Testing with real photos

- Fly the same route at the same height, with the camera pointing straight down, at a similar time of day.
- Use the original files. Messaging apps usually remove the position and time.
- For each comparison, write down: real changes found, real changes missed, and false alarms.
- Only use photos you are authorised to take and store. Use the Northwind organisation, which has no simulated data.
