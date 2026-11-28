"""A small GraphSAGE, trained with NumPy.

Why this file exists
--------------------
PyTorch Geometric is awkward to install on Windows. This file is the local
GraphSAGE: the same idea, implemented with NumPy so training does not need torch.

    each layer mixes a node's own vector with the average of its upstream
    nodes, then applies a learned weight and ReLU.

Reading the prediction at layer 1 / 3 / 5 matches the 1 / 3 / 5 hops used for
30 / 60 / 90 days. An MLP baseline uses the same features but never sees
neighbours, so it cannot move a shock downstream.

No metric in this file is hard-coded. `train_model.py` prints whatever this
run produces.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from backend.atmograph.constants import HORIZON_LAYER, N_LAYERS


def message_operator(operator: np.ndarray) -> np.ndarray:
    """Row-normalize the simulator matrix before it enters the network.

    The simulator keeps raw route weights so lead time still matters.
    Stacking five of those layers can blow up. Dividing each row by its
    sum makes every hop a weighted mean. Doing it twice is a no-op when
    each row already sums to 1 (or to 0 for a node with no upstream).
    """
    row = operator.sum(axis=1, keepdims=True)
    return np.divide(operator, np.maximum(row, 1e-8), out=np.zeros_like(operator), where=row > 0)


def sage_forward(hidden, operator, weight, bias):
    neighbour = operator @ hidden
    combined = np.concatenate([hidden, neighbour], axis=1)
    linear = combined @ weight + bias
    return np.maximum(linear, 0.0), (hidden, combined, linear)


def sage_backward(d_out, cache, operator, weight):
    hidden, combined, linear = cache
    width = hidden.shape[1]
    d_linear = d_out * (linear > 0)
    d_weight = combined.T @ d_linear
    d_bias = d_linear.sum(axis=0)
    d_combined = d_linear @ weight.T
    d_hidden = d_combined[:, :width] + operator.T @ d_combined[:, width:]
    return d_hidden, d_weight, d_bias


def _he(rng: np.random.Generator, fan_in: int, fan_out: int) -> np.ndarray:
    return rng.normal(0.0, np.sqrt(2.0 / fan_in), size=(fan_in, fan_out))


@dataclass
class SageModel:
    weights: list[np.ndarray]
    biases: list[np.ndarray]
    heads_w: dict[int, np.ndarray]
    heads_b: dict[int, np.ndarray]
    x_mean: np.ndarray
    x_std: np.ndarray
    y_mean: np.ndarray
    y_std: np.ndarray
    node_ids: np.ndarray
    adam: dict = field(default_factory=dict)

    def predict_raw(self, features: np.ndarray, operator: np.ndarray) -> dict[int, np.ndarray]:
        """Return standardised predictions keyed by horizon."""
        operator = message_operator(operator)
        hidden = features
        outputs = {0: hidden}
        for layer, (weight, bias) in enumerate(zip(self.weights, self.biases), start=1):
            hidden, _ = sage_forward(hidden, operator, weight, bias)
            outputs[layer] = hidden
        predictions = {}
        for horizon, layer in HORIZON_LAYER.items():
            score = outputs[layer] @ self.heads_w[horizon] + self.heads_b[horizon]
            predictions[horizon] = score.reshape(-1)
        return predictions

    def predict_days(self, features: np.ndarray, operator: np.ndarray) -> dict[int, np.ndarray]:
        scaled = (features - self.x_mean) / self.x_std
        raw = self.predict_raw(scaled, operator)
        ordered = [30, 60, 90]
        return {
            horizon: raw[horizon] * float(self.y_std[i]) + float(self.y_mean[i])
            for i, horizon in enumerate(ordered)
        }


def _zero_adam(model: SageModel) -> None:
    moments = {}
    for i, weight in enumerate(model.weights):
        moments[f"W{i}"] = (np.zeros_like(weight), np.zeros_like(weight))
        moments[f"b{i}"] = (np.zeros_like(model.biases[i]), np.zeros_like(model.biases[i]))
    for horizon, weight in model.heads_w.items():
        moments[f"hW{horizon}"] = (np.zeros_like(weight), np.zeros_like(weight))
        moments[f"hb{horizon}"] = (np.zeros_like(model.heads_b[horizon]), np.zeros_like(model.heads_b[horizon]))
    model.adam = {"t": 0, "moments": moments}


def _adam_step(param, grad, moment, step, lr, weight_decay):
    m, v = moment
    grad = grad + weight_decay * param
    m = 0.9 * m + 0.1 * grad
    v = 0.999 * v + 0.001 * (grad * grad)
    mhat = m / (1 - 0.9**step)
    vhat = v / (1 - 0.999**step)
    param -= lr * mhat / (np.sqrt(vhat) + 1e-8)
    return param, (m, v)


def init_model(in_dim: int, x_mean, x_std, y_mean, y_std, node_ids, hidden: int = 20, seed: int = 7) -> SageModel:
    rng = np.random.default_rng(seed)
    weights, biases = [], []
    width = in_dim
    for _ in range(N_LAYERS):
        weights.append(_he(rng, 2 * width, hidden))
        biases.append(np.zeros(hidden))
        width = hidden
    heads_w, heads_b = {}, {}
    for horizon in HORIZON_LAYER:
        heads_w[horizon] = rng.normal(0, np.sqrt(1 / hidden), size=(hidden, 1))
        heads_b[horizon] = np.zeros(1)
    model = SageModel(weights, biases, heads_w, heads_b, x_mean, x_std, y_mean, y_std, np.asarray(node_ids))
    _zero_adam(model)
    return model


def _clip(pairs: list[tuple[str, np.ndarray]], limit: float = 5.0) -> None:
    total = 0.0
    for _, grad in pairs:
        total += float(np.sum(grad * grad))
    norm = np.sqrt(total)
    if norm > limit:
        for _, grad in pairs:
            grad *= limit / (norm + 1e-8)


def train_epoch(
    model: SageModel, graphs: list[dict], lr: float, weight_decay: float = 1e-4, seed: int | None = None
) -> float:
    """One pass over scenario graphs. Each item has X (scaled), Y (scaled), A."""
    order = np.random.default_rng(seed).permutation(len(graphs))
    total = 0.0
    seen = 0
    horizons = [30, 60, 90]
    for idx in order:
        graph = graphs[int(idx)]
        features = graph["X"]
        operator = message_operator(graph["A"])
        hidden = features
        outputs = {0: hidden}
        caches = []
        for weight, bias in zip(model.weights, model.biases):
            hidden, cache = sage_forward(hidden, operator, weight, bias)
            caches.append(cache)
            outputs[len(caches)] = hidden

        preds = {}
        loss = 0.0
        d_heads = {}
        for i, horizon in enumerate(horizons):
            layer = HORIZON_LAYER[horizon]
            pred = (outputs[layer] @ model.heads_w[horizon] + model.heads_b[horizon]).reshape(-1)
            preds[horizon] = pred
            diff = pred - graph["Y"][:, i]
            loss += float(np.mean(diff**2))
            d_heads[horizon] = (2.0 / diff.size) * diff

        grad_w = [np.zeros_like(w) for w in model.weights]
        grad_b = [np.zeros_like(b) for b in model.biases]
        head_gw = {h: np.zeros_like(model.heads_w[h]) for h in model.heads_w}
        head_gb = {h: np.zeros_like(model.heads_b[h]) for h in model.heads_b}

        grad_h = np.zeros_like(outputs[N_LAYERS])
        for layer in range(N_LAYERS, 0, -1):
            for horizon, at in HORIZON_LAYER.items():
                if at == layer:
                    d_y = d_heads[horizon][:, None]
                    head_gw[horizon] += outputs[layer].T @ d_y
                    head_gb[horizon] += d_y.sum(axis=0)
                    grad_h = grad_h + d_y @ model.heads_w[horizon].T
            grad_h, d_w, d_b = sage_backward(grad_h, caches[layer - 1], operator, model.weights[layer - 1])
            grad_w[layer - 1] = d_w
            grad_b[layer - 1] = d_b

        named = []
        for i in range(N_LAYERS):
            named.append((f"W{i}", grad_w[i]))
            named.append((f"b{i}", grad_b[i]))
        for horizon in horizons:
            named.append((f"hW{horizon}", head_gw[horizon]))
            named.append((f"hb{horizon}", head_gb[horizon]))
        _clip(named)

        model.adam["t"] += 1
        step = model.adam["t"]
        moments = model.adam["moments"]
        for i in range(N_LAYERS):
            model.weights[i], moments[f"W{i}"] = _adam_step(
                model.weights[i], grad_w[i], moments[f"W{i}"], step, lr, weight_decay
            )
            model.biases[i], moments[f"b{i}"] = _adam_step(
                model.biases[i], grad_b[i], moments[f"b{i}"], step, lr, 0.0
            )
        for horizon in horizons:
            model.heads_w[horizon], moments[f"hW{horizon}"] = _adam_step(
                model.heads_w[horizon], head_gw[horizon], moments[f"hW{horizon}"], step, lr, weight_decay
            )
            model.heads_b[horizon], moments[f"hb{horizon}"] = _adam_step(
                model.heads_b[horizon], head_gb[horizon], moments[f"hb{horizon}"], step, lr, 0.0
            )
        total += loss
        seen += 1
    return total / max(seen, 1)


def save_model(model: SageModel, path) -> None:
    payload = {
        "x_mean": model.x_mean,
        "x_std": model.x_std,
        "y_mean": model.y_mean,
        "y_std": model.y_std,
        "node_ids": model.node_ids.astype(str),
    }
    for i, (weight, bias) in enumerate(zip(model.weights, model.biases)):
        payload[f"W{i}"] = weight
        payload[f"b{i}"] = bias
    for horizon, weight in model.heads_w.items():
        payload[f"hW{horizon}"] = weight
        payload[f"hb{horizon}"] = model.heads_b[horizon]
    np.savez(path, **payload)


def load_model(path) -> SageModel:
    data = np.load(path, allow_pickle=False)
    weights, biases = [], []
    i = 0
    while f"W{i}" in data:
        weights.append(data[f"W{i}"])
        biases.append(data[f"b{i}"])
        i += 1
    heads_w, heads_b = {}, {}
    for horizon in HORIZON_LAYER:
        heads_w[horizon] = data[f"hW{horizon}"]
        heads_b[horizon] = data[f"hb{horizon}"]
    return SageModel(
        weights=weights,
        biases=biases,
        heads_w=heads_w,
        heads_b=heads_b,
        x_mean=data["x_mean"],
        x_std=data["x_std"],
        y_mean=data["y_mean"],
        y_std=data["y_std"],
        node_ids=data["node_ids"],
    )
