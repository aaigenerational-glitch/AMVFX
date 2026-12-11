"""Parse CHANGELOG.md for the Latest Update + Archive tabs."""
import os
import re

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_changelog(text):
    entries = []
    current = None
    for line in str(text).splitlines():
        match = re.match(r"^##\s+(v[\d.]+)\s+—\s+(\S+)", line)
        if match:
            current = {"version": match.group(1),
                       "date": match.group(2), "items": []}
            entries.append(current)
        elif current is not None and line.startswith("- "):
            current["items"].append(line[2:].strip())
    return entries


def load_changelog(app_dir=None):
    path = os.path.join(app_dir or APP_DIR, "CHANGELOG.md")
    try:
        with open(path) as f:
            entries = parse_changelog(f.read())
    except Exception:
        entries = []
    return {"latest": entries[0] if entries else None,
            "archive": entries}
