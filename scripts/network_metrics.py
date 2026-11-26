"""Structural centrality metrics for the AtmoGraph trade network."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Any

import networkx as nx


METRIC_FIELDS = (
    "in_degree",
    "out_degree",
    "degree_centrality",
    "betweenness_centrality",
)


def calculate_network_metrics(
    graph: nx.DiGraph | nx.MultiDiGraph,
) -> dict[str, dict[str, int | float]]:
    """Calculate structural metrics using each exporter-importer pair once.

    Parallel edges representing different months or HS products are collapsed
    before centrality calculations. These metrics describe network structure,
    not the magnitude of trade flows.
    """
    if not graph.is_directed():
        raise TypeError("Trade network must be a directed graph.")

    structural_graph = nx.DiGraph()
    structural_graph.add_nodes_from(graph.nodes)
    structural_graph.add_edges_from((source, target) for source, target in graph.edges())

    degree_centrality = nx.degree_centrality(structural_graph)
    betweenness_centrality = nx.betweenness_centrality(structural_graph)

    metrics: dict[str, dict[str, int | float]] = {}
    for country in sorted(structural_graph.nodes, key=str):
        metrics[str(country)] = {
            "in_degree": int(structural_graph.in_degree(country)),
            "out_degree": int(structural_graph.out_degree(country)),
            "degree_centrality": float(degree_centrality[country]),
            "betweenness_centrality": float(betweenness_centrality[country]),
        }
    return metrics


def write_metrics_csv(
    metrics: dict[str, dict[str, int | float]],
    output_path: str | Path,
) -> None:
    """Write country metrics to a deterministic CSV file."""
    with Path(output_path).open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(
            output_file,
            fieldnames=("country", *METRIC_FIELDS),
        )
        writer.writeheader()
        for country in sorted(metrics):
            writer.writerow({"country": country, **metrics[country]})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Calculate structural centrality metrics from a trade GraphML file."
    )
    parser.add_argument("input_graphml", help="Path to the input trade graph (.graphml).")
    parser.add_argument("output_csv", help="Path for the metrics CSV output.")
    args = parser.parse_args(argv)

    graph: Any = nx.read_graphml(args.input_graphml)
    metrics = calculate_network_metrics(graph)
    write_metrics_csv(metrics, args.output_csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
