"""Knobs for the synthetic world.

Every number here is a modelling choice, not a measurement from a real port
or factory. Change them only if you understand which stage they affect:

- the simulator (how delay spreads)
- the model (it was trained with these same hops)
- the dashboard (it asks for 30, 60, and 90 days)

If you change HOP counts or SHOCK_DAYS, retrain. Old weights will not match.
"""

# How many diffusion hops represent each forecast horizon.
# 1 hop = direct partners. 5 hops can cross supplier -> factory -> port ->
# port -> warehouse -> retailer on the story path built in generate.py.
HORIZON_HOPS = {30: 1, 60: 3, 90: 5}

# Read the GNN at the layer whose neighbourhood matches that hop count.
# Layer 1 sees 1 hop, layer 3 sees 3 hops, layer 5 sees 5 hops.
HORIZON_LAYER = {30: 1, 60: 3, 90: 5}

N_LAYERS = 5
HIDDEN = 20

# One hop multiplies delay by this, before route weight is applied.
HOP_DECAY = 0.8

# Route weight = exp(-lead_time / LEAD_TAU) * capacity factor.
# A 26-day voyage keeps about exp(-1) ≈ 37% before the other factors.
LEAD_TAU = 26.0

# severity 1.0 becomes this many days of delay at the shocked node itself.
SHOCK_DAYS = 28.0

# Label noise used ONLY while training. The live dashboard uses the clean
# simulator. Noise stops the model memorising a perfect formula.
LABEL_NOISE_SCALE = 0.05
LABEL_NOISE_DAYS = 0.3

TYPES = ["supplier", "manufacturer", "port", "warehouse", "retailer"]
INDUSTRIES = [
    "electronics",
    "automotive",
    "pharma",
    "textiles",
    "energy",
    "food",
    "logistics",
]

# Keyword -> severity in [0, 1]. This is a lookup table, not a trained model.
EVENT_SEVERITY = {
    "earthquake": 0.95,
    "explosion": 0.9,
    "war": 0.95,
    "fire": 0.9,
    "typhoon": 0.85,
    "hurricane": 0.85,
    "cyclone": 0.85,
    "blockade": 0.85,
    "sanction": 0.8,
    "closure": 0.8,
    "strike": 0.75,
    "flood": 0.7,
    "storm": 0.65,
    "cyber": 0.6,
    "shortage": 0.55,
    "delay": 0.4,
}

# Words that suggest the event is about a port rather than a factory.
PORT_HINTS = ("port", "dock", "terminal", "vessel", "shipping", "typhoon", "hurricane", "blockade")
SUPPLIER_HINTS = ("supplier", "component", "parts shortage", "factory fire")
MANUFACTURER_HINTS = ("manufacturer", "plant", "assembly", "factory")
