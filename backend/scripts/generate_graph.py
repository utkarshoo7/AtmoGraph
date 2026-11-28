"""Write nodes.csv and edges.csv."""

from backend.atmograph.config import EDGES_CSV, NODES_CSV
from backend.atmograph.generate import write_graph
from backend.atmograph.simulate import graph_stats


def main() -> None:
    nodes, edges = write_graph()
    stats = graph_stats(nodes, edges)
    print(f"Wrote {len(nodes)} nodes -> {NODES_CSV}")
    print(f"Wrote {len(edges)} edges -> {EDGES_CSV}")
    print(stats)


if __name__ == "__main__":
    main()
