"""Checks that do not need Neo4j, a trained model, or the network."""

from __future__ import annotations

import networkx as nx
import numpy as np
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.atmograph.features import feature_names, structural_features, with_shocks
from backend.atmograph.generate import STORY, generate_frames
from backend.atmograph.nlp_engine import match_news
from backend.atmograph.simulate import (
    build_operator,
    delays_for_horizons,
    index_edges,
    route_weight,
    shock_vector,
)


def test_same_seed_same_graph():
    nodes_a, edges_a = generate_frames(42)
    nodes_b, edges_b = generate_frames(42)
    assert nodes_a.equals(nodes_b)
    assert edges_a.equals(edges_b)
    assert len(nodes_a) > 300
    assert len(edges_a) > len(nodes_a)


def test_story_path_reaches_both_retailers():
    nodes, edges = generate_frames(42)
    graph = nx.DiGraph()
    graph.add_edges_from(zip(edges["source"], edges["target"]))
    assert nx.has_path(graph, STORY.supplier, STORY.rtm_retailer)
    assert nx.has_path(graph, STORY.supplier, STORY.la_retailer)
    assert nx.shortest_path_length(graph, STORY.supplier, STORY.rtm_retailer) == 5


def test_five_hops_reach_the_retailer_and_one_hop_does_not():
    nodes, edges = generate_frames(42)
    ids = nodes["id"].astype(str).tolist()
    id_to_idx = {node_id: i for i, node_id in enumerate(ids)}
    src, dst, weights = index_edges(edges, id_to_idx)
    operator = build_operator(len(ids), src, dst, weights)
    days = shock_vector(len(ids), id_to_idx, {STORY.supplier: 1.0})
    horizons = delays_for_horizons(days, operator)
    retailer = id_to_idx[STORY.rtm_retailer]
    maker = id_to_idx[STORY.manufacturer]
    assert horizons[30][maker] > 1.0
    assert horizons[30][retailer] == 0.0
    assert horizons[90][retailer] > 0.0
    assert horizons[90][retailer] >= horizons[60][retailer]


def test_route_weight_shrinks_when_the_voyage_is_longer():
    short = route_weight(2, 0.8)
    long = route_weight(26, 0.8)
    assert 0 < long < short < 1


def test_feature_width_matches_the_named_columns():
    nodes, edges = generate_frames(42)
    structural = structural_features(nodes, edges)
    full = with_shocks(structural, {node_id: i for i, node_id in enumerate(nodes["id"])}, {STORY.rotterdam: 0.5})
    assert full.shape == (len(nodes), len(feature_names()))
    shock_column = feature_names().index("shock_severity")
    row = int(np.where(nodes["id"].to_numpy() == STORY.rotterdam)[0][0])
    assert full[row, shock_column] == 0.5


def test_rotterdam_strike_headline_selects_the_port():
    nodes, _edges = generate_frames(42)
    parsed = match_news("Dock workers began a strike at the Port of Rotterdam today.", nodes)
    assert parsed["event_type"] == "strike"
    assert parsed["matches"][0]["id"] == STORY.rotterdam
    assert parsed["matches"][0]["severity"] > 0.7


def test_api_shock_then_reset():
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["nodes"] > 100

    shocked = client.post(
        "/simulate-ripple",
        json={"node_id": STORY.rotterdam, "severity": 0.8, "event_type": "strike"},
    )
    assert shocked.status_code == 200
    body = shocked.json()
    # The hit port itself is the largest delay at every horizon. What grows
    # is the downstream retailer, which is two hops away and therefore still
    # zero at the 1-hop (30-day) view.
    assert body["horizons"]["30"]["max_delay"] > 0
    assert body["horizons"]["90"]["affected"] >= body["horizons"]["30"]["affected"]
    retailer_30 = body["horizons"]["30"]["simulated"][STORY.rtm_retailer]
    retailer_90 = body["horizons"]["90"]["simulated"][STORY.rtm_retailer]
    assert retailer_30 == 0
    assert retailer_90 > 0
    assert body["synthetic"] is True

    empty = client.post("/predict", json={"horizon": 15, "model": "simulation"})
    assert empty.status_code == 400

    reset = client.post("/reset")
    assert reset.json()["shocked_nodes"] == []
    assert reset.json()["horizons"]["90"]["max_delay"] == 0


def test_sample_ingest_matches_a_known_headline():
    client = TestClient(app)
    response = client.post("/ingest", json={"sample_id": "shenzhen-fire"})
    assert response.status_code == 200
    shocked = {item["id"] for item in response.json()["shocked_nodes"]}
    assert STORY.supplier in shocked
    client.post("/reset")
