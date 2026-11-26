import csv

import networkx as nx
import pytest

from scripts.network_metrics import calculate_network_metrics, main, write_metrics_csv


def build_sample_graph():
    graph = nx.MultiDiGraph()
    graph.add_edge("Taiwan", "India", period="202501", hs_code="854231")
    graph.add_edge("Taiwan", "India", period="202502", hs_code="854232")
    graph.add_edge("Korea", "India", period="202501", hs_code="854231")
    graph.add_edge("India", "Vietnam", period="202501", hs_code="854239")
    return graph


def test_metrics_count_parallel_trade_edges_once():
    metrics = calculate_network_metrics(build_sample_graph())

    assert metrics["Taiwan"]["out_degree"] == 1
    assert metrics["India"]["in_degree"] == 2
    assert metrics["India"]["out_degree"] == 1
    assert metrics["Vietnam"]["in_degree"] == 1


def test_metrics_calculate_degree_and_betweenness_centrality():
    metrics = calculate_network_metrics(build_sample_graph())

    # Four countries: India has three incident structural connections.
    assert metrics["India"]["degree_centrality"] == pytest.approx(0.5)
    assert metrics["India"]["betweenness_centrality"] == pytest.approx(1 / 3)
    assert metrics["Taiwan"]["betweenness_centrality"] == 0.0


def test_metrics_include_isolated_nodes_and_single_node_graph():
    graph = nx.MultiDiGraph()
    graph.add_node("Singapore")

    assert calculate_network_metrics(graph) == {
        "Singapore": {
            "in_degree": 0,
            "out_degree": 0,
            "degree_centrality": 0.0,
            "betweenness_centrality": 0.0,
        }
    }


def test_undirected_graph_is_rejected():
    with pytest.raises(TypeError, match="directed"):
        calculate_network_metrics(nx.Graph())


def test_write_metrics_csv_outputs_header_and_sorted_countries(tmp_path):
    output_path = tmp_path / "metrics.csv"
    write_metrics_csv(calculate_network_metrics(build_sample_graph()), output_path)

    with output_path.open(newline="", encoding="utf-8") as output_file:
        rows = list(csv.DictReader(output_file))

    assert [row["country"] for row in rows] == [
        "India",
        "Korea",
        "Taiwan",
        "Vietnam",
    ]
    assert rows[0]["in_degree"] == "2"


def test_cli_reads_graphml_and_writes_metrics_csv(tmp_path):
    graph_path = tmp_path / "trade.graphml"
    output_path = tmp_path / "metrics.csv"
    nx.write_graphml(build_sample_graph(), graph_path)

    assert main([str(graph_path), str(output_path)]) == 0
    assert output_path.exists()

    with output_path.open(newline="", encoding="utf-8") as output_file:
        rows = list(csv.DictReader(output_file))
    assert len(rows) == 4
