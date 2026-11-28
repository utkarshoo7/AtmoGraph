"""Build the slide deck and the evaluation note from the latest training run.

    .\\.venv\\Scripts\\python -m backend.scripts.build_presentation
"""

from __future__ import annotations

import json

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from backend.atmograph.config import FIGURES, METRICS_PATH, PROCESSED, ROOT

INK = RGBColor(0x1C, 0x24, 0x30)
SEA = RGBColor(0x1F, 0x4E, 0x79)
PAPER = RGBColor(0xF3, 0xEF, 0xE6)
ALERT = RGBColor(0xB4, 0x23, 0x18)
WHITE = RGBColor(0xFF, 0xFD, 0xF8)
MUTED = RGBColor(0x5C, 0x66, 0x75)


def _load(path, fallback):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return fallback


def _box(slide, left, top, width, height, fill):
    shape = slide.shapes.add_shape(1, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.fill.background()
    # Drop the shadow pptx adds by default on some shapes.
    sp_pr = shape._element
    effect = sp_pr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst")
    if effect is not None:
        sp_pr.remove(effect)
    return shape


def _text(slide, text, left, top, width, height, size=18, bold=False, color=INK, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    run = paragraph.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = "Calibri"
    return box


def _bullets(slide, lines, left, top, width, height, size=20):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.level = 0
        paragraph.space_after = Pt(8)
        run = paragraph.add_run()
        run.text = line
        run.font.size = Pt(size)
        run.font.color.rgb = INK
        run.font.name = "Calibri"


def _blank(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _box(slide, 0, 0, prs.slide_width, prs.slide_height, PAPER)
    _box(slide, 0, 0, Inches(0.18), prs.slide_height, SEA)
    return slide


def _mae(metrics, horizon, model, field="mae_affected"):
    try:
        return metrics["horizons"][str(horizon)][model][field]
    except (KeyError, TypeError):
        return "—"


def write_evaluation(metrics: dict, eda: dict) -> None:
    rows = []
    for horizon in ("30", "60", "90"):
        block = metrics.get("horizons", {}).get(horizon, {})
        rows.append(
            f"| {horizon} days | {block.get('gnn', {}).get('mae_affected', '—')} | "
            f"{block.get('mlp', {}).get('mae_affected', '—')} | "
            f"{block.get('hist_gradient_boosting', {}).get('mae_affected', '—')} | "
            f"{block.get('gnn', {}).get('mae', '—')} | "
            f"{block.get('gnn', {}).get('rmse', '—')} | {block.get('gnn', {}).get('r2', '—')} |"
        )
    split = metrics.get("split", {})
    stats = eda.get("stats", {})
    body = f"""# Model evaluation

These numbers were written by `python -m backend.scripts.build_presentation` from `data/processed/metrics.json`. They are the output of that run. They are not typed in by hand.

Ground truth is the delay simulator in `backend/atmograph/simulate.py`. A low error means the model copied that simulator. It does not mean the model predicts a real port.

## Split

- Training scenarios: {split.get('train_scenarios', '—')}
- Validation scenarios: {split.get('val_scenarios', '—')}
- Test scenarios: {split.get('test_scenarios', '—')}
- Facilities: {metrics.get('nodes', stats.get('nodes', '—'))}
- Routes: {metrics.get('edges', stats.get('edges', '—'))}
- Best validation loss (standardised): {metrics.get('best_val_loss', '—')}

## Test error

The first three error columns are MAE in days, counted only where the simulator delay is at least 1 day. That is the comparison to quote. The GraphSAGE "all nodes" MAE averages in the facilities that stayed at zero, which makes every model look better than it is. R² is on all test rows.

| Horizon | GraphSAGE, delayed | MLP, delayed | Trees, delayed | GraphSAGE, all nodes | GraphSAGE RMSE | GraphSAGE R² |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(rows)}

On this run the overall MAE at 30 days can look like a tie, because most facilities are still zero after one hop. The delayed-node column is where GraphSAGE is supposed to pull ahead. If it does not, say so.

## How to read this

GraphSAGE should beat the MLP when the shock has to travel. The MLP can see that a node was shocked (`shock_severity`) but it cannot see who buys from that node. If the two scores are close, the network mostly learned "a shocked node is delayed" and did not learn the downstream path. Say that out loud in the review if it happens. Do not hide it.

Figures from the same run:

- `docs/figures/mae_comparison.png`
- `docs/figures/gnn_scatter_90.png`
- `docs/figures/node_types.png`
- `docs/figures/world_nodes.png`
"""
    (ROOT / "docs" / "MODEL_EVALUATION.md").write_text(body, encoding="utf-8")


def main() -> None:
    metrics = _load(METRICS_PATH, {})
    eda = _load(PROCESSED / "eda_summary.json", {})
    if not metrics:
        raise SystemExit("metrics.json is missing. Run python -m backend.scripts.train_model first.")

    docs = ROOT / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    write_evaluation(metrics, eda)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    prs.core_properties.title = "AtmoGraph: Supply Chain Ripple Effect Predictor"
    prs.core_properties.author = "Sarthak Agarwal"
    prs.core_properties.subject = "Infotact Solutions internship project"

    slide = _blank(prs)
    _box(slide, Inches(0.18), 0, Inches(13.2), Inches(7.5), INK)
    _text(slide, "INFOTACT SOLUTIONS  ·  DATA ASSOCIATE L1", Inches(0.7), Inches(1.5), Inches(11), Inches(0.4), 14, True, RGBColor(0xE0, 0xA1, 0x06))
    _text(slide, "AtmoGraph", Inches(0.7), Inches(2.1), Inches(11), Inches(0.9), 60, True, WHITE)
    _text(slide, "Supply Chain Ripple Effect Predictor", Inches(0.7), Inches(3.15), Inches(11), Inches(0.5), 28, False, PAPER)
    _text(
        slide,
        "Sarthak Agarwal\nsarthaktmu2006@gmail.com\nSynthetic graph  ·  delay simulator  ·  GraphSAGE\nAssignment ITS/DSML/1335",
        Inches(0.7),
        Inches(4.3),
        Inches(10),
        Inches(1.8),
        18,
        False,
        PAPER,
    )

    slide = _blank(prs)
    _text(slide, "What the assignment asked for", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "Collect and preprocess a dataset that can support a prediction.",
            "Explore it, then design, train, and evaluate a machine-learning model.",
            "Hand in source code, documentation, a project report, a presentation, and the evaluation.",
            "The named project is AtmoGraph: how a disruption spreads through a supply chain.",
        ],
        Inches(0.6),
        Inches(1.4),
        Inches(12),
        Inches(4.5),
        24,
    )

    slide = _blank(prs)
    _text(slide, "The question the model answers", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "A port, supplier, or plant is hit. Who else waits, and for about how many days?",
            "30 days looks one hop away. 60 days looks three hops. 90 days looks five hops.",
            "Five hops is enough to walk the story: supplier, factory, port, port, warehouse, retailer.",
            "The answer is a delay in days on every facility, not a single yes or no.",
        ],
        Inches(0.6),
        Inches(1.4),
        Inches(12),
        Inches(4.8),
        24,
    )

    stats = eda.get("stats", {})
    by_type = eda.get("by_type", {})
    slide = _blank(prs)
    _text(slide, "The data is synthetic, on purpose", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            f"{stats.get('nodes', '—')} facilities and {stats.get('edges', '—')} directed routes. Seed 42 rebuilds the same graph.",
            "Roles: " + ", ".join(f"{name} {count}" for name, count in by_type.items()) + ".",
            "Names are templates (Shenzhen Electronics Supplier 1). They are not real companies.",
            "Real supplier networks are private. A public internship cannot train on one honestly.",
            "The simulator is the label. Training teaches the model to copy that ripple, not history.",
        ],
        Inches(0.55),
        Inches(1.35),
        Inches(12),
        Inches(5.4),
        22,
    )

    slide = _blank(prs)
    _text(slide, "How a shock becomes a label", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "Severity 1.0 is 28 days of delay on the hit node itself.",
            "Each hop, a neighbour receives hop-decay 0.8 times a route weight.",
            "Route weight falls when the voyage is long, and rises when capacity is high.",
            "Busy nodes are scaled by the square root of in-degree so one port does not explode.",
            "The walk stops after a fixed number of hops, so a cycle cannot spin forever.",
            "Training adds a little noise. The dashboard and the test labels stay clean.",
        ],
        Inches(0.55),
        Inches(1.3),
        Inches(12),
        Inches(5.5),
        22,
    )

    slide = _blank(prs)
    _text(slide, "Three models, one test", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "GraphSAGE, written in NumPy: each layer mixes a node with its upstream neighbours.",
            "Layer 1, 3, and 5 are read as the 30, 60, and 90 day forecasts. Five layers, width 20.",
            "MLP: same features, no edges. It can see who was shocked. It cannot see who they supply.",
            "Histogram gradient boosting: also no edges. A strong table model, still blind to the path.",
            "52 shock scenarios. 36 train, 8 validation, 8 test. Early stop on validation loss.",
        ],
        Inches(0.55),
        Inches(1.3),
        Inches(12),
        Inches(5.5),
        22,
    )

    slide = _blank(prs)
    _text(slide, "Error on facilities that are actually late", Inches(0.55), Inches(0.3), Inches(12), Inches(0.55), 32, True)
    _text(
        slide,
        "MAE in days, only where the simulator delay is at least 1 day. Lower is closer.",
        Inches(0.7),
        Inches(1.05),
        Inches(12),
        Inches(0.4),
        16,
        False,
        MUTED,
    )
    _text(
        slide,
        "Horizon          GraphSAGE          MLP          Trees",
        Inches(0.7),
        Inches(1.55),
        Inches(11),
        Inches(0.4),
        20,
        True,
        SEA,
    )
    lines = []
    for horizon, label in (("30", "30 days"), ("60", "60 days"), ("90", "90 days")):
        lines.append(
            f"{label:<16} {_mae(metrics, horizon, 'gnn'):<18} {_mae(metrics, horizon, 'mlp'):<14} {_mae(metrics, horizon, 'hist_gradient_boosting')}"
        )
    _text(slide, "\n".join(lines), Inches(0.7), Inches(2.1), Inches(11), Inches(2.2), 22, False, INK)
    r2_90 = metrics.get("horizons", {}).get("90", {}).get("gnn", {}).get("r2", "—")
    _text(
        slide,
        f"GraphSAGE R² at 90 days: {r2_90}. Full table: docs/MODEL_EVALUATION.md. Scatter: docs/figures/gnn_scatter_90.png.",
        Inches(0.55),
        Inches(4.6),
        Inches(6.5),
        Inches(1.4),
        16,
        False,
        MUTED,
    )
    picture = FIGURES / "mae_comparison.png"
    if picture.exists():
        slide.shapes.add_picture(str(picture), Inches(7.3), Inches(1.5), Inches(5.4), Inches(2.9))

    slide = _blank(prs)
    _text(slide, "What else the project does", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "A rules matcher reads a headline and attaches it to a facility or a city.",
            "FastAPI serves the graph, the shock, and both forecasts. A React page draws the map.",
            "Neo4j is optional. The same CSV can be pushed to AuraDB. The demo does not need it.",
            "Sample headlines: Rotterdam strike, Singapore typhoon, Shenzhen fire, Shanghai sanctions.",
        ],
        Inches(0.55),
        Inches(1.4),
        Inches(12),
        Inches(4.5),
        24,
    )

    slide = _blank(prs)
    _text(slide, "What this project is not", Inches(0.55), Inches(0.35), Inches(12), Inches(0.6), 32, True)
    _bullets(
        slide,
        [
            "Not a forecast of real cargo, and not evidence about a real company.",
            "Not a trained news classifier. The event type is a keyword table you can read.",
            "If GraphSAGE does not beat the MLP, the honest sentence is that the graph layers under-fit.",
            "Changing hop counts or SHOCK_DAYS without retraining makes the saved weights meaningless.",
        ],
        Inches(0.55),
        Inches(1.4),
        Inches(12),
        Inches(4.8),
        24,
    )

    slide = _blank(prs)
    _box(slide, Inches(0.18), 0, Inches(13.2), Inches(7.5), INK)
    _text(slide, "Thank you", Inches(0.7), Inches(2.2), Inches(11), Inches(0.8), 48, True, WHITE)
    _text(
        slide,
        "Sarthak Agarwal\nAtmoGraph  ·  Supply Chain Ripple Effect Predictor\nCode, report, and this deck are in the project folder.",
        Inches(0.7),
        Inches(3.3),
        Inches(11),
        Inches(1.6),
        20,
        False,
        PAPER,
    )

    out = docs / "AtmoGraph_Presentation.pptx"
    prs.save(out)
    print(f"Wrote {out}")
    print(f"Wrote {docs / 'MODEL_EVALUATION.md'}")


if __name__ == "__main__":
    main()
