"""Paths and environment. Secrets stay in `.env`, never in code."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
SAMPLE = DATA / "sample"
PROCESSED = DATA / "processed"
FIGURES = ROOT / "docs" / "figures"

NODES_CSV = SAMPLE / "nodes.csv"
EDGES_CSV = SAMPLE / "edges.csv"
NEWS_JSON = SAMPLE / "sample_news.json"
MODEL_PATH = PROCESSED / "gnn_weights.npz"
METRICS_PATH = PROCESSED / "metrics.json"
PRECOMPUTED_PATH = PROCESSED / "precomputed_demo.json"

load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def use_precomputed() -> bool:
    return env("USE_PRECOMPUTED", "false").lower() in {"1", "true", "yes"}


def cors_origins() -> list[str]:
    raw = env(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    return [part.strip() for part in raw.split(",") if part.strip()]
