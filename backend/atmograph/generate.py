"""Build a fake but structured global supply chain.

The graph is synthetic. Company names are templates, not real suppliers.
A few nodes and edges are fixed so the demo story always exists:

    Shenzhen Electronics Supplier 1
      -> Shenzhen Electronics Manufacturer 1
      -> Port of Shanghai
      -> Port of Rotterdam
      -> Rotterdam Electronics Warehouse 1
      -> Rotterdam Electronics Retailer 1

    Port of Shanghai -> Port of Los Angeles -> LA warehouse -> LA retailer
    Port of Singapore -> Port of Rotterdam
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from backend.atmograph.config import EDGES_CSV, NODES_CSV
from backend.atmograph.constants import INDUSTRIES

# city, country, lat, lon, region, has_port
CITIES = [
    ("Rotterdam", "Netherlands", 51.95, 4.48, "Europe", True),
    ("Hamburg", "Germany", 53.55, 9.99, "Europe", True),
    ("Stuttgart", "Germany", 48.78, 9.18, "Europe", False),
    ("Felixstowe", "UK", 51.96, 1.35, "Europe", True),
    ("London", "UK", 51.51, -0.13, "Europe", False),
    ("Singapore", "Singapore", 1.29, 103.85, "Asia", True),
    ("Shanghai", "China", 31.23, 121.47, "Asia", True),
    ("Shenzhen", "China", 22.54, 114.06, "Asia", False),
    ("Tokyo", "Japan", 35.68, 139.69, "Asia", True),
    ("Busan", "South Korea", 35.10, 129.04, "Asia", True),
    ("Taipei", "Taiwan", 25.03, 121.57, "Asia", True),
    ("Mumbai", "India", 19.08, 72.88, "Asia", True),
    ("Chennai", "India", 13.08, 80.27, "Asia", True),
    ("Hyderabad", "India", 17.39, 78.49, "Asia", False),
    ("Hanoi", "Vietnam", 21.03, 105.85, "Asia", False),
    ("Ho Chi Minh City", "Vietnam", 10.82, 106.63, "Asia", True),
    ("Jebel Ali", "UAE", 24.99, 55.06, "Middle East", True),
    ("Los Angeles", "USA", 33.74, -118.27, "North America", True),
    ("Houston", "USA", 29.76, -95.37, "North America", True),
    ("Detroit", "USA", 42.33, -83.05, "North America", False),
    ("Boston", "USA", 42.36, -71.06, "North America", True),
    ("Santos", "Brazil", -23.96, -46.33, "South America", True),
    ("Sao Paulo", "Brazil", -23.55, -46.63, "South America", False),
    ("Melbourne", "Australia", -37.81, 144.96, "Oceania", True),
]

CITY = {row[0]: row for row in CITIES}
CARGO = [name for name in INDUSTRIES if name != "logistics"]

# Quotas include the hand-built story nodes.
QUOTAS = {
    "supplier": 110,
    "manufacturer": 80,
    "port": 0,  # one per port city, plus the story ports
    "warehouse": 60,
    "retailer": 100,
}


def _slug(city: str) -> str:
    return "".join(ch for ch in city.upper() if ch.isalnum())


@dataclass
class StoryIds:
    supplier: str = "S-SZ-ELEC-1"
    manufacturer: str = "M-SZ-ELEC-1"
    shanghai: str = "P-SHANGHAI"
    rotterdam: str = "P-ROTTERDAM"
    singapore: str = "P-SINGAPORE"
    los_angeles: str = "P-LOSANGELES"
    rtm_warehouse: str = "W-RTM-ELEC-1"
    rtm_retailer: str = "R-RTM-ELEC-1"
    la_warehouse: str = "W-LA-ELEC-1"
    la_retailer: str = "R-LA-ELEC-1"
    detroit: str = "M-DET-AUTO-1"


STORY = StoryIds()

# These facilities only receive the hand-written edges below.
# Random routes are not allowed to touch them, so the Shenzhen -> Rotterdam
# walk stays exactly five hops no matter how the rest of the graph is drawn.
STORY_CHAIN = {
    STORY.supplier,
    STORY.manufacturer,
    STORY.shanghai,
    STORY.rotterdam,
    STORY.singapore,
    STORY.los_angeles,
    STORY.rtm_warehouse,
    STORY.rtm_retailer,
    STORY.la_warehouse,
    STORY.la_retailer,
}


def _node(node_id, name, kind, city, industry, base_risk) -> dict:
    city_row = CITY[city]
    return {
        "id": node_id,
        "name": name,
        "type": kind,
        "country": city_row[1],
        "city": city,
        "region": city_row[4],
        "industry": industry,
        "lat": city_row[2],
        "lon": city_row[3],
        "base_risk": round(float(base_risk), 3),
    }


def _story_nodes() -> list[dict]:
    return [
        _node(STORY.supplier, "Shenzhen Electronics Supplier 1", "supplier", "Shenzhen", "electronics", 0.22),
        _node(STORY.manufacturer, "Shenzhen Electronics Manufacturer 1", "manufacturer", "Shenzhen", "electronics", 0.18),
        _node(STORY.shanghai, "Port of Shanghai", "port", "Shanghai", "logistics", 0.28),
        _node(STORY.rotterdam, "Port of Rotterdam", "port", "Rotterdam", "logistics", 0.3),
        _node(STORY.singapore, "Port of Singapore", "port", "Singapore", "logistics", 0.26),
        _node(STORY.los_angeles, "Port of Los Angeles", "port", "Los Angeles", "logistics", 0.24),
        _node(STORY.rtm_warehouse, "Rotterdam Electronics Warehouse 1", "warehouse", "Rotterdam", "electronics", 0.16),
        _node(STORY.rtm_retailer, "Rotterdam Electronics Retailer 1", "retailer", "Rotterdam", "electronics", 0.12),
        _node(STORY.la_warehouse, "Los Angeles Electronics Warehouse 1", "warehouse", "Los Angeles", "electronics", 0.15),
        _node(STORY.la_retailer, "Los Angeles Electronics Retailer 1", "retailer", "Los Angeles", "electronics", 0.11),
        _node(STORY.detroit, "Detroit Automotive Manufacturer 1", "manufacturer", "Detroit", "automotive", 0.2),
    ]


def generate_frames(seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (nodes, edges). Same seed always returns the same graph."""
    rng = np.random.default_rng(seed)
    nodes = _story_nodes()
    seen_ids = {row["id"] for row in nodes}
    name_counts: dict[tuple, int] = {
        ("Shenzhen", "electronics", "Supplier"): 1,
        ("Shenzhen", "electronics", "Manufacturer"): 1,
        ("Rotterdam", "electronics", "Warehouse"): 1,
        ("Rotterdam", "electronics", "Retailer"): 1,
        ("Los Angeles", "electronics", "Warehouse"): 1,
        ("Los Angeles", "electronics", "Retailer"): 1,
        ("Detroit", "automotive", "Manufacturer"): 1,
    }

    def add_random(kind: str, industry: str, city: str, prefix: str, label: str) -> None:
        key = (city, industry, label)
        name_counts[key] = name_counts.get(key, 0) + 1
        number = name_counts[key]
        node_id = f"{prefix}-{_slug(city)[:6]}-{industry[:4].upper()}-{number:03d}"
        if node_id in seen_ids:
            node_id = f"{node_id}-X"
        seen_ids.add(node_id)
        row = _node(
            node_id,
            f"{city} {industry.title()} {label} {number}",
            kind,
            city,
            industry,
            float(rng.uniform(0.05, 0.35)),
        )
        # Spread overlapping facilities so the map is readable.
        row["lat"] = round(row["lat"] + float(rng.uniform(-0.55, 0.55)), 4)
        row["lon"] = round(row["lon"] + float(rng.uniform(-0.55, 0.55)), 4)
        nodes.append(row)

    port_cities = [c for c in CITIES if c[5]]
    for city, *_rest in port_cities:
        port_id = f"P-{_slug(city)}"
        if port_id in seen_ids:
            continue
        seen_ids.add(port_id)
        nodes.append(
            _node(port_id, f"Port of {city}", "port", city, "logistics", float(rng.uniform(0.15, 0.34)))
        )

    kind_plan = [
        ("supplier", "S", "Supplier", CARGO, [c[0] for c in CITIES]),
        ("manufacturer", "M", "Manufacturer", CARGO, [c[0] for c in CITIES]),
        ("warehouse", "W", "Warehouse", CARGO, [c[0] for c in CITIES]),
        ("retailer", "R", "Retailer", CARGO, [c[0] for c in CITIES]),
    ]
    for kind, prefix, label, industries, cities in kind_plan:
        have = sum(1 for row in nodes if row["type"] == kind)
        i = 0
        while have < QUOTAS[kind]:
            add_random(kind, industries[i % len(industries)], cities[i % len(cities)], prefix, label)
            have += 1
            i += 1

    nodes_df = pd.DataFrame(nodes)
    edges = _build_edges(nodes_df, rng)
    edges_df = pd.DataFrame(edges)
    return nodes_df, edges_df


def _pick(rng: np.random.Generator, pool: list[str], k: int, banned: str) -> list[str]:
    choices = [item for item in pool if item != banned]
    if not choices:
        return []
    k = min(k, len(choices))
    picked = rng.choice(np.array(choices, dtype=object), size=k, replace=False)
    return [str(item) for item in np.atleast_1d(picked)]


def _build_edges(nodes: pd.DataFrame, rng: np.random.Generator) -> list[dict]:
    by_type: dict[str, list[dict]] = {kind: [] for kind in QUOTAS}
    for row in nodes.to_dict(orient="records"):
        by_type[row["type"]].append(row)

    seen: set[tuple[str, str]] = set()
    edges: list[dict] = []

    def add(source: str, target: str, relation: str, lead: int, capacity: float, locked: bool = False) -> None:
        if not locked and (source in STORY_CHAIN or target in STORY_CHAIN):
            return
        if source == target or (source, target) in seen:
            return
        seen.add((source, target))
        edges.append(
            {
                "source": source,
                "target": target,
                "relation": relation,
                "lead_time_days": int(lead),
                "capacity": round(float(capacity), 3),
            }
        )

    def same_industry(pool: list[dict], industry: str) -> list[str]:
        matched = [row["id"] for row in pool if row["industry"] == industry]
        return matched or [row["id"] for row in pool]

    for supplier in by_type["supplier"]:
        targets = _pick(rng, same_industry(by_type["manufacturer"], supplier["industry"]), 2, supplier["id"])
        for target in targets:
            add(supplier["id"], target, "supplies", int(rng.integers(3, 9)), float(rng.uniform(0.45, 0.95)))

    ports = by_type["port"]
    for maker in by_type["manufacturer"]:
        same_region = [row["id"] for row in ports if row["region"] == maker["region"]] or [row["id"] for row in ports]
        for target in _pick(rng, same_region, 1, maker["id"]):
            add(maker["id"], target, "exports", int(rng.integers(2, 7)), float(rng.uniform(0.5, 0.95)))

    for port in ports:
        overseas = [row["id"] for row in ports if row["region"] != port["region"]]
        for target in _pick(rng, overseas, 2, port["id"]):
            add(port["id"], target, "sea_lane", int(rng.integers(12, 28)), float(rng.uniform(0.4, 0.9)))
        warehouses = [row["id"] for row in by_type["warehouse"]]
        for target in _pick(rng, warehouses, 2, port["id"]):
            add(port["id"], target, "delivers", int(rng.integers(2, 8)), float(rng.uniform(0.45, 0.9)))

    for warehouse in by_type["warehouse"]:
        retailers = [
            row["id"]
            for row in by_type["retailer"]
            if row["country"] == warehouse["country"] and row["industry"] == warehouse["industry"]
        ] or [row["id"] for row in by_type["retailer"] if row["industry"] == warehouse["industry"]]
        for target in _pick(rng, retailers, 2, warehouse["id"]):
            add(warehouse["id"], target, "sells", int(rng.integers(1, 5)), float(rng.uniform(0.5, 0.95)))

    # The demo path is inserted last so a mentor can always find it.
    forced = [
        (STORY.supplier, STORY.manufacturer, "supplies", 5, 0.84),
        (STORY.manufacturer, STORY.shanghai, "exports", 4, 0.8),
        (STORY.shanghai, STORY.rotterdam, "sea_lane", 22, 0.77),
        (STORY.shanghai, STORY.los_angeles, "sea_lane", 16, 0.74),
        (STORY.singapore, STORY.rotterdam, "sea_lane", 14, 0.7),
        (STORY.rotterdam, STORY.rtm_warehouse, "delivers", 3, 0.82),
        (STORY.rtm_warehouse, STORY.rtm_retailer, "sells", 2, 0.8),
        (STORY.rotterdam, STORY.los_angeles, "sea_lane", 12, 0.68),
        (STORY.los_angeles, STORY.la_warehouse, "delivers", 3, 0.8),
        (STORY.la_warehouse, STORY.la_retailer, "sells", 2, 0.78),
    ]
    for source, target, relation, lead, capacity in forced:
        add(source, target, relation, lead, capacity, locked=True)
    return edges


def write_graph(seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    nodes, edges = generate_frames(seed)
    NODES_CSV.parent.mkdir(parents=True, exist_ok=True)
    nodes.to_csv(NODES_CSV, index=False)
    edges.to_csv(EDGES_CSV, index=False)
    return nodes, edges


def load_graph() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not NODES_CSV.exists() or not EDGES_CSV.exists():
        return write_graph()
    nodes = pd.read_csv(NODES_CSV, dtype={"id": str, "name": str})
    edges = pd.read_csv(EDGES_CSV, dtype={"source": str, "target": str})
    return nodes, edges
