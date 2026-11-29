# Taste Radio

A small web app that recommends music and podcasts, each with a short blurb of
what it contains. You rate the picks 👍 / 👎, and later rounds use your ratings.

## How it works

- `app.py` is a Flask server. Each time you press **Recommend**, it sends Claude
  (`claude-opus-5-5`) your taste profile, your likes and dislikes, and your mood.
- Claude uses web search to check that each pick is real and to find a link,
  then returns title, creator, blurb, why-you'd-like-it, tags and link.
- Your profile and ratings are saved in `taste.json`. Items you've rated are
  never recommended again.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...      # from https://console.anthropic.com
.venv/bin/python app.py
```

Then open http://localhost:5000.

## Customize

- Personality and rules: edit `SYSTEM` in `app.py`.
- Cheaper or faster: change `MODEL` to `claude-sonnet-5-5` or `claude-haiku-5-5`,
  or lower `max_uses` on the web search tool.

## New-release alerts on your phone

Every Friday a GitHub Action (`.github/workflows/release-watch.yml`) runs
`release_watch.py`. It asks Claude to search the web for releases from the past week
that match your ratings, and sends each match to your phone with
[ntfy](https://ntfy.sh). Already-sent releases are recorded in `notified.json`, so
you never get the same alert twice.

Setup (once):
1. Install the **ntfy** app on your phone and subscribe to a hard-to-guess topic name,
   e.g. `taste-radio-k39f7q2x`. Anyone who knows the name can read it, so keep it secret.
2. In this repo on GitHub, go to **Settings → Secrets and variables → Actions** and add:
   - `ANTHROPIC_API_KEY`: an API key from the Anthropic Console
   - `NTFY_TOPIC`: your topic name
3. Push your ratings so the Action can read them (repeat whenever you've rated more):
   `git add taste.json && git commit -m "Update ratings" && git push`
4. Test it: **Actions → Weekly new-release alerts → Run workflow**.
