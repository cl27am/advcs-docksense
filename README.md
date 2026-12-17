# DockSense

DockSense predicts how many Citi Bike bikes and open docks a station will have when you get there,
up to 60 minutes ahead, and suggests 3 to 5 stations near your start or destination.

- **Backend:** FastAPI + SQLite (`backend/`)
- **Prediction:** LightGBM, checked against two baselines and retrained weekly (`backend/app/predict/`)
- **Frontend:** React + Vite + Leaflet, phone-first (`frontend/`)

The design (algorithm wireframe, features, data tables, feedback screens) is in the
[design doc](https://claude.ai/artifact/ToeEZffsZu2pVYgjiiJ1hn). Planning worksheets are in `milestone docs/`.

## Run it locally

You need Python 3.11+ and Node 20+.

```bash
# 1. Backend
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload        # http://localhost:8000/api/health
```

By default the API also starts the collectors, which save the live Citi Bike feed (every 60 s)
and Open-Meteo weather (every 15 min) into `data/docksense.db`.

```bash
# 2. Frontend, in a second terminal
cd frontend
npm install
npm run dev                          # http://localhost:5173
```

To test on your phone, open the Vite "Network" address. Browsers only give location to pages on
`localhost` or HTTPS, so for a phone you need an HTTPS tunnel (for example `npx localtunnel --port 5173`).

### Try it without the live feed

This fills a separate database with **made-up** commuter-style data and trains a model on it:

```bash
cd backend
export DOCKSENSE_DB=../data/demo.db DOCKSENSE_COLLECT=0
python -m app.jobs.seed_demo
python -m app.jobs.train
uvicorn app.main:app --reload
```

The demo stations are around Midtown. Never mix `demo.db` with real data.

## Collect data first

The model can only learn from history you have saved. Citi Bike publishes live counts but no
history of them, so **start the collector as soon as possible and leave it running**:

```bash
cd backend && python -m app.collect
```

A laptop that sleeps leaves gaps. A Raspberry Pi or a free always-on cloud machine is better.

## Jobs

| Command (from `backend/`) | When | What it does |
| --- | --- | --- |
| `python -m app.collect` | Always running | Saves feed + weather; logs a station only when its counts change |
| `python -m app.jobs.nightly` | Every night | Fills in the real outcome for every prediction the app showed; deletes events older than 12 months |
| `python -m app.jobs.train` | Every week | Builds features, holds out the last week, trains, compares with baselines and the live model, promotes only if better |

`train` needs at least 8 days of history. It prints a table like this (numbers from the synthetic demo,
not real accuracy):

```
 horizon       method  MAE bikes  within 2 bikes  within 2 docks
    15min  persistence       1.12            92%            92%
    15min        model       0.92            92%            92%
```

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/stations?lat&lon&radius_m` | Current counts near a point. Sends an ETag; repeat requests with `If-None-Match` get an empty 304 until the feed changes |
| `GET /api/recommend?path=bike\|dock\|plan&from_lat&from_lon[&to_lat&to_lon][&device_id]` | 3 to 5 stations per end, with predicted counts and the chance of at least 1 bike or dock at arrival |
| `POST /api/events` | Anonymous usage event (`search`, `station_chosen`, `arrival`, ...). Locations rounded to ~100 m |
| `POST /api/feedback` | Answer from the feedback screen at the end of each path |
| `GET /api/model` | Live model version, recent training results, accuracy of predictions riders actually saw |

## How the app saves battery and data

- The backend fetches the 1 MB Citi Bike feed once per minute for everyone; phones only get nearby stations (a few KB).
- Phones poll every 30 s while riding, 60 s while browsing, and not at all when the tab is hidden.
- Unchanged data returns an empty 304.
- Location uses `watchPosition`, high accuracy only during a ride, and ignores moves under 25 m.

## Project layout

```
backend/app/
  main.py            API routes
  db.py              SQLite schema
  collect.py         runs the collectors
  collectors/        gbfs.py (Citi Bike), weather.py (Open-Meteo), calendar.py (holidays, school days)
  predict/           features.py, baselines.py, model.py, evaluate.py, service.py
  recommend.py       ranks stations for each path
  events.py          usage events and feedback
  jobs/              nightly.py, train.py, seed_demo.py
backend/tests/       pytest suite (`cd backend && pytest`)
frontend/src/        App.jsx, components/, hooks/useLocation.js, hooks/useStations.js
data/                database and models (not committed), calendar_overrides.csv
```

## Known limits and next steps

- NYC school breaks are not built in. Add them to `data/calendar_overrides.csv` from the DOE calendar.
- Until a model is trained, chance-of-a-dock uses a simple placeholder (Poisson on the predicted count).
- Rebalancing detection, an event calendar and Server-Sent Events are stretch goals.
- A web app cannot track a ride in the background, so feedback opens when the app is open at arrival.
