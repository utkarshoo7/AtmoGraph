"""In-memory supply chain used by the API.

CSV + NumPy stay local. Neo4j is a side door for the database assignment,
not a dependency of /predict.
"""

from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
import pandas as pd

from backend.atmograph.config import METRICS_PATH, MODEL_PATH, PRECOMPUTED_PATH, use_precomputed
from backend.atmograph.features import structural_features, with_shocks
from backend.atmograph.generate import STORY, load_graph
from backend.atmograph.model import load_model
from backend.atmograph.nlp_engine import load_sample_news, match_news, sample_by_id
from backend.atmograph.simulate import (
    build_operator,
    delays_for_horizons,
    graph_stats,
    index_edges,
    shock_vector,
)


def _round_map(ids: list[str], values: np.ndarray) -> dict[str, float]:
    return {node_id: round(float(values[i]), 2) for i, node_id in enumerate(ids)}


class Engine:
    def __init__(self) -> None:
        self.nodes, self.edges = load_graph()
        self.ids = self.nodes["id"].astype(str).tolist()
        self.id_to_idx = {node_id: i for i, node_id in enumerate(self.ids)}
        src, dst, weights = index_edges(self.edges, self.id_to_idx)
        self.operator = build_operator(len(self.ids), src, dst, weights)
        self.structural = structural_features(self.nodes, self.edges)
        self.stats = graph_stats(self.nodes, self.edges)
        self.model = load_model(MODEL_PATH) if MODEL_PATH.exists() else None
        self.metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8")) if METRICS_PATH.exists() else None
        if self.model is not None:
            trained = [str(x) for x in self.model.node_ids.tolist()]
            if trained != self.ids:
                # The file belongs to a different graph. Ignore it instead of
                # silently scoring the wrong node.
                self.model = None
                self.model_warning = "Saved model does not match nodes.csv. Run train_model.py again."
            else:
                self.model_warning = ""
        else:
            self.model_warning = "No trained weights yet. Simulation still works. Run train_model.py for GNN numbers."
        self.shocks: dict[str, float] = {}
        self.last_event: dict | None = None

    def reset(self) -> dict:
        self.shocks = {}
        self.last_event = None
        return self.snapshot()

    def apply_shocks(self, shocks: dict[str, float], event: dict) -> dict:
        unknown = [node_id for node_id in shocks if node_id not in self.id_to_idx]
        if unknown:
            raise KeyError(f"Unknown node id: {unknown[0]}")
        self.shocks = {node_id: float(value) for node_id, value in shocks.items()}
        self.last_event = event
        return self.snapshot()

    def apply_text(self, text: str, title: str = "", source: str = "text") -> dict:
        parsed = match_news(text, self.nodes)
        shocks = {match["id"]: match["severity"] for match in parsed["matches"]}
        event = {
            "title": title,
            "text": text,
            "source": source,
            "event_type": parsed["event_type"],
            "severity": parsed["severity"],
            "method": parsed["method"],
            "match_reason": parsed["match_reason"],
            "spacy_entities": parsed["spacy_entities"],
            "matches": parsed["matches"],
        }
        if not shocks:
            self.shocks = {}
            self.last_event = event
            snapshot = self.snapshot()
            snapshot["note"] = (
                "No facility in the synthetic graph matched this text. "
                "Try a sample headline, or name a city from the map."
            )
            return snapshot
        return self.apply_shocks(shocks, event)

    def apply_sample(self, sample_id: str) -> dict:
        item = sample_by_id(sample_id)
        if item is None:
            raise KeyError(sample_id)
        return self.apply_text(item["text"], title=item["title"], source=f"sample:{item['id']}")

    def gnn_days(self) -> dict[int, np.ndarray] | None:
        if self.model is None or use_precomputed():
            return None
        features = with_shocks(self.structural, self.id_to_idx, self.shocks)
        return self.model.predict_days(features, self.operator)

    def snapshot(self) -> dict:
        days = shock_vector(len(self.ids), self.id_to_idx, self.shocks)
        simulated = delays_for_horizons(days, self.operator)
        learned = self.gnn_days()
        horizons = {}
        for horizon, values in simulated.items():
            affected = int(np.sum(values >= 1.0))
            entry = {
                "simulated": _round_map(self.ids, values),
                "affected": affected,
                "max_delay": round(float(values.max()) if len(values) else 0.0, 2),
                "mean_delay": round(float(values.mean()) if len(values) else 0.0, 2),
            }
            if learned is not None:
                entry["gnn"] = _round_map(self.ids, np.maximum(learned[horizon], 0.0))
            horizons[str(horizon)] = entry

        order = np.argsort(-simulated[90])
        top = []
        for idx in order:
            if float(simulated[90][idx]) < 0.05 or len(top) >= 8:
                break
            row = self.nodes.iloc[int(idx)]
            item = {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"],
                "city": row["city"],
                "delay_30": round(float(simulated[30][idx]), 2),
                "delay_60": round(float(simulated[60][idx]), 2),
                "delay_90": round(float(simulated[90][idx]), 2),
            }
            if learned is not None:
                item["gnn_90"] = round(float(max(learned[90][idx], 0.0)), 2)
            top.append(item)

        shocked = []
        for node_id, severity in self.shocks.items():
            row = self.nodes.iloc[self.id_to_idx[node_id]]
            shocked.append({"id": node_id, "name": row["name"], "type": row["type"], "severity": severity})

        return {
            "synthetic": True,
            "event": self.last_event,
            "shocked_nodes": shocked,
            "horizons": horizons,
            "top_risk": top,
            "model_loaded": self.model is not None and not use_precomputed(),
            "using_precomputed": use_precomputed(),
        }

    def node_detail(self, node_id: str) -> dict:
        if node_id not in self.id_to_idx:
            raise KeyError(node_id)
        row = self.nodes.iloc[self.id_to_idx[node_id]].to_dict()
        outgoing = self.edges[self.edges["source"] == node_id].head(8)
        incoming = self.edges[self.edges["target"] == node_id].head(8)
        row["outgoing"] = outgoing.to_dict(orient="records")
        row["incoming"] = incoming.to_dict(orient="records")
        row["synthetic"] = True
        return row

    def graph_payload(self) -> dict:
        nodes = self.nodes[
            ["id", "name", "type", "country", "city", "region", "industry", "lat", "lon", "base_risk"]
        ].to_dict(orient="records")
        edges = self.edges[["source", "target", "relation", "lead_time_days", "capacity"]].to_dict(orient="records")
        return {"synthetic": True, "stats": self.stats, "nodes": nodes, "edges": edges, "story": STORY.__dict__}

    def precomputed_demo(self) -> dict:
        if PRECOMPUTED_PATH.exists():
            return json.loads(PRECOMPUTED_PATH.read_text(encoding="utf-8"))
        return {"note": "Run train_model.py to write precomputed_demo.json"}


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return Engine()


def reset_engine() -> Engine:
    get_engine.cache_clear()
    return get_engine()
