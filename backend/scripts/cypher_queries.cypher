// Useful Cypher once the Python ingest script has loaded the synthetic graph.
// Every Facility node is fake. Do not treat base_risk as a real country score.

// How many facilities of each kind?
MATCH (n:Facility)
RETURN n.type AS type, count(*) AS facilities
ORDER BY facilities DESC;

// Busiest nodes (undirected degree).
MATCH (n:Facility)
OPTIONAL MATCH (n)-[r:CONNECTS]-()
RETURN n.id AS id, n.name AS name, n.type AS type, count(r) AS degree
ORDER BY degree DESC
LIMIT 15;

// Direct partners of the Rotterdam story port.
MATCH (p:Facility {id: 'P-ROTTERDAM'})-[r:CONNECTS]-(m:Facility)
RETURN m.name AS partner, m.type AS type, r.kind AS kind, r.lead_time_days AS lead_time
ORDER BY lead_time;

// Multi-hop path along the electronics story (up to 6 relationships).
MATCH path = (s:Facility {id: 'S-SZ-ELEC-1'})-[:CONNECTS*1..6]->(t:Facility)
WHERE t.type = 'retailer'
RETURN [n IN nodes(path) | n.name] AS route
LIMIT 5;

// Mark a node after a news event. The API does this in memory; this is the
// database version you can show in AuraDB Browser.
MATCH (n:Facility {id: 'P-ROTTERDAM'})
SET n.live_risk = 0.8, n.live_event = 'strike'
RETURN n.name, n.live_risk, n.live_event;
