# Project report

**AtmoGraph: Supply Chain Ripple Effect Predictor**

| | |
| --- | --- |
| Intern | Sarthak Agarwal |
| Email | sarthaktmu2006@gmail.com |
| Organisation | Infotact Solutions |
| Role | Data Associate L1, Data Science and Machine Learning |
| Reference | ITS/DSML/1335 |
| Assignment date | 30 October 2026 |

This report is the written submission. The line-by-line explanation of the code is in `docs/LEARNING_GUIDE.md`. The score table is in `docs/MODEL_EVALUATION.md`, which is generated from the training file so it cannot drift from the run.

## 1. What the letter asked for, and where it is

The assignment letter does not give a column list or a model name. It names the project and the normal data-science loop. This is how that loop was filled in.

| Asked for | What was done |
| --- | --- |
| Understand the question | One facility is disrupted. Estimate the delay, in days, at the other facilities after 30, 60, and 90 days. |
| Collect and preprocess data | A synthetic supply chain, seed 42, written to `data/sample/nodes.csv` and `data/sample/edges.csv`. Real supplier maps are not public. |
| Exploratory analysis | `python -m backend.scripts.eda` writes `docs/figures/` and `data/processed/eda_summary.json`. |
| Design, train, and evaluate a model | A 5-layer GraphSAGE in NumPy, compared with an MLP and a tree model that do not see the routes. |
| Document the work | This report, the learning guide, and the README. |
| Source code | `backend/` and `frontend/`. |
| Presentation | `docs/AtmoGraph_Presentation.pptx`. |
| Evaluation results | `data/processed/metrics.json` and `docs/MODEL_EVALUATION.md`. |
| Demonstration | FastAPI on port 8000 and the React page on port 5173. |

## 2. The question, in one picture

Goods move in one direction. A delay moves in the same direction.

```text
Shenzhen Electronics Supplier 1
  -> Shenzhen Electronics Manufacturer 1
  -> Port of Shanghai
  -> Port of Rotterdam          -> Rotterdam warehouse -> Rotterdam retailer
  -> Port of Los Angeles        -> Los Angeles warehouse -> Los Angeles retailer
```

That chain is written by hand in `generate.py`. Random routes are not allowed to touch these ten facilities, so the walk is always five hops from the supplier to the Rotterdam retailer. One hop is the 30-day view. Three hops is 60 days. Five hops is 90 days. Distance in the graph is the stand-in for time.

A table model sees one facility at a time. It can see that this facility was the one in the headline. It cannot see who buys from them unless that fact is stored as an edge and the model is allowed to read edges. That is why the main model is a graph model, and why the other two models are kept: they are the proof that the edges mattered.

## 3. Data

The generator builds 367 facilities and 443 directed routes.

| Role | Count |
| --- | ---: |
| Supplier | 110 |
| Manufacturer | 80 |
| Port | 17 |
| Warehouse | 60 |
| Retailer | 100 |

Regions: Asia 167, Europe 87, North America 58, South America 27, Middle East 14, Oceania 14. Industries are electronics, automotive, pharma, textiles, energy, food, and logistics (the ports).

Each route has a relation, a lead time in days, and a capacity between 0 and 1.

| Relation | Meaning | Average lead time |
| --- | --- | ---: |
| supplies | supplier to manufacturer | 5.4 days |
| exports | manufacturer to a port | 3.8 days |
| sea_lane | port to port | 18.4 days |
| delivers | port to warehouse | 4.7 days |
| sells | warehouse to retailer | 2.5 days |

Sea lanes are the slow hop. That is the fact the lead-time chart is there to show.

The graph is sparse: average degree about 2.4, 31 weakly connected pieces. One of those pieces is the story chain, kept separate on purpose so a random edge cannot invent a shortcut. A shock in the random part of the graph stays inside its own piece. That is a limit of this dataset, and it is also why the demo uses the story chain rather than a random click.

Names such as "Shenzhen Electronics Supplier 1" are templates. They are not real companies, and `base_risk` is a made-up number between about 0.05 and 0.35. Nothing in this file should be quoted as a fact about a port.

## 4. How a shock becomes a label

There is no public history of "this strike caused 9 days of delay at that retailer". The label is a short diffusion, in `simulate.py`, so the model has a target that uses the routes.

- Severity 1.0 puts 28 days on the hit facility (`SHOCK_DAYS`).
- Each hop multiplies by 0.8, then by a route weight.
- Route weight is `exp(-lead_time / 26) * (0.35 + 0.65 * capacity)`. A long voyage passes less delay. A fuller route passes more.
- Dividing by the square root of in-degree stops a busy node from adding ten incoming routes into a huge number. A simple chain has in-degree 1, so that division does nothing and the story path stays readable.
- The walk stops after a fixed number of hops, so a cycle cannot run forever.

Training labels then get a little noise (5% multiplicative, 0.3 days additive, clipped at 0). The test labels and the dashboard stay clean. The noise is there so the network cannot memorise the formula exactly.

Worked example, severity 0.8 on the Port of Rotterdam (0.8 × 28 = 22.4 days on the port):

| Facility | 30 days (1 hop) | 60 days (3 hops) | 90 days (5 hops) |
| --- | ---: | ---: | ---: |
| Port of Rotterdam | 22.4 | 22.4 | 22.4 |
| Rotterdam Electronics Warehouse 1 | 14.1 | 14.1 | 14.1 |
| Rotterdam Electronics Retailer 1 | 0 | 9.1 | 9.1 |
| Port of Los Angeles | 6.3 | 6.3 | 6.3 |
| Los Angeles warehouse | 0 | 3.9 | 3.9 |
| Los Angeles retailer | 0 | 2.5 | 2.5 |

The retailer is two hops from the port, so it is exactly zero in the 30-day view. That single fact is the thing to point at in a review. The headline button uses the word "strike", which the keyword table scores at 0.75, so the page will show slightly smaller numbers than this table.

The same idea from the other end, a fire (severity 0.9) at Shenzhen Electronics Supplier 1:

| Facility | 30 days | 60 days | 90 days |
| --- | ---: | ---: | ---: |
| The supplier itself | 25.2 | 25.2 | 25.2 |
| Shenzhen manufacturer | 14.9 | 14.9 | 14.9 |
| Port of Shanghai | 0 | 8.9 | 8.9 |
| Port of Rotterdam | 0 | 1.8 | 1.8 |
| Rotterdam warehouse | 0 | 0 | 1.2 |

Thirty days reaches the factory. Sixty days reaches the ports. Ninety days reaches the warehouse. The delay gets smaller as it travels, which is what the 0.8 hop decay is for.

## 5. What the model sees

`features.py` builds one vector per facility. The order of the columns is part of the saved model.

- 5 columns for the role (one of them is 1)
- 7 columns for the industry
- in-degree / 10, out-degree / 10, mean incoming lead time / 30, base risk
- shock severity, and a flag that is 1 if this facility was hit

Only the last two change when you click a headline. Training z-scores every column using the training scenarios only, and saves the mean and standard deviation. The API reuses those numbers. Fitting them on the test set would leak the test into the model.

GraphSAGE (Hamilton, Ying, Leskovec, 2017), implemented in NumPy in `model.py`:

```text
neighbour = average of the upstream facilities' current vectors
combined  = concatenate(my vector, neighbour vector)
new vector = relu(combined @ W + b)
```

After one layer a facility has seen its direct suppliers of goods (the upstream nodes). After five layers it has seen five hops upstream. The 30-day head reads layer 1, the 60-day head reads layer 3, and the 90-day head reads layer 5. Hidden width is 20. The optimiser is Adam, with early stopping on validation loss. The saved weights are the best epoch, not the last epoch.

The message matrix is row-normalised before it enters the network, so five stacked layers stay a weighted average. The simulator itself keeps the raw route weights, so lead time still shapes the label.

Two baselines see the same columns and no edges:

- an MLP with hidden layers 64 and 32
- histogram gradient boosting, one tree model per horizon

They can learn "the facility in the headline is late". They cannot learn "the warehouse two hops downstream is also late".

Split: 52 shock scenarios (random ports or suppliers, severity 0.45 to 1, sometimes two or three at once). 36 train, 8 validation, 8 test. The test set is used once, at the end.

## 6. Results

Ground truth is the simulator. A low error means the network copied that simulator. It does not mean the model knows what a real terminal will do next month.

Error below is mean absolute error in days, only on test rows where the simulator delay is at least 1 day. Averaging over the zeros makes every model look strong, and at 30 days it can even make the MLP look slightly better. The delayed-node column is the one that matches the question.

| Horizon | GraphSAGE | MLP | Trees | GraphSAGE R² (all rows) |
| --- | ---: | ---: | ---: | ---: |
| 30 days | 0.87 | 4.30 | 4.69 | 0.989 |
| 60 days | 0.64 | 3.61 | 3.83 | 0.990 |
| 90 days | 0.72 | 3.49 | 3.75 | 0.988 |

GraphSAGE is about four to five times closer on the facilities that are actually late. That is the evidence that the graph layers used the routes. Training stopped after epoch 20 because validation loss had not improved for six epochs; the weights that were kept are from epoch 14 (best validation loss about 0.048 on the standardised targets).

Charts from the same run:

- `docs/figures/mae_comparison.png`
- `docs/figures/gnn_scatter_90.png`
- `docs/figures/node_types.png`, `regions.png`, `relations.png`, `degree_hist.png`, `lead_times.png`, `world_nodes.png`

If you retrain, these sentences go stale. Run `python -m backend.scripts.build_presentation` and quote `docs/MODEL_EVALUATION.md` instead of this table.

## 7. From a headline to the map

`nlp_engine.py` is a lookup, not a trained classifier.

1. The strongest keyword wins: strike 0.75, fire 0.9, typhoon 0.85, sanction 0.8, and so on. If none match, the event is a generic disruption at 0.45.
2. If the full facility name is in the text, that facility is shocked at the full severity. "Supplier 1" does not match inside "Supplier 10".
3. If no facility name matched, a city name is used. A port hint such as "dock" or "typhoon" keeps only ports. Up to three facilities in that city are shocked, at 85% of the severity.
4. spaCy is optional. If `en_core_web_sm` is installed, place and organisation phrases are fuzzy-matched at a cutoff of 88. The sample headlines do not need it.

The API holds the graph in memory. Clicking does not rewrite the CSV. The React page only colours dots. D3 places longitude and latitude. React Flow draws the nine story facilities.

Neo4j is optional. With an AuraDB password in `.env`, `python -m backend.scripts.ingest_neo4j` uploads the same CSV. Queries are in `backend/scripts/cypher_queries.cypher`. The prediction path never calls the database, so a missing password cannot break the demo.

## 8. What this project is not

- It is not a forecast you can hand to a logistics desk. The labels were invented by the simulator.
- The companies are not real.
- The headline matcher is not a news model. You can point at the keyword that turned a node red.
- R² near 0.99 means the network copied our formula on this test split. It does not mean we know next month's containers.
- Changing `HORIZON_HOPS`, `SHOCK_DAYS`, the feature columns, the hidden size, or the graph seed without retraining makes the saved weights score the wrong thing. The API refuses a weight file whose node ids do not match `nodes.csv`.

## 9. How to reproduce

From the project folder, with the `py` launcher:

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

In a second terminal: `cd frontend`, `npm install`, `npm run dev`. Open http://localhost:5173.

The checks in `backend/tests/test_pipeline.py` lock the story path, the hop counts, the Rotterdam headline, and the API. They do not need Neo4j and they do not need the trained weights.
