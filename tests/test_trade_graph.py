import networkx as nx
import pytest

from scripts.trade_graph import IC_HS_CODES, build_trade_graph


def sample_record(**overrides):
    record = {
        "reporter": "India",
        "partner": "Taiwan",
        "period": "202501",
        "hs_code": "854231",
        "import_value_usd": "1200",
        "quantity_tonnes": "2.5",
    }
    record.update(overrides)
    return record


def test_builds_directed_edge_from_exporter_to_importer():
    graph = build_trade_graph([sample_record()])

    assert isinstance(graph, nx.MultiDiGraph)
    assert graph.has_edge("Taiwan", "India")
    assert not graph.has_edge("India", "Taiwan")


def test_filters_out_of_scope_hs_codes():
    records = [
        sample_record(hs_code="854231"),
        sample_record(hs_code="854290"),
    ]

    graph = build_trade_graph(records)

    assert set(IC_HS_CODES) == {"854231", "854232", "854233", "854239"}
    assert graph.number_of_edges() == 1
    assert graph.has_edge("Taiwan", "India")


def test_aggregates_duplicate_records_for_same_trade_key():
    records = [
        sample_record(import_value_usd="1200", quantity_tonnes="2.5"),
        sample_record(import_value_usd="800", quantity_tonnes="1.5"),
    ]

    graph = build_trade_graph(records)
    edge = graph["Taiwan"]["India"]["202501_854231"]

    assert graph.number_of_edges() == 1
    assert edge["import_value_usd"] == pytest.approx(2000)
    assert edge["quantity_tonnes"] == pytest.approx(4)
    assert edge["quantity_row_count"] == 2
    assert edge["source_row_count"] == 2


def test_missing_quantity_is_preserved_as_none():
    graph = build_trade_graph([sample_record(quantity_tonnes="")])
    edge = graph["Taiwan"]["India"]["202501_854231"]

    assert edge["quantity_tonnes"] is None
    assert edge["quantity_row_count"] == 0


def test_partial_quantity_coverage_does_not_create_a_partial_total():
    records = [
        sample_record(quantity_tonnes="2.5"),
        sample_record(quantity_tonnes=""),
    ]

    graph = build_trade_graph(records)
    edge = graph["Taiwan"]["India"]["202501_854231"]

    assert edge["source_row_count"] == 2
    assert edge["quantity_row_count"] == 1
    assert edge["quantity_tonnes"] is None


def test_rejects_invalid_period():
    with pytest.raises(ValueError, match="period"):
        build_trade_graph([sample_record(period="202513")])


@pytest.mark.parametrize("value", ["-10", "nan", "inf", "not-a-number"])
def test_rejects_invalid_import_values(value):
    with pytest.raises(ValueError):
        build_trade_graph([sample_record(import_value_usd=value)])


def test_skips_self_loops():
    graph = build_trade_graph([sample_record(partner="India")])

    assert graph.number_of_nodes() == 0
    assert graph.number_of_edges() == 0


def test_preserves_period_product_and_relationship_metadata():
    graph = build_trade_graph([sample_record()])
    edge = graph["Taiwan"]["India"]["202501_854231"]

    assert edge["period"] == "202501"
    assert edge["hs_code"] == "854231"
    assert edge["relationship"] == "REPORTED_IMPORT"
    assert edge["source"] == "UN Comtrade"


def test_graphml_round_trip_preserves_trade_edge_data(tmp_path):
    graph = build_trade_graph([sample_record()])
    output_path = tmp_path / "trade_graph.graphml"

    nx.write_graphml(graph, output_path)
    restored_graph = nx.read_graphml(output_path)

    assert isinstance(restored_graph, nx.MultiDiGraph)
    assert restored_graph.has_edge("Taiwan", "India")
    edge = restored_graph["Taiwan"]["India"]["202501_854231"]
    assert edge["period"] == "202501"
    assert edge["hs_code"] == "854231"
    assert float(edge["import_value_usd"]) == pytest.approx(1200)
    assert float(edge["quantity_tonnes"]) == pytest.approx(2.5)
    assert edge["relationship"] == "REPORTED_IMPORT"


def test_normalizes_dotted_hs_code():
    graph = build_trade_graph([sample_record(hs_code="8542.31")])

    assert graph.has_edge("Taiwan", "India")
    edge = graph["Taiwan"]["India"]["202501_854231"]
    assert edge["hs_code"] == "854231"


def test_ignores_out_of_scope_hs_code_before_validating_other_fields():
    record = sample_record(
        reporter="",
        partner="",
        period="invalid",
        hs_code="854290",
        import_value_usd="not-a-number",
    )

    graph = build_trade_graph([record])

    assert graph.number_of_nodes() == 0
    assert graph.number_of_edges() == 0


def test_preserves_separate_edges_for_different_months_and_hs_codes():
    records = [
        sample_record(period="202501", hs_code="854231", import_value_usd="1200"),
        sample_record(period="202502", hs_code="854231", import_value_usd="900"),
        sample_record(period="202501", hs_code="854232", import_value_usd="500"),
    ]

    graph = build_trade_graph(records)

    assert graph.number_of_edges() == 3
    assert set(graph["Taiwan"]["India"]) == {
        "202501_854231",
        "202502_854231",
        "202501_854232",
    }
    assert graph["Taiwan"]["India"]["202501_854231"]["import_value_usd"] == pytest.approx(1200)
    assert graph["Taiwan"]["India"]["202502_854231"]["import_value_usd"] == pytest.approx(900)
    assert graph["Taiwan"]["India"]["202501_854232"]["import_value_usd"] == pytest.approx(500)
