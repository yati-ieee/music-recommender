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
