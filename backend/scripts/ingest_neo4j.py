"""Push the synthetic CSV graph into AuraDB.

Needs NEO4J_URI, NEO4J_USERNAME, and NEO4J_PASSWORD in .env.
Exits with a short message instead of a stack trace when .env is still the sample.
"""

from backend.atmograph.generate import load_graph
from backend.atmograph.neo4j_client import configured, ingest


def main() -> None:
    if not configured():
        print("Neo4j is not configured. The CSV graph still works without it.")
        print("Add your AuraDB URI and password to .env, then run this script again.")
        return
    nodes, edges = load_graph()
    counts = ingest(nodes, edges)
    print(f"AuraDB now has {counts['nodes']} facilities and {counts['edges']} CONNECTS relationships.")


if __name__ == "__main__":
    main()
