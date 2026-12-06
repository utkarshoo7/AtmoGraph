# AtmoGraph: Supply Chain Ripple Effect Predictor
Badia 
Internship project for **Sarthak Agarwal** (sarthaktmu2006@gmail.com), Infotact Solutions, assignment **ITS/DSML/1335**.

A disruption hits one facility. AtmoGraph estimates how many days of delay show up at the other facilities after 30, 60, and 90 days.

The companies, routes, and delays are **synthetic**. Real supplier networks are not public, so the project builds a structured fake one, labels it with a ripple simulator, and trains a graph model to reproduce that ripple. It is a learning system. It is not a forecast you can give to a logistics desk.

If you want the ideas explained slowly, read [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md). Start at "How to study this, in order". The written submission is [docs/PROJECT_REPORT.md](docs/PROJECT_REPORT.md). The numbers from the latest training run are in [docs/MODEL_EVALUATION.md](docs/MODEL_EVALUATION.md). The slide deck is [docs/AtmoGraph_Presentation.pptx](docs/AtmoGraph_Presentation.pptx).

Study path, short version:

1. This page, down to the story path.
2. `docs/LEARNING_GUIDE.md` sections 1–5.
3. Run the two terminals below and click a headline.
4. `docs/PROJECT_REPORT.md`, then the evaluation note, then the slides.

## What you hand in

| Deliverable | Where it is |
| --- | --- |
| Source code | `backend/`, `frontend/` |
| Documentation | this file and `docs/LEARNING_GUIDE.md` |
| Project report | `docs/PROJECT_REPORT.md` |
| Presentation | `docs/AtmoGraph_Presentation.pptx` |
| Model evaluation | `data/processed/metrics.json`, `docs/MODEL_EVALUATION.md`, `docs/figures/` |
| Demonstration | the API plus the React page |

## How the pieces fit

```text
headline or a clicked facility
        |
        v
news rules  -->  which node is shocked, and how hard
        |
        v
simulator (the label)          GraphSAGE (the learned copy)
30 days = 1 hop                read layer 1
60 days = 3 hops               read layer 3
90 days = 5 hops               read layer 5
        |
        v
FastAPI  -->  React map
```

An MLP and a tree model are trained on the same node features **without** the edges. They are the baseline. If they match GraphSAGE, the graph layers did not learn the path, and the report should say so.

## Run it on Windows

Use two terminals. Both start in this folder: `C:\Users\agarw\OneDrive\Desktop\Infotact\AtmoGraph`.

Python on this machine is the `py` launcher, not the `python` command from the Store alias.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
.\.venv\Scripts\python -m backend.scripts.generate_graph
.\.venv\Scripts\python -m backend.scripts.eda
.\.venv\Scripts\python -m backend.scripts.train_model
.\.venv\Scripts\python -m backend.scripts.build_presentation
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m uvicorn backend.app.main:app --reload --port 8000
```

Leave that last command running. In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The API docs are at http://127.0.0.1:8000/docs.

Click **Strike halts the Port of Rotterdam**. Dots that turn red are delayed. Switch 30 / 60 / 90 days and watch the delay move further along the story path. Switch to GraphSAGE only after training has written `data/processed/gnn_weights.npz`.

## Folder map

```text
backend/atmograph/generate.py     builds nodes.csv and edges.csv (seed 42)
backend/atmograph/simulate.py     turns a shock into 30/60/90 day labels
backend/atmograph/features.py     the columns the model sees
backend/atmograph/model.py        GraphSAGE in NumPy, plus save/load
backend/atmograph/nlp_engine.py   headline -> facility
backend/atmograph/service.py      in-memory graph used by the API
backend/atmograph/neo4j_client.py optional AuraDB upload
backend/app/main.py               HTTP and websocket
backend/scripts/                  generate, eda, train, slides
frontend/                         the map
data/sample/                      graph CSV and sample headlines
data/processed/                   weights, metrics, precomputed demo
docs/                             report, guide, figures, slides
```

## The story path (memorise this)

```text
Shenzhen Electronics Supplier 1
  -> Shenzhen Electronics Manufacturer 1
  -> Port of Shanghai
  -> Port of Rotterdam          -> Rotterdam warehouse -> Rotterdam retailer
  -> Port of Los Angeles        -> Los Angeles warehouse -> Los Angeles retailer
```

That chain is inserted by hand in `generate.py` so the demo never depends on a lucky random edge. One hop reaches the manufacturer. Five hops reach the Rotterdam retailer. That is why 30 days and 90 days look different.

## Neo4j

Copy `.env.example` to `.env` and paste an AuraDB URI and password. Then:

```powershell
.\.venv\Scripts\python -m backend.scripts.ingest_neo4j
```

Queries you can paste into AuraDB Browser are in `backend/scripts/cypher_queries.cypher`. The website works with no database. The CSV files are the source of truth.

## Honest limits

- Labels come from the simulator, so a high R² means "good at copying the simulator".
- Facility names are templates. Do not describe them as real suppliers.
- The headline matcher is a keyword and name lookup. spaCy is optional and only adds extra place names. It is not a trained classifier.
- If you change `HORIZON_HOPS`, `SHOCK_DAYS`, or the feature columns, retrain. Old weights will not match.

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```

The tests check the story path, the hop counts, the Rotterdam headline, and the API. They do not call Neo4j and they do not need the trained weights.
