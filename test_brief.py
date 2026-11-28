"""Quick self-check, no API key or network needed. Run: python test_brief.py"""
import json
import re
from datetime import datetime
from pathlib import Path

from brief import LONDON, ROOT, cite, clean, due

# --- schedule gate: both cron times, summer (BST) and winter (GMT) ---
bst_0600utc = datetime(2026, 7, 1, 7, 0, tzinfo=LONDON)  # 06:00 UTC in summer
gmt_0600utc = datetime(2026, 12, 1, 6, 0, tzinfo=LONDON)  # 06:00 UTC in winter
gmt_0700utc = datetime(2026, 12, 1, 7, 0, tzinfo=LONDON)
assert due(bst_0600utc, False) and not due(bst_0600utc, True)
assert not due(gmt_0600utc, False)  # too early in winter, the 07:00 UTC run does it
assert due(gmt_0700utc, False)

# --- conflict regexes: Sudan must not swallow South Sudan, etc. ---
cfg = {c["id"]: re.compile(c["regex"], re.I) for c in json.loads((ROOT / "conflicts.json").read_text())["conflicts"]}
assert cfg["sudan"].search("RSF drone strike hits El Fasher") and cfg["sudan"].search("Fighting in Darfur")
assert not cfg["sudan"].search("Kiir sacks ministers in South Sudan")
assert cfg["south-sudan"].search("Kiir sacks ministers in South Sudan")
assert cfg["sahel"].search("Niger junta expels envoy") and not cfg["sahel"].search("Nigeria raises fuel price")
assert cfg["lake-chad"].search("Boko Haram attack in Borno") and not cfg["lake-chad"].search("Czech Chadwick")
assert all((ROOT / "notes" / f"{i}.md").exists() for i in cfg), "every conflict needs a notes/<id>.md"

# --- citations: invented item numbers are dropped, duplicates collapsed ---
assert cite([2, 2, 9, 0, 1], ["a", "b"]) == ["b", "a"]
assert clean("<p>Hi &amp; bye</p>") == "Hi & bye"
print("All checks passed.")
