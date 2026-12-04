"""Daily conflict brief: RSS feeds -> Claude -> static HTML in docs/.

Run: python brief.py          (only does anything at/after 7am London, once a day)
     python brief.py --force  (run now, overwrite today's brief)
"""
import html
import json
import re
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic
import feedparser

ROOT = Path(__file__).parent
DOCS, NOTES = ROOT / "docs", ROOT / "notes"
MODEL = "claude-haiku-5-5"
# ponytail: prices hardcoded for the cost line only ($/MTok, Haiku 5.5, prompts <=100K); update if you change MODEL
PRICE_IN, PRICE_OUT = 0.10, 0.50
KEEP_DAYS = 30
MAX_ITEMS = 25  # per conflict, newest first
LONDON = ZoneInfo("Europe/London")
esc = html.escape

SYSTEM = """You write one section of a daily brief on an armed conflict for an international relations student.
Use ONLY the numbered news items and the background note you are given. Never add facts from memory.
- summary: what happened in the last 24 hours, 2-4 plain sentences.
- context: how today's events fit the bigger picture of the conflict, 1-3 sentences, drawing on the background note.
- key_points: 2-6 points. Each cites the item numbers that directly support it. Say so when only one outlet reports something or outlets disagree.
- quiet: true if the items contain no real development (then summary and context are empty strings and key_points is empty).
- updated_note: empty string unless something SIGNIFICANT has happened (territory changed hands, ceasefire or peace deal, leadership change, new major actor, major escalation) that makes the background note wrong or out of date. Then write the FULL revised note in the same format, under 250 words, using only facts from the items or the existing note. Do not rewrite it for routine news."""

SCHEMA = {
    "type": "object",
    "properties": {
        "quiet": {"type": "boolean"},
        "summary": {"type": "string"},
        "context": {"type": "string"},
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "integer"}}},
                "required": ["text", "sources"],
                "additionalProperties": False,
            },
        },
        "updated_note": {"type": "string"},
    },
    "required": ["quiet", "summary", "context", "key_points", "updated_note"],
    "additionalProperties": False,
}


def due(now_london, page_exists):
    """Cron fires at 06:00 and 07:00 UTC so one of them is 7am London in both GMT and BST."""
    return now_london.hour >= 7 and not page_exists


def clean(text, n=300):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()[:n]


def fetch(feed, since):
    try:
        d = feedparser.parse(feed["url"], agent="Mozilla/5.0 (personal conflict brief)")
    except Exception as e:  # a slow or dead feed must not stop the whole brief
        print(f"  warning: {feed['name']} failed ({type(e).__name__}) {feed['url'][:70]}")
        return []
    if not d.entries:
        print(f"  warning: no items from {feed['name']} ({feed['url'][:70]}) status={getattr(d, 'status', '?')}")
    items = []
    for e in d.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        if not t or not e.get("link"):
            continue
        when = datetime(*t[:6], tzinfo=timezone.utc)
        if when < since:
            continue
        outlet = e.get("source", {}).get("title") or feed["name"]
        title = clean(e.get("title"), 200)
        if title.endswith(" - " + outlet):  # Google News appends the outlet to titles
            title = title[: -len(outlet) - 3]
        items.append({"title": title, "snippet": clean(e.get("summary")), "link": e.link, "outlet": outlet, "when": when})
    return items


def gather(conf, broad, since):
    rx = re.compile(conf["regex"], re.I)
    items = [i for i in broad if rx.search(i["title"] + " " + i["snippet"])]
    for f in conf.get("feeds", []):
        items += fetch(f, since)
    seen, out = set(), []
    for i in sorted(items, key=lambda i: i["when"], reverse=True):
        key = re.sub(r"\W+", "", i["title"].lower())
        if key in seen or i["link"] in seen:
            continue
        seen.update((key, i["link"]))
        out.append(i)
    return out[:MAX_ITEMS]


def cite(n_list, items):
    """Map item numbers from the model to real items; drops numbers it made up."""
    return [items[n - 1] for n in dict.fromkeys(n_list) if 1 <= n <= len(items)]


def summarise(client, conf, note, items):
    lines = [f"[{n}] {i['outlet']} | {i['when']:%Y-%m-%d %H:%M} UTC | {i['title']} — {i['snippet']}" for n, i in enumerate(items, 1)]
    prompt = f"Conflict: {conf['name']}\n\nBackground note:\n{note}\n\nNews items from the last 24 hours:\n" + "\n".join(lines)
    r = client.messages.create(
        model=MODEL,
        max_tokens=8000,
        system=SYSTEM,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": prompt}],
    )
    if r.stop_reason != "end_turn":
        raise RuntimeError(f"model stopped early: {r.stop_reason}")
    data = json.loads(next(b.text for b in r.content if b.type == "text"))
    data["key_points"] = [dict(p, items=cite(p["sources"], items)) for p in data["key_points"]]
    data["key_points"] = [p for p in data["key_points"] if p["items"]]  # every point must link to a source
    return data, r.usage


def render_body(day, sections, cost_line):
    out = [f"<h1>Conflict brief, {esc(day)}</h1>",
           "<p><em>Written by AI (Claude Haiku) from RSS headlines and snippets only. Check the linked articles and cite those, not this page.</em></p>"]
    for s in sections:
        out.append(f"<h2>{esc(s['conf']['name'])}</h2>")
        res = s["result"]
        if s["error"]:
            out.append(f"<p><strong>Summary failed today:</strong> {esc(s['error'])}</p>")
        elif not res or res["quiet"]:
            out.append("<p>No significant reporting in the last 24 hours.</p>")
        else:
            out.append(f"<h3>Last 24 hours</h3><p>{esc(res['summary'])}</p><h3>Bigger picture</h3><p>{esc(res['context'])}</p><h3>Key points</h3><ul>")
            for p in res["key_points"]:
                links = "; ".join(f'<a href="{esc(i["link"])}">{esc(i["outlet"])}, {i["when"].day} {i["when"]:%b %Y}</a>' for i in p["items"])
                out.append(f"<li>{esc(p['text'])} <small>({links})</small></li>")
            out.append("</ul>")
            if s["note_updated"]:
                out.append("<p><small>Background note was updated today.</small></p>")
        out.append(f"<details><summary>Background note</summary><pre>{esc(s['note'])}</pre></details>")
        if s["items"]:
            lis = "".join(f'<li><a href="{esc(i["link"])}">{esc(i["title"])}</a> <small>({esc(i["outlet"])}, {i["when"]:%d %b %H:%M} UTC)</small></li>' for i in s["items"])
            out.append(f"<details><summary>All {len(s['items'])} articles considered</summary><ul>{lis}</ul></details>")
    out.append(f"<hr><p><small>{esc(cost_line)}</small></p>")
    return "\n".join(out)


def wrap(title, inner):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{esc(title)}</title><style>body{{max-width:46rem;margin:2rem auto;padding:0 1rem;font:16px/1.5 system-ui,sans-serif}}"
            f"pre{{white-space:pre-wrap}}small{{color:#555}}</style></head><body>{inner}</body></html>")


def main():
    force = "--force" in sys.argv
    now = datetime.now(LONDON)
    day = now.date().isoformat()
    page = DOCS / f"{day}.html"
    if not force and not due(now, page.exists()):
        print(f"Not due: London time {now:%Y-%m-%d %H:%M}, page exists: {page.exists()}.")
        return

    socket.setdefaulttimeout(20)  # feedparser has no timeout of its own
    cfg = json.loads((ROOT / "conflicts.json").read_text())
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    print("Fetching feeds...")
    broad = [i for f in cfg["broad_feeds"] for i in fetch(f, since)]
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment

    sections, tin, tout, tried, failed = [], 0, 0, 0, 0
    for conf in cfg["conflicts"]:
        note_path = NOTES / f"{conf['id']}.md"
        note = note_path.read_text() if note_path.exists() else "(no background note yet)"
        items = gather(conf, broad, since)
        s = {"conf": conf, "note": note, "items": items, "result": None, "error": None, "note_updated": False}
        print(f"{conf['name']}: {len(items)} items")
        if items:
            tried += 1
            try:
                s["result"], usage = summarise(client, conf, note, items)
                tin, tout = tin + usage.input_tokens, tout + usage.output_tokens
                new = s["result"]["updated_note"].strip()
                if new and new != note.strip() and len(new) < 4000:  # ponytail: no check that the new note is accurate; git history lets you undo it
                    note_path.write_text(new + "\n")
                    s.update(note=new, note_updated=True)
            except Exception as e:  # one failing conflict must not lose the other seven
                failed += 1
                s["error"] = f"{type(e).__name__}: {e}"
                print(f"  FAILED: {s['error']}")
        sections.append(s)

    if tried and failed == tried:
        sys.exit("Every summary failed; nothing published.")

    cost = tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT
    cost_line = f"Generated with {MODEL}: {tin:,} tokens in, {tout:,} out, about ${cost:.3f}."
    print(cost_line)

    DOCS.mkdir(exist_ok=True)
    body = render_body(day, sections, cost_line)
    page.write_text(wrap(f"Conflict brief {day}", '<p><a href="index.html">All briefs</a></p>' + body))
    cutoff = (now.date() - timedelta(days=KEEP_DAYS - 1)).isoformat()
    for p in DOCS.glob("20??-??-??.html"):
        if p.stem < cutoff:
            p.unlink()
    dates = sorted((p.stem for p in DOCS.glob("20??-??-??.html")), reverse=True)
    nav = "<p><strong>Browse by date:</strong> " + " · ".join(f'<a href="{d}.html">{d}</a>' for d in dates) + "</p>"
    (DOCS / "index.html").write_text(wrap("Conflict briefs", nav + body))
    print(f"Wrote {page}")


if __name__ == "__main__":
    main()
