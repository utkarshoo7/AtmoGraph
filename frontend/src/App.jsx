import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as d3 from "d3";
import { Background, Controls, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

const API = "http://127.0.0.1:8000";

const STORY = [
  { id: "S-SZ-ELEC-1", x: 0, y: 30 },
  { id: "M-SZ-ELEC-1", x: 190, y: 30 },
  { id: "P-SHANGHAI", x: 380, y: 30 },
  { id: "P-ROTTERDAM", x: 570, y: 30 },
  { id: "W-RTM-ELEC-1", x: 760, y: 30 },
  { id: "R-RTM-ELEC-1", x: 950, y: 30 },
  { id: "P-LOSANGELES", x: 380, y: 170 },
  { id: "W-LA-ELEC-1", x: 570, y: 170 },
  { id: "R-LA-ELEC-1", x: 760, y: 170 },
];

const STORY_EDGES = [
  ["S-SZ-ELEC-1", "M-SZ-ELEC-1"],
  ["M-SZ-ELEC-1", "P-SHANGHAI"],
  ["P-SHANGHAI", "P-ROTTERDAM"],
  ["P-ROTTERDAM", "W-RTM-ELEC-1"],
  ["W-RTM-ELEC-1", "R-RTM-ELEC-1"],
  ["P-SHANGHAI", "P-LOSANGELES"],
  ["P-LOSANGELES", "W-LA-ELEC-1"],
  ["W-LA-ELEC-1", "R-LA-ELEC-1"],
];

function ink(days) {
  const value = Number(days) || 0;
  if (value < 0.4) return "#8aa0b4";
  if (value < 3) return "#e0a106";
  if (value < 8) return "#d4652f";
  return "#b42318";
}

function project(lon, lat) {
  const projection = d3.geoEquirectangular().scale(148).translate([430, 230]);
  return projection([Number(lon), Number(lat)]);
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [graph, setGraph] = useState(null);
  const [snapshot, setSnapshot] = useState(null);
  const [samples, setSamples] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [horizon, setHorizon] = useState("90");
  const [model, setModel] = useState("simulated");
  const [text, setText] = useState("");
  const [severity, setSeverity] = useState(0.8);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const [healthRes, graphRes, stateRes, newsRes, metricsRes] = await Promise.all([
      axios.get(`${API}/health`),
      axios.get(`${API}/graph`),
      axios.get(`${API}/state`),
      axios.get(`${API}/news/sample`),
      axios.get(`${API}/metrics`),
    ]);
    setHealth(healthRes.data);
    setGraph(graphRes.data);
    setSnapshot(stateRes.data);
    setSamples(newsRes.data.items || []);
    setMetrics(metricsRes.data.status === "not_trained" ? null : metricsRes.data);
    setError("");
  }

  useEffect(() => {
    refresh().catch(() => {
      setError("The API is not running. Start it with the command in the README, then reload this page.");
    });
    const socket = new WebSocket("ws://127.0.0.1:8000/ws");
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "state") setSnapshot(message.payload);
    };
    return () => socket.close();
  }, []);

  const delays = snapshot?.horizons?.[horizon]?.[model] || {};
  const gnnReady = Boolean(snapshot?.horizons?.[horizon]?.gnn);

  const byId = useMemo(() => {
    const map = new Map();
    for (const node of graph?.nodes || []) map.set(node.id, node);
    return map;
  }, [graph]);

  async function run(action) {
    setBusy(true);
    setError("");
    try {
      const response = await action();
      if (response?.data?.state) setSnapshot(response.data.state);
      else if (response?.data?.horizons) setSnapshot(response.data);
    } catch (err) {
      setError(err.response?.data?.detail || err.message);
    } finally {
      setBusy(false);
    }
  }

  const flowNodes = STORY.map((item) => {
    const facility = byId.get(item.id);
    const days = Number(delays[item.id] || 0);
    return {
      id: item.id,
      position: { x: item.x, y: item.y },
      data: {
        label: `${facility?.name || item.id}\n${days.toFixed(1)} days`,
      },
      style: {
        width: 168,
        fontSize: 12,
        whiteSpace: "pre-line",
        background: ink(days),
        color: days >= 0.4 ? "#fffdf8" : "#1c2430",
        border: "1px solid #1c2430",
        borderRadius: 6,
      },
    };
  });

  const flowEdges = STORY_EDGES.map(([source, target], index) => ({
    id: `story-${index}`,
    source,
    target,
    animated: Number(delays[target] || 0) >= 0.4,
    style: { stroke: "#1c2430" },
  }));

  const horizonBlock = snapshot?.horizons?.[horizon];

  return (
    <div className="app">
      <header className="mast">
        <div>
          <p className="kicker">Infotact internship · synthetic demo</p>
          <h1>AtmoGraph</h1>
          <p>
            A disruption at one facility is pushed through the supply chain. The map shows the
            estimated delay after {horizon} days. This is a model of a fake network, not a live port forecast.
          </p>
        </div>
        <div className="health">
          {health ? (
            <>
              <div><strong>{health.nodes}</strong> facilities</div>
              <div><strong>{health.edges}</strong> routes</div>
              <div>{health.model_loaded ? "GraphSAGE weights loaded" : "Simulation only, until you train"}</div>
            </>
          ) : (
            "Waiting for the API"
          )}
        </div>
      </header>

      <div className="banner">
        Every company, route, and delay in this demo was generated for the assignment. Do not use it to
        make a real logistics decision.
      </div>
      {error && <div className="error">{String(error)}</div>}

      <div className="layout">
        <section className="card">
          <h2>Cause a disruption</h2>
          <div className="stack">
            {samples.map((item) => (
              <button
                key={item.id}
                className="sample"
                disabled={busy}
                onClick={() => run(() => axios.post(`${API}/ingest`, { sample_id: item.id }))}
              >
                {item.title}
                <small>{item.id}</small>
              </button>
            ))}
            <textarea
              value={text}
              placeholder="Or paste a headline that names a city or facility, such as: Strike at the Port of Singapore"
              onChange={(event) => setText(event.target.value)}
            />
            <div className="row">
              <button
                className="primary"
                disabled={busy || !text.trim()}
                onClick={() => run(() => axios.post(`${API}/ingest`, { text, title: "Pasted headline" }))}
              >
                Read headline
              </button>
              <button className="ghost" disabled={busy} onClick={() => run(() => axios.post(`${API}/reset`))}>
                Clear
              </button>
            </div>
            <div className="row">
              {["30", "60", "90"].map((value) => (
                <label key={value} className="choice">
                  <input type="radio" checked={horizon === value} onChange={() => setHorizon(value)} />
                  {value} days
                </label>
              ))}
            </div>
            <div className="row">
              <label className="choice">
                <input type="radio" checked={model === "simulated"} onChange={() => setModel("simulated")} />
                Simulator
              </label>
              <label className="choice">
                <input
                  type="radio"
                  checked={model === "gnn"}
                  disabled={!gnnReady}
                  onChange={() => setModel("gnn")}
                />
                GraphSAGE
              </label>
            </div>
            {snapshot?.event && (
              <p className="note">
                {snapshot.event.event_type} · matched by {snapshot.event.match_reason}
                {snapshot.note ? ` · ${snapshot.note}` : ""}
              </p>
            )}
          </div>
        </section>

        <section className="card map-wrap">
          <h2>Where the delay goes</h2>
          <svg viewBox="0 0 860 460" role="img" aria-label="World map of facilities">
            {(graph?.edges || []).map((edge, index) => {
              const source = byId.get(edge.source);
              const target = byId.get(edge.target);
              if (!source || !target) return null;
              const [x1, y1] = project(source.lon, source.lat);
              const [x2, y2] = project(target.lon, target.lat);
              return (
                <line
                  key={`${edge.source}-${edge.target}-${index}`}
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke="#1f4e79"
                  strokeOpacity="0.08"
                />
              );
            })}
            {(graph?.nodes || []).map((node) => {
              const [x, y] = project(node.lon, node.lat);
              const days = Number(delays[node.id] || 0);
              return (
                <circle
                  key={node.id}
                  cx={x}
                  cy={y}
                  r={node.id === selected ? 7 : 3.2 + Math.min(days, 18) / 6}
                  fill={ink(days)}
                  stroke={node.id === selected ? "#1c2430" : "transparent"}
                  onClick={() => setSelected(node.id)}
                >
                  <title>{`${node.name}: ${days.toFixed(1)} days`}</title>
                </circle>
              );
            })}
          </svg>
          <div className="legend">
            <span><i className="swatch" style={{ background: "#8aa0b4" }} /> under 0.4 days</span>
            <span><i className="swatch" style={{ background: "#e0a106" }} /> 0.4–3</span>
            <span><i className="swatch" style={{ background: "#d4652f" }} /> 3–8</span>
            <span><i className="swatch" style={{ background: "#b42318" }} /> over 8 days</span>
          </div>
          {selected && byId.get(selected) && (
            <div className="row" style={{ marginTop: 10 }}>
              <div style={{ flex: 1 }}>
                <strong>{byId.get(selected).name}</strong>
                <div className="note" style={{ color: "var(--muted)" }}>
                  {byId.get(selected).type} · {byId.get(selected).city} · {Number(delays[selected] || 0).toFixed(1)} days
                </div>
              </div>
              <input
                type="range"
                min="0.2"
                max="1"
                step="0.05"
                value={severity}
                onChange={(event) => setSeverity(Number(event.target.value))}
              />
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  run(() =>
                    axios.post(`${API}/simulate-ripple`, {
                      node_id: selected,
                      severity,
                      event_type: "manual",
                    })
                  )
                }
              >
                Shock {severity.toFixed(2)}
              </button>
            </div>
          )}
        </section>

        <section className="card">
          <h2>Largest delays</h2>
          {horizonBlock && (
            <div className="stats">
              <div className="stat"><b>{horizonBlock.affected}</b><span>facilities over 1 day</span></div>
              <div className="stat"><b>{horizonBlock.max_delay}</b><span>max simulator days</span></div>
            </div>
          )}
          <table>
            <thead>
              <tr><th>Facility</th><th>{horizon}d</th></tr>
            </thead>
            <tbody>
              {(snapshot?.top_risk || []).map((item) => (
                <tr key={item.id} onClick={() => setSelected(item.id)} style={{ cursor: "pointer" }}>
                  <td>
                    {item.name}
                    <div style={{ color: "var(--muted)" }}>{item.city}</div>
                  </td>
                  <td className="delay">{Number(delays[item.id] || 0).toFixed(1)}</td>
                </tr>
              ))}
              {!snapshot?.shocked_nodes?.length && (
                <tr><td colSpan="2">No shock yet. Pick a headline.</td></tr>
              )}
            </tbody>
          </table>
        </section>
      </div>

      <section className="card flow-wrap">
        <h2>The fixed story path</h2>
        <p style={{ marginTop: 0, color: "var(--muted)" }}>
          Shenzhen electronics supplier to the Rotterdam retailer, with a branch through Los Angeles.
          Colour is the delay at the horizon you selected.
        </p>
        <div className="flow">
          <ReactFlow nodes={flowNodes} edges={flowEdges} fitView nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}>
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </section>

      {metrics?.horizons && (
        <section className="card metrics">
          <h2>Held-out error, in days</h2>
          <p style={{ marginTop: 0, color: "var(--muted)" }}>
            Error is in days, only on facilities the simulator marked at least 1 day late. Most facilities stay at zero, so an average over everyone hides the path. These rows are the last training run, not the headline you just clicked.
          </p>
          <table>
            <thead>
              <tr>
                <th>Horizon</th>
                <th>GraphSAGE</th>
                <th>MLP</th>
                <th>Trees</th>
                <th>GraphSAGE R²</th>
              </tr>
            </thead>
            <tbody>
              {["30", "60", "90"].map((key) => (
                <tr key={key}>
                  <td>{key} days</td>
                  <td>{metrics.horizons[key]?.gnn?.mae_affected ?? "—"}</td>
                  <td>{metrics.horizons[key]?.mlp?.mae_affected ?? "—"}</td>
                  <td>{metrics.horizons[key]?.hist_gradient_boosting?.mae_affected ?? "—"}</td>
                  <td>{metrics.horizons[key]?.gnn?.r2 ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
