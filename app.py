"""Music & podcast recommender: a small web app backed by Claude.

Run:  ANTHROPIC_API_KEY=... python app.py   then open http://localhost:5000
"""

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import anthropic
from flask import Flask, jsonify, request, send_from_directory

MODEL = "claude-opus-5-5"
DATA_FILE = Path(os.environ.get("RECS_DATA_FILE", Path(__file__).with_name("taste.json")))

app = Flask(__name__, static_folder="static")
client = anthropic.Anthropic()
_lock = threading.Lock()


# ---------------------------------------------------------------- storage

def load_state() -> dict:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text())
    return {"profile": "", "ratings": []}


def save_state(state: dict) -> None:
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(DATA_FILE)


# ---------------------------------------------------------------- Claude

SYSTEM = """You are a music and podcast recommender with excellent, eclectic taste.
You learn a listener's taste from their written profile and their like/dislike ratings,
and you recommend things they have not rated yet.

Rules:
- Treat likes as strong positive signal and dislikes as things to steer away from;
  look for the patterns behind them (genre, mood, era, production, hosts, format, length).
- Mix safe bets with one or two adventurous picks.
- Use web search to confirm each item really exists and to get accurate details and a link
  (official site, Spotify, Apple Music/Podcasts, Bandcamp or YouTube). Prefer recent info.
- The blurb says what the item actually contains: for music, the sound, standout tracks,
  themes; for podcasts, the format, hosts, typical topics, episode length.
- Your final message must be ONLY a JSON array, no prose and no code fences."""

ITEM_SHAPE = """Each array element:
{"title": str, "creator": str (artist or host/network),
 "kind": "album" | "track" | "artist" | "podcast" | "episode",
 "blurb": str (2-3 sentences on what it contains),
 "why": str (1 sentence tying it to the listener's ratings or profile),
 "tags": [str, ...] (2-4 short tags), "link": str (URL, or "" if none found)}"""


def build_prompt(state: dict, kind: str, mood: str, count: int) -> str:
    likes = [r for r in state["ratings"] if r["rating"] == "like"]
    dislikes = [r for r in state["ratings"] if r["rating"] == "dislike"]
    fmt = lambda rs: "\n".join(f"- {r['title']} — {r['creator']} ({r['kind']})" for r in rs) or "- (none yet)"
    want = {"music": "music only", "podcasts": "podcasts only"}.get(kind, "a mix of music and podcasts")
    return f"""Listener profile (their own words):
{state['profile'].strip() or '(not written yet)'}

Liked:
{fmt(likes)}

Disliked:
{fmt(dislikes)}

{f'Right now they are in the mood for: {mood}' if mood else ''}

Recommend {count} items, {want}. Do not repeat anything listed above.
{ITEM_SHAPE}"""


def extract_json_array(text: str) -> list:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("Claude did not return a JSON list")
    return json.loads(text[start : end + 1])


def recommend(state: dict, kind: str, mood: str, count: int) -> list:
    messages = [{"role": "user", "content": build_prompt(state, kind, mood, count)}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 8}]

    for _ in range(4):  # resume if the server-side search loop pauses
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            tools=tools,
            messages=messages,
            output_config={"effort": "medium"},
            # If the model declines, retry on a fallback model automatically.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": response.content}]

    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("The response was cut off; try asking for fewer items.")

    # Final answer is the text after the last search; take the last text block that parses.
    texts = [b.text for b in response.content if b.type == "text" and b.text.strip()]
    for text in reversed(texts):
        try:
            items = extract_json_array(text)
            break
        except (ValueError, json.JSONDecodeError):
            continue
    else:
        items = extract_json_array("".join(texts))

    clean = []
    for it in items:
        if not isinstance(it, dict) or not it.get("title"):
            continue
        clean.append({
            "id": uuid.uuid4().hex[:12],
            "title": str(it.get("title", "")),
            "creator": str(it.get("creator", "")),
            "kind": str(it.get("kind", "")),
            "blurb": str(it.get("blurb", "")),
            "why": str(it.get("why", "")),
            "tags": [str(t) for t in it.get("tags", [])][:4],
            "link": it.get("link") if str(it.get("link", "")).startswith("http") else "",
        })
    return clean


# ---------------------------------------------------------------- routes

@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/state")
def get_state():
    return jsonify(load_state())


@app.post("/api/profile")
def set_profile():
    with _lock:
        state = load_state()
        state["profile"] = str(request.json.get("profile", ""))[:4000]
        save_state(state)
    return jsonify(ok=True)


@app.post("/api/recommend")
def post_recommend():
    body = request.json or {}
    kind = body.get("kind", "both")
    mood = str(body.get("mood", ""))[:300]
    count = max(1, min(int(body.get("count", 5)), 10))
    try:
        items = recommend(load_state(), kind, mood, count)
    except anthropic.AuthenticationError:
        return jsonify(error="No valid Anthropic API key. Set ANTHROPIC_API_KEY and restart."), 401
    except anthropic.RateLimitError:
        return jsonify(error="Rate limited by the API; wait a moment and try again."), 429
    except anthropic.APIStatusError as e:
        return jsonify(error=f"API error {e.status_code}: {e.message}"), 502
    except anthropic.APIConnectionError:
        return jsonify(error="Could not reach the Anthropic API."), 502
    except (RuntimeError, ValueError, json.JSONDecodeError) as e:
        return jsonify(error=str(e)), 502
    return jsonify(items=items)


@app.post("/api/rate")
def rate():
    it = request.json or {}
    if it.get("rating") not in ("like", "dislike") or not it.get("title"):
        return jsonify(error="need title and rating"), 400
    entry = {k: it.get(k, "") for k in ("id", "title", "creator", "kind", "rating")}
    entry["ts"] = int(time.time())
    with _lock:
        state = load_state()
        state["ratings"] = [r for r in state["ratings"] if r["id"] != entry["id"]] + [entry]
        save_state(state)
    return jsonify(ok=True)


@app.delete("/api/rate/<item_id>")
def unrate(item_id):
    with _lock:
        state = load_state()
        state["ratings"] = [r for r in state["ratings"] if r["id"] != item_id]
        save_state(state)
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
