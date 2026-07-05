# Day 1 — GCN Kafka setup + historical fixtures

## 1. GCN Kafka credentials (~5 min, manual — this step can't be scripted)
1. Go to https://gcn.nasa.gov/quickstart and sign in / create an account.
2. Under "Create Credentials," pick a name, select the
   `gcn.nasa.gov/kafka-public-consumer` scope, and generate a
   client_id / client_secret.
3. Copy `.env.example` to `.env` and fill in `GCN_CLIENT_ID` / `GCN_CLIENT_SECRET`.

## 2. Install dependencies
```
pip install -r requirements.txt
```

## 3. Smoke-test the live Kafka listener
```
PYTHONPATH=src python -m beacon.ingestion.gcn_listener
```
LVK sends a mock (`M...`) alert on `igwn.gwalert` roughly once an hour —
that confirms the pipe works end to end without waiting for a real event.

## 4. Pull historical fixtures for validation
```
python scripts/fetch_historical_fixtures.py --run O3 --group CBC --limit 10
```
Saves metadata + skymap per superevent to `fixtures/O3/<superevent_id>/`.
This is the ground-truth set PRD §16's acceptance criteria validate
against — rerun with `--run O4` once O3 is covered.

## Next (Day 2 per the sprint plan)
HEALPix skymap parsing + GLADE galaxy catalog cross-match (astroquery)
against these fixtures.
