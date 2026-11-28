# Model evaluation

These numbers were written by `python -m backend.scripts.build_presentation` from `data/processed/metrics.json`. They are the output of that run. They are not typed in by hand.

Ground truth is the delay simulator in `backend/atmograph/simulate.py`. A low error means the model copied that simulator. It does not mean the model predicts a real port.

## Split

- Training scenarios: 36
- Validation scenarios: 8
- Test scenarios: 8
- Facilities: 367
- Routes: 443
- Best validation loss (standardised): 0.04834

## Test error

The first three error columns are MAE in days, counted only where the simulator delay is at least 1 day. That is the comparison to quote. The GraphSAGE "all nodes" MAE averages in the facilities that stayed at zero, which makes every model look better than it is. R² is on all test rows.

| Horizon | GraphSAGE, delayed | MLP, delayed | Trees, delayed | GraphSAGE, all nodes | GraphSAGE RMSE | GraphSAGE R² |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 30 days | 0.8723 | 4.2957 | 4.6878 | 0.1339 | 0.1818 | 0.9889 |
| 60 days | 0.6397 | 3.6077 | 3.8298 | 0.118 | 0.1734 | 0.9904 |
| 90 days | 0.7188 | 3.489 | 3.7521 | 0.1251 | 0.1919 | 0.9882 |

On this run the overall MAE at 30 days can look like a tie, because most facilities are still zero after one hop. The delayed-node column is where GraphSAGE is supposed to pull ahead. If it does not, say so.

## How to read this

GraphSAGE should beat the MLP when the shock has to travel. The MLP can see that a node was shocked (`shock_severity`) but it cannot see who buys from that node. If the two scores are close, the network mostly learned "a shocked node is delayed" and did not learn the downstream path. Say that out loud in the review if it happens. Do not hide it.

Figures from the same run:

- `docs/figures/mae_comparison.png`
- `docs/figures/gnn_scatter_90.png`
- `docs/figures/node_types.png`
- `docs/figures/world_nodes.png`
