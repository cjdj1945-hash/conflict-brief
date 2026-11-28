# Conflict brief

A daily brief on ongoing conflicts. Every morning (7am UK) GitHub runs `brief.py`, which reads RSS feeds, asks Claude Haiku to summarise each conflict, and writes plain HTML pages into `docs/`. GitHub Pages publishes `docs/`. The last 30 days are kept.

## Edit the conflict list

Open `conflicts.json`. Each conflict looks like this:

```json
{
  "id": "somalia",
  "name": "Somalia",
  "regex": "somalia|mogadishu|shabaab",
  "feeds": []
}
```

- `id`: short lowercase name; must match a file `notes/<id>.md`.
- `name`: what the page shows.
- `regex`: words that pick this conflict's stories out of the shared `broad_feeds`. Separate words with `|`. Not case-sensitive. Use `\\b` around short words so they match whole words only (`\\bm23\\b`).
- `feeds`: optional extra feeds just for this conflict (every item is used, no keyword filter).

**Add a conflict:** copy one block, change the four fields, and create `notes/<id>.md` (copy another note as a template).
**Remove a conflict:** delete its block. (Old briefs keep it until they age out.)
**Add a feed for everyone:** add `{"name": "...", "url": "..."}` to `broad_feeds`.

## Edit a background note

Open `notes/<id>.md` and edit it like any text file. The AI reads it every day, and rewrites it only when something significant changes (territory, ceasefire, leadership, major escalation). Every change is saved in Git history, so you can see and undo what it did. The "Recent trends" line is yours to keep current.

## Run it yourself

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
set -a && . ./.env && set +a      # loads ANTHROPIC_API_KEY from .env
.venv/bin/python brief.py --force # runs now, overwrites today's brief
.venv/bin/python test_brief.py    # self-checks, no key needed
```

On GitHub, use Actions → Daily brief → Run workflow for the same thing.

## Notes

- Summaries use RSS headlines and snippets only, never full articles. They are AI-written: cite the linked article, not the brief.
- Reuters and ISW come through Google News search feeds because they have no usable public RSS; their links pass through a Google redirect page.
- The API key lives in `.env` locally (ignored by Git) and in the GitHub secret `ANTHROPIC_API_KEY`. Never put it in the code.
