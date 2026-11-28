# Learning guide

Read this after the README, with the code open. The goal is that you can explain every box in the demo without reading the file again.

## How to study this, in order

Do not try to read every file on the first sitting. Use this order.

1. README, the picture titled "How the pieces fit", and the story path. Ten minutes. You should be able to say what 30, 60, and 90 days mean.
2. Sections 1 to 3 of this guide, with `backend/atmograph/simulate.py` and `constants.py` open. Work the three-node example with a calculator until the 18-day hop feels obvious.
3. Section 4, with `features.py` open. Point at the two columns that change when a headline arrives.
4. Section 5, but only the forward step in `model.py` (`sage_forward`). Skip the backward pass until you can already explain one layer in a sentence.
5. Start the API and the page (README, "Run it on Windows"). Click the Rotterdam strike, then the Shenzhen fire. Use section 11 as the script.
6. Read `docs/MODEL_EVALUATION.md` and `docs/PROJECT_REPORT.md`. Practise section 12 out loud.
7. Only after that: `nlp_engine.py`, then `service.py`, then the React page. The page does not contain a second model. It colours dots the API already computed.

If a number in this guide disagrees with `docs/MODEL_EVALUATION.md`, trust that file. It is rewritten from `metrics.json` every time you run `build_presentation`.

## 1. What the letter actually required

The PDF is an internship assignment letter, not a 20-page spec. The named project is **AtmoGraph: Supply Chain Ripple Effect Predictor**. The work it asks for is the normal data-science loop:

1. Understand the question.
2. Get a dataset and clean it.
3. Explore it.
4. Train a model and measure it.
5. Write the code, a report, a slide deck, and the evaluation.
6. Be able to demonstrate it.

"Ripple effect" here means: one facility stops, and the delay walks along the routes to the facilities that depend on it. A normal table model sees one row at a time. A supply chain is a graph, so the model has to see neighbours.

## 2. Why the data is fake, and why that is the correct choice

Public datasets of who-supplies-whom, with lead times and capacities, barely exist. Companies treat them as secrets. Inventing a "real" dataset from memory would be worse than an honest synthetic one.

This project does three honest things:

- It builds a graph with a fixed structure: suppliers feed manufacturers, manufacturers export through ports, ports sail to other ports, ports deliver to warehouses, warehouses sell to retailers.
- It stamps a fixed story path into that graph so a mentor can always find Shenzhen to Rotterdam.
- It labels delay with a formula you can read in `simulate.py`. The model is graded on how well it copies that formula.

Say this sentence in the review: **"The ground truth is simulated. The score measures whether the network learned the graph, not whether it predicts a real port."**

`generate.py` uses `numpy` Generator seed 42. Same seed, same companies, same routes. That is what "reproducible" means here.

## 3. A delay, worked by hand

Ignore the big graph for a minute. Three nodes, one chain.

```text
A --(lead 2 days, capacity 0.8)--> B --(same)--> C
```

Constants from `constants.py`:

- `SHOCK_DAYS = 28`. Severity 1.0 puts 28 days on the node that was hit.
- `HOP_DECAY = 0.8`. Each hop keeps 80 percent before the route weight.
- Route weight = `exp(-lead_time / 26) * (0.35 + 0.65 * capacity)`.

For lead 2 and capacity 0.8:

```text
exp(-2/26) ≈ 0.926
capacity factor = 0.35 + 0.65*0.8 = 0.87
route weight ≈ 0.926 * 0.87 ≈ 0.81
```

A node with one incoming route has in-degree 1, and `sqrt(1) = 1`, so the matrix entry is just `0.8 * 0.81 ≈ 0.64`.

Shock A with severity 1:

```text
start:   A=28    B=0     C=0
hop 1:   A=28    B=18.1  C=0        (30-day view, 1 hop)
hop 2:   A=28    B=18.1  C=11.6     (a 2-hop view)
```

B's new signal is `0.64 * 28 ≈ 18`. C only receives something once B already has a signal, which is hop 2. That is the whole idea of a ripple: **distance in hops is time**.

On the real story path the Rotterdam retailer is 5 hops from the Shenzhen supplier. So:

- 30 days (1 hop) moves the delay to the Shenzhen manufacturer only.
- 90 days (5 hops) can reach the Rotterdam retailer.
- The retailer at 30 days is exactly 0. The test `test_five_hops_reach_the_retailer_and_one_hop_does_not` locks this in.

Cycles can exist on sea lanes (Shanghai to Rotterdam and, somewhere, a route back). The walk is capped at 5 hops, so a cycle adds a bit of extra delay and then stops. It cannot run forever.

## 4. What a row of features looks like

`features.py` builds one vector per facility. The order is part of the model. If you reorder the columns you must retrain.

| Block | What it is |
| --- | --- |
| 5 type columns | supplier, manufacturer, port, warehouse, retailer. One of them is 1. |
| 7 industry columns | electronics, automotive, pharma, textiles, energy, food, logistics. |
| in_degree / 10 | how many routes arrive |
| out_degree / 10 | how many routes leave |
| mean incoming lead / 30 | typical wait on inbound routes |
| base_risk | a made-up number between about 0.05 and 0.35 |
| shock_severity | 0, unless this node was hit, then 0 to 1 |
| is_shocked | 1 if severity is above 0 |

Only the last two columns change when you click a headline. Everything else is the shape of the network.

Dividing degree by 10 and lead time by 30 keeps those numbers near the 0–1 range of the one-hot columns, so one column does not dominate before the scaler runs. Training then z-scores every column using the training scenarios only. The saved file stores that mean and standard deviation, and the API uses the same numbers. Fitting the scaler on the test set would be leakage. This project does not do that.

## 5. GraphSAGE, without the jargon

A normal layer does `relu(x @ W + b)`. It never looks next door.

GraphSAGE (Hamilton, Ying, Leskovec, 2017) does this instead, once per layer:

```text
neighbour = average of the upstream nodes' current vectors
combined  = concatenate(my vector, neighbour vector)
new vector = relu(combined @ W + b)
```

After 1 layer, a node has seen its direct upstream facilities. After 5 layers, it has seen five hops upstream. That is why the code reads:

| Horizon | Hops in the simulator | Layer the network reads |
| --- | --- | --- |
| 30 days | 1 | layer 1 |
| 60 days | 3 | layer 3 |
| 90 days | 5 | layer 5 |

The message matrix is row-normalised before it enters the network (`message_operator` in `model.py`). The simulator keeps raw route weights so a long voyage still matters. Stacking five raw matrices can blow the numbers up. A weighted average cannot.

The implementation is NumPy, including Adam and a backward pass, because PyTorch Geometric is painful to install on Windows and the assignment can be trained on a laptop. The maths is the same idea. You do not need to recite the backward-pass code. You do need to be able to say what one layer computes.

There are three heads, one per horizon, each a linear layer from the hidden vector to one number (days, after undoing the y-scaler).

## 6. Why the other two models exist

| Model | Sees edges? | What a good result means |
| --- | --- | --- |
| GraphSAGE | yes | it used the routes |
| MLP (64, 32) | no | a plain network on the same columns |
| Histogram gradient boosting | no | a strong tree model on the same columns |

Both baselines can see `shock_severity`. They can learn "the hit node is late". They cannot learn "the warehouse two hops downstream is also late" unless that fact is already in the columns, and it is not.

So the comparison that matters is: **on nodes that were not themselves shocked, does GraphSAGE win?**

`mae_affected` in `metrics.json` is the mean absolute error only where the simulator delay is at least 1 day. A graph full of zeros makes every model look brilliant if you average over everyone. That column is the one to talk about.

Training uses 52 scenarios (random ports or suppliers, severity 0.45 to 1, sometimes two or three at once):

- 36 train
- 8 validation, used only to pick the epoch
- 8 test, used once at the end

Training labels have 5% multiplicative noise and 0.3 days of additive noise, then they are clipped at 0. Test labels are the clean simulator. The noise stops the network memorising the exact formula. The early stop waits 6 epochs without a better validation loss, and the saved weights are the best epoch, not the last epoch.

The shuffle seed is `1000 + epoch`, so a second run of `train_model.py` follows the same order.

## 7. How to read the scores

All of these are on the test scenarios, in days.

- **MAE**: average of `|prediction - simulator|`. If MAE is 1.5, a typical facility is off by a day and a half. Lower is better.
- **RMSE**: like MAE, but large mistakes count more, because the error is squared before the square root. Lower is better.
- **R²**: 1 means you matched the simulator's variation perfectly. 0 means you did no better than predicting the average delay. Negative means you did worse than the average. Higher is better. R² on a simulator is not a real-world accuracy.

Open `docs/MODEL_EVALUATION.md` after you train. Quote those numbers. The column to defend is the error on delayed facilities (`mae_affected`), not the average over the whole graph. At 30 days almost everyone is still zero, so the all-nodes MAE can make the MLP look tied with GraphSAGE even when GraphSAGE is much closer on the facilities that actually moved.

On the submitted run, delayed-node MAE at 90 days was about 0.72 days for GraphSAGE and about 3.5 days for the MLP. If you retrain, rebuild the deck so the slides match the file, and quote the new file rather than this sentence:

```powershell
.\.venv\Scripts\python -m backend.scripts.train_model
.\.venv\Scripts\python -m backend.scripts.build_presentation
```

Do not edit the table by hand. The script writes it from `metrics.json`.

## 8. From a headline to a red dot

`nlp_engine.py` does this, in order:

1. Scan the text for words in `EVENT_SEVERITY` (`strike` 0.75, `fire` 0.9, `typhoon` 0.85, ...). The strongest word wins. If none match, the event is a generic disruption at 0.45.
2. If the full facility name is in the text ("Port of Rotterdam"), that node is shocked at the full severity. "Supplier 1" does not match inside "Supplier 10".
3. If no facility name matched, look for a city. A port hint ("dock", "typhoon", "vessel") keeps only ports. Up to three facilities in that city are shocked, at 85% of the severity.
4. If spaCy and the `en_core_web_sm` model are installed, organisation and place entities are fuzzy-matched to facility names at a high cutoff (88). The project runs without that model. The sample headlines do not need it, because they use the full names.

This is a lookup table. A production system would train a classifier on labelled logistics news. The table is here so you can answer "why did this node turn red?" by pointing at a word.

## 9. What the API is doing

`service.py` loads the CSV once and keeps the shock in memory. Nothing is written back to the CSV when you click.

| Call | What it does |
| --- | --- |
| `GET /health` | node count, whether weights loaded |
| `GET /graph` | facilities and routes for the map |
| `GET /state` | current delays at 30, 60, 90, for the simulator and, if trained, GraphSAGE |
| `POST /ingest` | `{ "sample_id": "rotterdam-strike" }` or `{ "text": "..." }` |
| `POST /simulate-ripple` | shock one id at a severity you choose |
| `POST /reset` | clear the shock |
| `GET /metrics` | the last test table |
| `WS /ws` | pushes the new state to the page |

`POST /predict` returns the top 15 delays for one horizon and one model (`simulation` or `gnn`).

The React page is a briefing screen, not a second model. It colours each dot from the delay the API already computed. D3 only places longitude and latitude. React Flow only draws the nine story nodes.

## 10. EDA, in one pass

`python -m backend.scripts.eda` writes:

- `docs/figures/node_types.png` — how many of each role
- `docs/figures/regions.png`
- `docs/figures/relations.png` — supplies, exports, sea_lane, delivers, sells
- `docs/figures/degree_hist.png` — routes touching each facility
- `docs/figures/lead_times.png` — sea lanes are the long ones (about 12 to 28 days)
- `docs/figures/world_nodes.png`
- `data/processed/eda_summary.json` — the same facts, plus the top delays for a Rotterdam strike and a Shenzhen fire

Sea lanes should have a much higher average lead time than `sells`. If they do not, the generator was changed and the picture of "ports are the slow hop" is wrong.

## 11. A demo script you can say out loud

1. Show the health line: a few hundred facilities, routes loaded, weights loaded or not.
2. Say the data is synthetic, and point at the banner.
3. Click the Rotterdam strike. Severity is 0.75 because the word "strike" is in the keyword table, and 0.75 times 28 days is 21 days on the port itself.
   - At 30 days the port, its warehouse, and the Port of Los Angeles are late. The Rotterdam retailer is still 0. It sits two hops downstream: port, then warehouse, then retailer.
   - At 60 and 90 days the Rotterdam retailer is late (about 9 days in the clean simulator at severity 0.8; the headline uses 0.75, so the page will be a little lower). The Los Angeles warehouse and retailer turn up on the same longer horizon.
4. Switch the horizon while you talk. Do not click around at random.
5. Open the story strip. Name the six facilities from Shenzhen, then the Los Angeles branch.
6. Click the Shenzhen fire, or paste `Fire at Shenzhen Electronics Supplier 1`. The matcher should pick that exact id, event type fire, severity 0.9.
   - 30 days (1 hop): the Shenzhen manufacturer is late. Shanghai is still 0.
   - 60 days (3 hops): Shanghai, Rotterdam, and Los Angeles have a delay. The warehouses are still 0.
   - 90 days (5 hops): the warehouses turn up. That is the ripple the project is named for.
7. Open `docs/MODEL_EVALUATION.md` and read the delayed-node MAE, including whether GraphSAGE beat the MLP.
8. If someone asks for the database: show `cypher_queries.cypher`. Say the API does not need AuraDB.

## 12. Questions a mentor will ask

**Why a graph model?** Because the thing you are predicting lives on the neighbours. A row for "Port of Rotterdam" does not contain "Rotterdam Electronics Retailer 1" unless you build that column yourself. The edges already store it.

**Why not just run the simulator in the demo and skip the network?** The simulator is the label. The assignment asks for a model that is trained and scored. The page shows both so you can see where the copy disagrees.

**Is R² of 0.9 good in the real world?** No. It would mean the network copied our formula. It would not mean we know next month's containers.

**What is leakage here?** Using test scenarios to fit the scaler, or tuning on the test MAE, or letting the baseline see a column that already contains the downstream delay. The structural columns do not contain the delay. The shock columns only mark the hit node.

**What happens if the headline names a city we did not invent?** The matcher returns no nodes, the API says so, and the map stays grey. That is the right failure. It should not guess a random port.

**Why is Neo4j optional?** The graph is already in CSV and in a NumPy matrix. Neo4j is there so you can show the same nodes as a queryable database. It is not in the prediction path, so a missing password cannot break the demo.

## 13. What to edit, and what you must retrain after

Safe to edit without retraining:

- colours and layout in `frontend/src`
- sample headlines in `data/sample/sample_news.json`, as long as they name facilities that exist
- the report and this guide

Retrain after you change:

- `HORIZON_HOPS`, `HOP_DECAY`, `SHOCK_DAYS`, `LEAD_TAU`
- the feature list in `features.py`
- `HIDDEN` or `N_LAYERS` in `constants.py`
- the seed or the quotas in `generate.py` (the saved `node_ids` will no longer match, and the API will refuse the old file rather than score the wrong node)

After a retrain, run `build_presentation` again so the slides and `MODEL_EVALUATION.md` follow the new file.

## 14. Glossary

| Word | Meaning in this project |
| --- | --- |
| Node / facility | One supplier, factory, port, warehouse, or retailer |
| Edge / route | A directed "goods move from A to B", with a lead time and a capacity |
| Shock | The event. Severity 0 to 1 on one or more nodes |
| Hop | Crossing one route |
| Horizon | 30, 60, or 90 days, tied to 1, 3, or 5 hops |
| Label | The simulator's delay. What the model is trained to predict |
| Baseline | MLP or trees. Same features, no graph |
| MAE | Average absolute error in days |
| Synthetic | Generated by our code, not measured in the world |
