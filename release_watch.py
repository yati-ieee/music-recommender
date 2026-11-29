"""Weekly new-release watcher: finds new music matching your ratings and pushes it to your phone.

Runs from GitHub Actions (.github/workflows/release-watch.yml), or by hand:
    ANTHROPIC_API_KEY=... NTFY_TOPIC=your-secret-topic python release_watch.py

Reads your taste from taste.json, remembers what it already sent in notified.json.
Set DRY_RUN=1 to print matches instead of sending them.
"""

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

import anthropic

from app import DATA_FILE, MODEL, client, extract_json_array, load_state

NOTIFIED_FILE = Path(__file__).with_name("notified.json")
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", 8))   # a week plus a day of overlap
MAX_ALERTS = int(os.environ.get("MAX_ALERTS", 5))
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")

SYSTEM = """You track new music releases for one listener. Using web search, find songs, EPs
and albums that were actually released in the given date window and that this listener is
likely to love, based on their profile and ratings. New releases by artists they liked are
the best matches; artists with a closely similar sound come next. Skip anything they disliked
or that resembles their dislikes. Only include releases you confirmed with a source dated in
the window; it is fine to return an empty list. Your final message must be ONLY a JSON array,
no prose and no code fences."""


def key(item: dict) -> str:
    return f"{item.get('artist', '').strip().lower()}|{item.get('title', '').strip().lower()}"


def load_notified() -> list:
    return json.loads(NOTIFIED_FILE.read_text()) if NOTIFIED_FILE.exists() else []


def find_releases(state: dict, already: list, today: dt.date) -> list:
    since = today - dt.timedelta(days=LOOKBACK_DAYS)
    likes = [r for r in state["ratings"] if r["rating"] == "like"]
    dislikes = [r for r in state["ratings"] if r["rating"] == "dislike"]
    fmt = lambda rs: "\n".join(f"- {r['title']} — {r['creator']} ({r['kind']})" for r in rs) or "- (none)"
    recent = "\n".join(f"- {n['title']} — {n['artist']}" for n in already[-50:]) or "- (none)"
    prompt = f"""Today is {today.isoformat()}. Window: releases from {since.isoformat()} to {today.isoformat()}.

Listener profile:
{state.get('profile', '').strip() or '(not written)'}

Liked:
{fmt(likes)}

Disliked:
{fmt(dislikes)}

Already sent to them (do not repeat):
{recent}

Return up to {MAX_ALERTS} matches, best first. Each element:
{{"title": str, "artist": str, "kind": "single" | "EP" | "album",
  "release_date": "YYYY-MM-DD", "blurb": str (1-2 sentences on what it sounds like),
  "why": str (short, ties it to their likes), "link": str (Spotify/Apple Music/Bandcamp/YouTube URL or "")}}"""

    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 12}]
    for _ in range(4):
        response = client.beta.messages.create(
            model=MODEL, max_tokens=16000, system=SYSTEM, tools=tools, messages=messages,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if response.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": response.content}]
    if response.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"Claude stopped early: {response.stop_reason}")

    texts = [b.text for b in response.content if b.type == "text" and b.text.strip()]
    for text in reversed(texts):
        try:
            items = extract_json_array(text)
            break
        except (ValueError, json.JSONDecodeError):
            continue
    else:
        items = extract_json_array("".join(texts))

    sent = {key(n) for n in already}
    out = []
    for it in items:
        if not isinstance(it, dict) or not it.get("title") or not it.get("artist"):
            continue
        try:
            released = dt.date.fromisoformat(str(it.get("release_date", ""))[:10])
        except ValueError:
            continue
        if not (since <= released <= today) or key(it) in sent:
            continue  # outside the window or already sent
        sent.add(key(it))
        out.append(it)
    return out[:MAX_ALERTS]


def push(topic: str, item: dict) -> None:
    link = item.get("link", "")
    payload = {
        "topic": topic,
        "title": f"New {item.get('kind', 'release')}: {item['title']} — {item['artist']}",
        "message": f"{item.get('blurb', '')}\n\nWhy: {item.get('why', '')}".strip(),
        "tags": ["notes"],
    }
    if str(link).startswith("http"):
        payload["click"] = link
        payload["actions"] = [{"action": "view", "label": "Listen", "url": link}]
    req = urllib.request.Request(
        NTFY_SERVER, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()


def main() -> int:
    dry = os.environ.get("DRY_RUN") == "1"
    topic = os.environ.get("NTFY_TOPIC", "")
    if not topic and not dry:
        print("NTFY_TOPIC is not set.", file=sys.stderr)
        return 1
    state = load_state()
    if not state["ratings"] and not state.get("profile"):
        print(f"No taste data in {DATA_FILE.name}; rate some picks in the app and push taste.json first.")
        return 0

    today = dt.date.today()
    notified = load_notified()
    try:
        matches = find_releases(state, notified, today)
    except anthropic.APIError as e:
        print(f"Anthropic API error: {e}", file=sys.stderr)
        return 1

    print(f"{len(matches)} new match(es).")
    for it in matches:
        print(f"- {it['title']} — {it['artist']} ({it.get('release_date')})")
        if not dry:
            push(topic, it)
            notified.append({"title": it["title"], "artist": it["artist"],
                             "release_date": it.get("release_date"), "sent": today.isoformat()})
    if not dry:
        NOTIFIED_FILE.write_text(json.dumps(notified[-500:], indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
