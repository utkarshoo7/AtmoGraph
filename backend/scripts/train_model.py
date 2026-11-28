"""Train the NumPy GraphSAGE and write honest metrics.

Run from the project root:

    .\\.venv\\Scripts\\python -m backend.scripts.train_model

Test labels are the clean simulator. Training labels have a little noise so
the network cannot memorise an exact formula. Nothing in the printed table
is typed in by hand.
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from backend.atmograph.config import FIGURES, METRICS_PATH, MODEL_PATH, PRECOMPUTED_PATH
from backend.atmograph.constants import LABEL_NOISE_DAYS, LABEL_NOISE_SCALE
from backend.atmograph.features import StandardScaler, feature_names, structural_features, with_shocks
from backend.atmograph.generate import STORY, load_graph
from backend.atmograph.model import init_model, load_model, save_model, train_epoch
from backend.atmograph.simulate import build_operator, delays_for_horizons, index_edges, shock_vector


def make_scenarios(node_ids: list[str], types: list[str], count: int, rng: np.random.Generator) -> list[dict]:
    ports = [node_id for node_id, kind in zip(node_ids, types) if kind == "port"]
    suppliers = [node_id for node_id, kind in zip(node_ids, types) if kind == "supplier"]
    scenarios = []
    for _ in range(count):
        k = int(rng.integers(1, 4))
        pool = ports + suppliers if rng.random() < 0.75 else node_ids
        chosen = rng.choice(np.array(pool, dtype=object), size=min(k, len(pool)), replace=False)
        shocks = {str(node_id): float(rng.uniform(0.45, 1.0)) for node_id in np.atleast_1d(chosen)}
        scenarios.append(shocks)
    return scenarios


def targets(shocks, id_to_idx, operator, rng, noise: bool) -> np.ndarray:
    days = shock_vector(len(id_to_idx), id_to_idx, shocks)
    clean = delays_for_horizons(days, operator)
    columns = [clean[h] for h in (30, 60, 90)]
    table = np.column_stack(columns)
    if noise:
        table = table * (1.0 + rng.normal(0.0, LABEL_NOISE_SCALE, size=table.shape))
        table = table + rng.normal(0.0, LABEL_NOISE_DAYS, size=table.shape)
        table = np.maximum(table, 0.0)
    return table


def scores(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    error = y_pred - y_true
    mae = float(np.mean(np.abs(error)))
    rmse = float(np.sqrt(np.mean(error**2)))
    total = float(np.sum((y_true - y_true.mean()) ** 2))
    r2 = None if total < 1e-8 else float(1.0 - np.sum(error**2) / total)
    mask = y_true >= 1.0
    affected = None if not mask.any() else float(np.mean(np.abs(error[mask])))
    return {
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "r2": None if r2 is None else round(r2, 4),
        "mae_affected": None if affected is None else round(affected, 4),
        "affected_rows": int(mask.sum()),
    }


def pack(scenarios, structural, id_to_idx, operator, x_scaler, y_mean, y_std, rng, noise: bool):
    graphs = []
    for shocks in scenarios:
        raw_x = with_shocks(structural, id_to_idx, shocks)
        raw_y = targets(shocks, id_to_idx, operator, rng, noise)
        graphs.append(
            {
                "X": x_scaler.transform(raw_x),
                "Y": (raw_y - y_mean) / y_std,
                "A": operator,
                "shocks": shocks,
            }
        )
    return graphs


def predict_stacked(model, scenarios, structural, id_to_idx, operator) -> np.ndarray:
    columns = []
    for shocks in scenarios:
        features = with_shocks(structural, id_to_idx, shocks)
        pred = model.predict_days(features, operator)
        columns.append(np.column_stack([pred[30], pred[60], pred[90]]))
    return np.vstack(columns)


def true_stacked(scenarios, id_to_idx, operator) -> np.ndarray:
    rng = np.random.default_rng(0)
    return np.vstack([targets(shocks, id_to_idx, operator, rng, noise=False) for shocks in scenarios])


def fit_baselines(x_train, y_train, x_test):
    """Graph-ignorant models: they see the same node features, not the edges."""
    results = {}
    try:
        from sklearn.neural_network import MLPRegressor

        mlp = MLPRegressor(
            hidden_layer_sizes=(64, 32),
            max_iter=40,
            random_state=42,
            early_stopping=True,
            learning_rate_init=0.001,
        )
        mlp.fit(x_train, y_train)
        results["mlp"] = mlp.predict(x_test)
    except Exception as exc:  # pragma: no cover - depends on the local install
        results["mlp_error"] = str(exc)
    try:
        from sklearn.ensemble import HistGradientBoostingRegressor
        from sklearn.multioutput import MultiOutputRegressor

        trees = MultiOutputRegressor(
            HistGradientBoostingRegressor(max_iter=40, max_depth=6, learning_rate=0.08, random_state=42)
        )
        trees.fit(x_train, y_train)
        results["hist_gradient_boosting"] = trees.predict(x_test)
    except Exception as exc:  # pragma: no cover
        results["hist_gradient_boosting_error"] = str(exc)
    return results


def snapshot(model):
    return {
        "weights": [item.copy() for item in model.weights],
        "biases": [item.copy() for item in model.biases],
        "heads_w": {key: value.copy() for key, value in model.heads_w.items()},
        "heads_b": {key: value.copy() for key, value in model.heads_b.items()},
    }


def restore(model, saved) -> None:
    model.weights = saved["weights"]
    model.biases = saved["biases"]
    model.heads_w = saved["heads_w"]
    model.heads_b = saved["heads_b"]


def main() -> None:
    nodes, edges = load_graph()
    ids = nodes["id"].astype(str).tolist()
    types = nodes["type"].astype(str).tolist()
    id_to_idx = {node_id: i for i, node_id in enumerate(ids)}
    src, dst, weights = index_edges(edges, id_to_idx)
    operator = build_operator(len(ids), src, dst, weights)
    structural = structural_features(nodes, edges)

    rng = np.random.default_rng(123)
    scenarios = make_scenarios(ids, types, 52, rng)
    train_s, val_s, test_s = scenarios[:36], scenarios[36:44], scenarios[44:]

    x_rows = np.vstack([with_shocks(structural, id_to_idx, shocks) for shocks in train_s])
    y_rows = np.vstack([targets(shocks, id_to_idx, operator, rng, noise=True) for shocks in train_s])
    x_scaler = StandardScaler().fit(x_rows)
    y_mean = y_rows.mean(axis=0)
    y_std = y_rows.std(axis=0)
    y_std[y_std < 1e-6] = 1.0

    model = init_model(x_rows.shape[1], x_scaler.mean, x_scaler.std, y_mean, y_std, ids)
    train_graphs = pack(train_s, structural, id_to_idx, operator, x_scaler, y_mean, y_std, rng, True)
    val_graphs = pack(val_s, structural, id_to_idx, operator, x_scaler, y_mean, y_std, rng, False)

    best_loss = 1e9
    best_state = snapshot(model)
    wait = 0
    history = []
    for epoch in range(1, 25):
        train_loss = train_epoch(model, train_graphs, lr=0.004, seed=1000 + epoch)
        val_loss = _eval_loss(model, val_graphs)
        history.append({"epoch": epoch, "train_loss": round(train_loss, 5), "val_loss": round(val_loss, 5)})
        print(f"epoch {epoch:02d}  train {train_loss:.4f}  val {val_loss:.4f}", flush=True)
        if not np.isfinite(train_loss):
            print("Stopped: loss is not finite. Weights from the last good epoch are kept.")
            break
        if val_loss < best_loss - 1e-4:
            best_loss = val_loss
            best_state = snapshot(model)
            wait = 0
        else:
            wait += 1
            if wait >= 6:
                print("Early stop: validation loss stopped improving.")
                break
    restore(model, best_state)

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    save_model(model, MODEL_PATH)
    model = load_model(MODEL_PATH)

    y_test = true_stacked(test_s, id_to_idx, operator)
    gnn_hat = predict_stacked(model, test_s, structural, id_to_idx, operator)

    x_train = np.vstack([with_shocks(structural, id_to_idx, shocks) for shocks in train_s])
    y_train_clean = true_stacked(train_s, id_to_idx, operator)
    x_test = np.vstack([with_shocks(structural, id_to_idx, shocks) for shocks in test_s])
    x_train_s = x_scaler.transform(x_train)
    x_test_s = x_scaler.transform(x_test)
    baselines = fit_baselines(x_train_s, y_train_clean, x_test_s)

    horizon_report = {}
    predictions = {"gnn": gnn_hat}
    for name, value in baselines.items():
        if isinstance(value, np.ndarray):
            predictions[name] = value

    for column, horizon in enumerate((30, 60, 90)):
        horizon_report[str(horizon)] = {
            name: scores(y_test[:, column], pred[:, column]) for name, pred in predictions.items()
        }

    # One fixed story, saved so the API can serve it with USE_PRECOMPUTED=true.
    demo_shocks = {STORY.rotterdam: 0.8}
    demo_true = true_stacked([demo_shocks], id_to_idx, operator)
    demo_pred = predict_stacked(model, [demo_shocks], structural, id_to_idx, operator)
    precomputed = {
        "synthetic": True,
        "scenario": "Port of Rotterdam, severity 0.8, strike-sized shock",
        "node_ids": ids,
        "simulated": {
            "30": np.round(demo_true[:, 0], 2).tolist(),
            "60": np.round(demo_true[:, 1], 2).tolist(),
            "90": np.round(demo_true[:, 2], 2).tolist(),
        },
        "gnn": {
            "30": np.round(np.maximum(demo_pred[:, 0], 0), 2).tolist(),
            "60": np.round(np.maximum(demo_pred[:, 1], 0), 2).tolist(),
            "90": np.round(np.maximum(demo_pred[:, 2], 0), 2).tolist(),
        },
    }
    PRECOMPUTED_PATH.write_text(json.dumps(precomputed), encoding="utf-8")

    report = {
        "synthetic": True,
        "warning": "Ground truth is simulated diffusion, not observed logistics delay.",
        "model": "NumPy GraphSAGE (5 layers, hidden 20), compared with an MLP and histogram gradient boosting that do not see edges.",
        "features": feature_names(),
        "split": {"train_scenarios": len(train_s), "val_scenarios": len(val_s), "test_scenarios": len(test_s)},
        "nodes": len(ids),
        "edges": int(len(edges)),
        "best_val_loss": round(float(best_loss), 5),
        "history": history,
        "horizons": horizon_report,
        "units": "days",
        "mae_affected_means": "MAE only on node-rows whose simulated delay is at least 1 day.",
    }
    METRICS_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _plot(y_test, predictions)
    print(json.dumps(horizon_report, indent=2))
    print(f"Saved {MODEL_PATH}")
    print(f"Saved {METRICS_PATH}")


def _eval_loss(model, graphs) -> float:
    total = 0.0
    for graph in graphs:
        raw = model.predict_raw(graph["X"], graph["A"])
        loss = 0.0
        for column, horizon in enumerate((30, 60, 90)):
            diff = raw[horizon] - graph["Y"][:, column]
            loss += float(np.mean(diff**2))
        total += loss
    return total / max(len(graphs), 1)


def _plot(y_test, predictions) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    horizons = ["30", "60", "90"]
    names = [name for name, value in predictions.items() if isinstance(value, np.ndarray)]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = np.arange(len(horizons))
    width = 0.8 / max(len(names), 1)
    for i, name in enumerate(names):
        maes = []
        for column in range(3):
            maes.append(float(np.mean(np.abs(predictions[name][:, column] - y_test[:, column]))))
        ax.bar(x + i * width, maes, width, label=name)
    ax.set_xticks(x + width * (len(names) - 1) / 2)
    ax.set_xticklabels([f"{h} days" for h in horizons])
    ax.set_ylabel("MAE (days)")
    ax.set_title("Held-out scenarios: lower is closer to the simulator")
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIGURES / "mae_comparison.png", dpi=140)
    plt.close(fig)

    if "gnn" in predictions:
        fig, ax = plt.subplots(figsize=(5, 5))
        ax.scatter(y_test[:, 2], np.maximum(predictions["gnn"][:, 2], 0), s=8, alpha=0.35)
        limit = float(max(y_test[:, 2].max(), 1))
        ax.plot([0, limit], [0, limit], color="black", linewidth=1)
        ax.set_xlabel("Simulator delay, 90 days")
        ax.set_ylabel("GNN prediction, 90 days")
        ax.set_title("Test scenarios (synthetic)")
        fig.tight_layout()
        fig.savefig(FIGURES / "gnn_scatter_90.png", dpi=140)
        plt.close(fig)


if __name__ == "__main__":
    main()
