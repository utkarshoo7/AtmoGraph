"""Node features shared by training and the API.

Column order is part of the model. Do not reorder these without retraining.
The last two columns are the only ones that change when news arrives.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.atmograph.constants import INDUSTRIES, TYPES


def feature_names() -> list[str]:
    names = [f"type_{kind}" for kind in TYPES]
    names += [f"industry_{name}" for name in INDUSTRIES]
    names += ["in_degree", "out_degree", "mean_in_lead", "base_risk", "shock_severity", "is_shocked"]
    return names


def structural_features(nodes: pd.DataFrame, edges: pd.DataFrame) -> np.ndarray:
    """Features that stay fixed until the graph itself changes."""
    ids = nodes["id"].astype(str).tolist()
    index = {node_id: i for i, node_id in enumerate(ids)}
    n = len(ids)
    in_degree = np.zeros(n)
    out_degree = np.zeros(n)
    lead_sum = np.zeros(n)
    for row in edges.itertuples(index=False):
        if row.source not in index or row.target not in index:
            continue
        out_degree[index[row.source]] += 1
        dst = index[row.target]
        in_degree[dst] += 1
        lead_sum[dst] += float(row.lead_time_days)
    mean_lead = np.divide(lead_sum, in_degree, out=np.zeros(n), where=in_degree > 0)

    type_oh = np.zeros((n, len(TYPES)))
    industry_oh = np.zeros((n, len(INDUSTRIES)))
    for i, row in enumerate(nodes.itertuples(index=False)):
        if row.type in TYPES:
            type_oh[i, TYPES.index(row.type)] = 1.0
        if row.industry in INDUSTRIES:
            industry_oh[i, INDUSTRIES.index(row.industry)] = 1.0
    base = nodes["base_risk"].to_numpy(dtype=np.float64)
    numeric = np.column_stack([in_degree / 10.0, out_degree / 10.0, mean_lead / 30.0, base])
    return np.hstack([type_oh, industry_oh, numeric]).astype(np.float64)


def with_shocks(structural: np.ndarray, id_to_idx: dict[str, int], shocks: dict[str, float]) -> np.ndarray:
    n = structural.shape[0]
    severity = np.zeros((n, 1))
    for node_id, value in shocks.items():
        idx = id_to_idx.get(str(node_id))
        if idx is not None:
            severity[idx, 0] = max(0.0, min(float(value), 1.0))
    flagged = (severity > 0).astype(np.float64)
    return np.hstack([structural, severity, flagged])


class StandardScaler:
    """Saveable z-score. Fits on training rows, reused at inference."""

    def __init__(self) -> None:
        self.mean = None
        self.std = None

    def fit(self, rows: np.ndarray) -> "StandardScaler":
        self.mean = rows.mean(axis=0)
        self.std = rows.std(axis=0)
        self.std[self.std < 1e-6] = 1.0
        return self

    def transform(self, rows: np.ndarray) -> np.ndarray:
        return (rows - self.mean) / self.std

    def dump(self) -> dict:
        return {"x_mean": self.mean, "x_std": self.std}

    def load(self, mean: np.ndarray, std: np.ndarray) -> "StandardScaler":
        self.mean = mean
        self.std = std
        return self
