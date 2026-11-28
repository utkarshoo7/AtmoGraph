"""Read a headline and point it at graph nodes.

Order of attempts:
1. Keyword table for the disruption type (strike, fire, typhoon, ...).
2. Exact facility names from our graph ("Port of Rotterdam").
3. City names, if the headline never uses a full facility name.
4. spaCy, only when the model is installed. It adds extra place/org strings
   for the same matcher. The project still runs if spaCy is absent.

This is deliberately simple. A production system would train the classifier
on labelled logistics news. Here the rules are visible, which is what you
want when a mentor asks "why did this node turn red?".
"""

from __future__ import annotations

import json
import re

import feedparser
from rapidfuzz import fuzz, process

from backend.atmograph.config import NEWS_JSON
from backend.atmograph.constants import EVENT_SEVERITY, MANUFACTURER_HINTS, PORT_HINTS, SUPPLIER_HINTS

_NLP = None
_NLP_TRIED = False


def contains_phrase(text: str, phrase: str) -> bool:
    """True when phrase is in text and not glued to a longer word or number.

    "Supplier 1" must not match inside "Supplier 10".
    """
    haystack = text.lower()
    needle = phrase.lower().strip()
    if not needle:
        return False
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found < 0:
            return False
        end = found + len(needle)
        before_ok = found == 0 or not haystack[found - 1].isalnum()
        after_ok = end == len(haystack) or not haystack[end].isalnum()
        if before_ok and after_ok:
            return True
        start = found + 1


def detect_event(text: str) -> tuple[str, float]:
    lowered = text.lower()
    best_name, best_score = "disruption", 0.45
    for word, score in EVENT_SEVERITY.items():
        if contains_phrase(lowered, word) and score > best_score:
            best_name, best_score = word, score
    return best_name, best_score


def _preferred_types(text: str) -> set[str] | None:
    lowered = text.lower()
    if any(hint in lowered for hint in PORT_HINTS):
        return {"port"}
    if any(hint in lowered for hint in SUPPLIER_HINTS):
        return {"supplier"}
    if any(hint in lowered for hint in MANUFACTURER_HINTS):
        return {"manufacturer"}
    return None


def _spacy_phrases(text: str) -> list[str]:
    global _NLP, _NLP_TRIED
    if not _NLP_TRIED:
        _NLP_TRIED = True
        try:
            import spacy

            _NLP = spacy.load("en_core_web_sm")
        except Exception:
            _NLP = None
    if _NLP is None:
        return []
    doc = _NLP(text)
    return [ent.text for ent in doc.ents if ent.label_ in {"GPE", "ORG", "LOC", "FAC"}]


def load_sample_news() -> list[dict]:
    with NEWS_JSON.open(encoding="utf-8") as handle:
        return json.load(handle)


def sample_by_id(sample_id: str) -> dict | None:
    for item in load_sample_news():
        if item["id"] == sample_id:
            return item
    return None


def fetch_rss(url: str, limit: int = 5) -> list[dict]:
    parsed = feedparser.parse(url)
    if not parsed.entries:
        detail = getattr(parsed, "bozo_exception", None)
        raise RuntimeError(f"No RSS entries from {url}. {detail or ''}".strip())
    articles = []
    for entry in parsed.entries[:limit]:
        title = entry.get("title", "")
        summary = re.sub("<[^>]+>", " ", entry.get("summary", "") or "")
        articles.append(
            {
                "title": title,
                "text": f"{title}. {summary}".strip(),
                "link": entry.get("link", ""),
                "source": url,
            }
        )
    return articles


def match_news(text: str, nodes) -> dict:
    """Return the event and the facilities it should shock.

    `nodes` is a DataFrame or a list of dicts with id, name, city, type.
    """
    records = nodes.to_dict(orient="records") if hasattr(nodes, "to_dict") else list(nodes)
    event_type, severity = detect_event(text)
    phrases = [phrase for phrase in _spacy_phrases(text) if len(phrase) >= 4]
    names = [str(row["name"]) for row in records]
    fuzzy_ids: set[str] = set()
    for phrase in phrases:
        hit = process.extractOne(phrase, names, scorer=fuzz.WRatio, score_cutoff=88)
        if hit:
            fuzzy_ids.add(records[names.index(hit[0])]["id"])

    named = []
    for row in records:
        if contains_phrase(text, str(row["name"])) or row["id"] in fuzzy_ids:
            named.append(row)

    # Drop a short name that only matched because a longer name contains it.
    named.sort(key=lambda row: len(row["name"]), reverse=True)
    kept = []
    for row in named:
        if any(contains_phrase(other["name"], row["name"]) and other["id"] != row["id"] for other in kept):
            continue
        kept.append(row)

    reason = "facility name"
    matches = [
        {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"],
            "city": row["city"],
            "score": 1.0,
            "severity": severity,
        }
        for row in kept[:6]
    ]

    if not matches:
        reason = "city"
        cities = sorted({row["city"] for row in records}, key=len, reverse=True)
        hit_cities = [city for city in cities if contains_phrase(text, city)]
        wanted = _preferred_types(text)
        pool = []
        for row in records:
            if row["city"] not in hit_cities:
                continue
            if wanted and row["type"] not in wanted:
                continue
            pool.append(row)
        pool.sort(key=lambda row: (row["type"] != "port", row["name"]))
        matches = [
            {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"],
                "city": row["city"],
                "score": 0.7,
                "severity": round(severity * 0.85, 3),
            }
            for row in pool[:3]
        ]

    return {
        "event_type": event_type,
        "severity": severity,
        "method": "spacy+rules" if phrases else "rules",
        "match_reason": reason if matches else "none",
        "spacy_entities": phrases,
        "matches": matches,
    }
