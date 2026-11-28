"""Exploratory figures for the synthetic supply chain.

Run from the project root:

    .\\.venv\\Scripts\\python -m backend.scripts.eda
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from backend.atmograph.config import FIGURES, PROCESSED
from backend.atmograph.generate import STORY, load_graph
from backend.atmograph.simulate import (
    build_operator,
    delays_for_horizons,
    graph_stats,
    index_edges,
    shock_vector,
)


def _bar(series: pd.Series, title: str, xlabel: str, path) -> None:
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    series.sort_values(ascending=False).plot(kind="bar", ax=ax, color="#1f4e79")
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel("count")
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def _shock_table(nodes, edges, shocks: dict[str, float], limit: int = 8) -> list[dict]:
    ids = nodes["id"].astype(str).tolist()
    id_to_idx = {node_id: i for i, node_id in enumerate(ids)}
    src, dst, weights = index_edges(edges, id_to_idx)
    operator = build_operator(len(ids), src, dst, weights)
    days = shock_vector(len(ids), id_to_idx, shocks)
    horizons = delays_for_horizons(days, operator)
    order = np.argsort(-horizons[90])[:limit]
    rows = []
    for idx in order:
        row = nodes.iloc[int(idx)]
        rows.append(
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "type": str(row["type"]),
                "city": str(row["city"]),
                "delay_30": round(float(horizons[30][idx]), 2),
                "delay_60": round(float(horizons[60][idx]), 2),
                "delay_90": round(float(horizons[90][idx]), 2),
            }
        )
    return rows


def main() -> None:
    nodes, edges = load_graph()
    stats = graph_stats(nodes, edges)
    FIGURES.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)

    _bar(nodes["type"].value_counts(), "Facilities by role", "role", FIGURES / "node_types.png")
    _bar(nodes["region"].value_counts(), "Facilities by region", "region", FIGURES / "regions.png")
    _bar(edges["relation"].value_counts(), "Routes by relation", "relation", FIGURES / "relations.png")

    degree = pd.concat([edges["source"], edges["target"]]).value_counts()
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    ax.hist(degree.to_numpy(), bins=20, color="#1f4e79")
    ax.set_title("How many routes touch each facility")
    ax.set_xlabel("degree")
    ax.set_ylabel("facilities")
    fig.tight_layout()
    fig.savefig(FIGURES / "degree_hist.png", dpi=140)
    plt.close(fig)

    lead = edges.groupby("relation")["lead_time_days"].mean().sort_values(ascending=False)
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    lead.plot(kind="bar", ax=ax, color="#b42318")
    ax.set_title("Average lead time by route type")
    ax.set_ylabel("days")
    fig.tight_layout()
    fig.savefig(FIGURES / "lead_times.png", dpi=140)
    plt.close(fig)

    colors = {
        "supplier": "#1f4e79",
        "manufacturer": "#0f6e56",
        "port": "#b42318",
        "warehouse": "#e0a106",
        "retailer": "#5c4b32",
    }
    fig, ax = plt.subplots(figsize=(10, 4.8))
    for kind, frame in nodes.groupby("type"):
        ax.scatter(frame["lon"], frame["lat"], s=14, alpha=0.75, label=kind, c=colors.get(kind, "#333"))
    ax.set_title("Synthetic facilities (longitude, latitude)")
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.legend(loc="lower left", ncol=3, frameon=False)
    fig.tight_layout()
    fig.savefig(FIGURES / "world_nodes.png", dpi=140)
    plt.close(fig)

    summary = {
        "synthetic": True,
        "stats": stats,
        "by_type": nodes["type"].value_counts().to_dict(),
        "by_region": nodes["region"].value_counts().to_dict(),
        "by_industry": nodes["industry"].value_counts().to_dict(),
        "by_relation": edges["relation"].value_counts().to_dict(),
        "lead_time_mean_days": edges.groupby("relation")["lead_time_days"].mean().round(2).to_dict(),
        "degree": {
            "min": int(degree.min()),
            "median": float(degree.median()),
            "max": int(degree.max()),
        },
        "rotterdam_strike": _shock_table(nodes, edges, {STORY.rotterdam: 0.8}),
        "shenzhen_fire": _shock_table(nodes, edges, {STORY.supplier: 0.9}),
    }
    path = PROCESSED / "eda_summary.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"stats": stats, "by_type": summary["by_type"], "saved": str(path)}, indent=2))


if __name__ == "__main__":
    main()
