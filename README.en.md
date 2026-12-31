# Road Priority

**Which roads should a city repair when there is not enough money for all of them?**

[Live site](https://129-151-197-233.sslip.io) · [Full documentation in Russian](README.md)

Residents of Petropavl, Kazakhstan report road defects with a photo. AI finds each defect and grades
how dangerous it is, and an exact algorithm picks the set of repairs with the most benefit for a given
budget. Every score can be opened and explained.

| Analytics | Budget planner |
|---|---|
| ![Analytics](docs/screenshots/en-analytics.png) | ![Planner](docs/screenshots/en-planner.png) |

*The screenshots use synthetic demo data. The live site shows only what people really reported.*

## How it works

1. **Report.** A photo, a point on the map (taken from the photo's GPS when it has one) and a short
   description. Reports of the same type within 15 m are merged into one defect (PostGIS `ST_DWithin`).
2. **AI grading.** Roboflow finds the defects, Gemini grades each one from 1 to 5 against a written
   scale, using objects of known size in the frame. It can doubt a detection or add a missed one.
   A person sees the reason and has the last word. If no model answers, the form says so and does not
   invent a grade.
3. **Priority.** Severity, number of confirmations, road class and age, multiplied by the danger of the
   defect type. The card shows what each factor contributed.
4. **Budget plan.** 0/1 knapsack solved exactly with dynamic programming. You can compare two budgets,
   force a repair into the plan, or change the weights and see whether the choice holds.
5. **Repair check.** AI compares the residents' photo with the one taken after the repair. The status
   changes only when a person confirms it.

## Stack

FastAPI, SQLAlchemy, PostgreSQL 16 + PostGIS, Alembic; plain ES modules and Leaflet without a build
step; Docker Compose, Caddy, Oracle Cloud; pytest, Playwright and GitHub Actions.

## Run it

```bash
docker compose up --build
```

Then open http://localhost:8000. The site starts empty; `AUTO_SEED=true` in `.env` fills it with demo
data. AI keys are optional: without them people choose the type and severity themselves.

## Limits

Repair costs are illustrative rates, not quotes. An AI grade is a first estimate from one photo, not an
inspection. The weights and the danger of each defect type are expert assumptions, not accident statistics.
