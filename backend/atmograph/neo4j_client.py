"""Optional Neo4j / AuraDB connection.

The API and the model do not need Neo4j. CSV files are the source of truth
so the project still runs with no account. This module is the graph-database
part of the assignment: push the same nodes and edges, then query them.
"""

from __future__ import annotations

import pandas as pd

from backend.atmograph.config import env


def configured() -> bool:
    return bool(env("NEO4J_URI") and env("NEO4J_PASSWORD") and "xxxxxxxx" not in env("NEO4J_URI"))


def connect():
    if not configured():
        raise RuntimeError(
            "Neo4j is not configured. Copy .env.example to .env and paste your AuraDB URI and password."
        )
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(env("NEO4J_URI"), auth=(env("NEO4J_USERNAME", "neo4j"), env("NEO4J_PASSWORD")))
    driver.verify_connectivity()
    return driver


def ingest(nodes: pd.DataFrame, edges: pd.DataFrame) -> dict:
    driver = connect()
    node_rows = nodes.to_dict(orient="records")
    edge_rows = edges.to_dict(orient="records")
    with driver.session() as session:
        session.run(
            "CREATE CONSTRAINT facility_id IF NOT EXISTS FOR (n:Facility) REQUIRE n.id IS UNIQUE"
        )
        session.run(
            """
            UNWIND $rows AS row
            MERGE (n:Facility {id: row.id})
            SET n.name = row.name, n.type = row.type, n.country = row.country,
                n.city = row.city, n.region = row.region, n.industry = row.industry,
                n.lat = row.lat, n.lon = row.lon, n.base_risk = row.base_risk,
                n.synthetic = true
            """,
            rows=node_rows,
        )
        session.run(
            """
            UNWIND $rows AS row
            MATCH (a:Facility {id: row.source})
            MATCH (b:Facility {id: row.target})
            MERGE (a)-[r:CONNECTS {kind: row.relation}]->(b)
            SET r.lead_time_days = row.lead_time_days, r.capacity = row.capacity
            """,
            rows=edge_rows,
        )
        counts = session.run(
            """
            MATCH (n:Facility)
            OPTIONAL MATCH ()-[r:CONNECTS]->()
            RETURN count(DISTINCT n) AS nodes, count(DISTINCT r) AS edges
            """
        ).single()
    driver.close()
    return {"nodes": counts["nodes"], "edges": counts["edges"]}


def top_connected(limit: int = 10) -> list[dict]:
    driver = connect()
    with driver.session() as session:
        rows = session.run(
            """
            MATCH (n:Facility)
            OPTIONAL MATCH (n)-[r:CONNECTS]-()
            RETURN n.id AS id, n.name AS name, n.type AS type, count(r) AS degree
            ORDER BY degree DESC
            LIMIT $limit
            """,
            limit=limit,
        )
        result = [dict(row) for row in rows]
    driver.close()
    return result
