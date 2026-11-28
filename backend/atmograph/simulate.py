"""Turn a shock into 30/60/90-day delay labels.

The simulator is a short diffusion on the graph:

    delay starts as the shock itself (severity x SHOCK_DAYS)
    each hop, every node receives a blend of upstream delay
    the blend respects route lead time, capacity, and hop decay

It is not a forecast of real cargo. It is the ground truth we invent so a
model has something to learn. Live demo and training both call `diffuse`.
Training adds noise afterwards; this file stays clean.
"""

from __future__ import annotations

import math

import networkx as nx
import numpy as np
import pandas as pd

from backend.atmograph.constants import HOP_DECAY, HORIZON_HOPS, LEAD_TAU, SHOCK_DAYS


def route_weight(lead_time_days: float, capacity: float) -> float:
    """How strongly a route passes delay. Always between 0 and 1."""
    capacity = min(max(float(capacity), 0.0), 1.0)
    capacity_factor = 0.35 + 0.65 * capacity
    return math.exp(-float(lead_time_days) / LEAD_TAU) * capacity_factor


def build_operator(
    n: int,
    src: np.ndarray,
    dst: np.ndarray,
    weights: np.ndarray,
    hop_decay: float = HOP_DECAY,
) -> np.ndarray:
    """Matrix A such that one hop is `A @ signal`.

    A[v, u] is the share of u's current signal that arrives at v.
    Dividing by sqrt(in-degree) keeps a busy port from summing ten routes
    into a huge number, without erasing lead time on a simple chain
    (a chain has in-degree 1, and sqrt(1) = 1).
    """
    in_degree = np.zeros(n, dtype=np.float64)
    for v in dst:
        in_degree[int(v)] += 1.0
    scale = np.sqrt(np.maximum(in_degree, 1.0))
    operator = np.zeros((n, n), dtype=np.float64)
    for u, v, weight in zip(src, dst, weights):
        v = int(v)
        operator[v, int(u)] += hop_decay * float(weight) / scale[v]
    return operator


def diffuse(shock_days: np.ndarray, operator: np.ndarray, hops: int) -> np.ndarray:
    """Add `hops` rounds of propagated delay on top of the original shock."""
    delay = np.array(shock_days, dtype=np.float64, copy=True)
    signal = np.array(shock_days, dtype=np.float64, copy=True)
    for _ in range(int(hops)):
        signal = operator @ signal
        delay = delay + signal
    return delay


def delays_for_horizons(shock_days: np.ndarray, operator: np.ndarray) -> dict[int, np.ndarray]:
    return {horizon: diffuse(shock_days, operator, hops) for horizon, hops in HORIZON_HOPS.items()}


def shock_vector(n: int, id_to_idx: dict[str, int], shocks: dict[str, float]) -> np.ndarray:
    """Map {node_id: severity in 0..1} to a days vector."""
    values = np.zeros(n, dtype=np.float64)
    for node_id, severity in shocks.items():
        idx = id_to_idx.get(str(node_id))
        if idx is None:
            continue
        values[idx] = max(0.0, min(float(severity), 1.0)) * SHOCK_DAYS
    return values


def index_edges(edges: pd.DataFrame, id_to_idx: dict[str, int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    src, dst, weights = [], [], []
    for row in edges.itertuples(index=False):
        if row.source not in id_to_idx or row.target not in id_to_idx:
            continue
        src.append(id_to_idx[row.source])
        dst.append(id_to_idx[row.target])
        weights.append(route_weight(row.lead_time_days, row.capacity))
    return (
        np.asarray(src, dtype=np.int32),
        np.asarray(dst, dtype=np.int32),
        np.asarray(weights, dtype=np.float64),
    )


def graph_stats(nodes: pd.DataFrame, edges: pd.DataFrame) -> dict:
    """NetworkX is used for description, not for the delay maths.

    Cycles can exist on sea lanes. Diffusion stays finite because it runs a
    fixed number of hops, so a cycle cannot spin forever.
    """
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes["id"].astype(str))
    graph.add_edges_from(zip(edges["source"].astype(str), edges["target"].astype(str)))
    degrees = [degree for _, degree in graph.degree()]
    return {
        "nodes": int(graph.number_of_nodes()),
        "edges": int(graph.number_of_edges()),
        "weak_components": int(nx.number_weakly_connected_components(graph)),
        "avg_degree": round(float(np.mean(degrees)) if degrees else 0.0, 3),
        "max_degree": int(max(degrees) if degrees else 0),
        "density": round(float(nx.density(graph)), 5),
    }
