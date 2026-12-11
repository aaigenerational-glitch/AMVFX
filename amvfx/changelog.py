"""Parse CHANGELOG.md for the Latest Update + Archive tabs."""
import os
import re

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_changelog(text):
    entries = []
    current = None
    # A UTF-8 BOM (Windows Notepad's default save) glued to the
    # first heading made the newest release vanish from
    # Latest/Archive while older entries still parsed.
    prev_item = False
    for line in str(text).lstrip("\ufeff").splitlines():
        # Accept -, en dash or em dash (and a missing date): a heading
        # typed with a plain hyphen must not vanish from Latest/Archive.
        # The date is the rest of the line, not one token: a heading
        # dated "Dec 11, 2026" (spaces in the date) used to fail the
        # whole match, so that release and its items vanished from
        # Latest/Archive entirely.
        # "##v0.106.0" (no space after the hashes) and
        # "## 0.106.0" (no v) are both common hand-typed
        # headings; either used to fail the match so that
        # release and its items vanished from Latest/Archive.
        # The version is normalised to carry its v.
        # A heading left as "## v0.107.0 —" (dash typed, date
        # never filled in) failed the match too, so that
        # release and its items vanished; a trailing dash with
        # no date now parses with an empty date.
        # A parenthesised date ("## v0.108.0 (2026-12-11)" or
        # "## v0.108.0 — (2026-12-11)") is just as common and
        # failed the match the same way; the parentheses are
        # stripped and the date inside is kept.
        # A spelled-out prefix ("## Version 0.110.0 — 2026-12-11"
        # or "## Release v0.110.0 — 2026-12-11") failed the
        # match too, so that release and its items vanished;
        # the prefix word is now skipped before the version.
        # Keep-a-Changelog style brackets the version itself
        # ("## [v0.109.0] - 2026-12-11", often a link reference);
        # that failed the match too, so the release and its
        # items vanished. The brackets are stripped, and a
        # bracketed date ("[2026-12-11]") is unwrapped likewise.
        # A colon/comma/pipe separator ("## v0.111.0: 2026-12-11",
        # "## v0.111.0, 2026-12-11", "## v0.111.0 | 2026-12-11")
        # failed the match or polluted the date with the pipe;
        # those separators are now accepted like a dash.
        # Semicolon, middle-dot, bullet, slash and tilde
        # separators ("## v0.112.0; 2026-12-11",
        # "## v0.112.0 · 2026-12-11", "## v0.112.0 • 2026-12-11",
        # "## v0.112.0 / 2026-12-11", "## v0.112.0 ~ 2026-12-11")
        # polluted the date the same way ("; 2026-12-11" shown
        # in Updates); they are accepted like a dash too.
        # A prerelease suffix ("## v0.113.0-beta — 2026-12-11",
        # "## v0.113.0-rc.1 — 2026-12-11") was read as the
        # date separator, so Updates showed "beta — 2026-12-11"
        # as the date and dropped the suffix from the version;
        # the suffix now stays on the version.
        # Build metadata ("## v0.114.0+build5 — 2026-12-11",
        # "## v0.114.0-rc.1+exp.2 — 2026-12-11") polluted the
        # date the same way ("+build5 — 2026-12-11" shown in
        # Updates); it now stays on the version too.
        match = re.match(
            r"^##\s*(?:(?i:version|release)\s+)?"
            r"\[?(v?\d+(?:\.\d+)*"
            r"(?:-(?:alpha|beta|rc|preview|dev)"
            r"(?:\.\d+)?)?"
            r"(?:\+[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?)\]?"
            r"(?:\s*[-–—:|,;·•/~]\s*|\s+)?"
            r"(?:[\(\[]?(.+?)[\)\]]?)?\s*$", line)
        if match:
            version = match.group(1)
            current = {"version": version if version[:1] == "v"
                       else "v" + version,
                       "date": match.group(2) or "", "items": []}
            entries.append(current)
            prev_item = False
        elif current is not None and re.match(
                r"^[ \t]*[-*+][ \t]+(.*)$", line):
            # Editors autoformat bullets to "-\titem", "* item",
            # "+ item" or an indented "  - item"; requiring a
            # flush-left "- " silently dropped those items (or
            # glued an indented bullet onto the previous item as
            # a wrapped line) in Latest/Archive.
            current["items"].append(
                re.match(r"^[ \t]*[-*+][ \t]+(.*)$",
                         line).group(1).strip())
            prev_item = True
        elif (current is not None and current["items"]
              and line.strip()
              and (line[:1] in (" ", "\t") or prev_item)):
            # Wrapped item: indented, or flush-left when an editor
            # hard-wraps at a column with no indent. A blank line
            # breaks the wrap (prev_item resets), so a following
            # paragraph is never glued onto the last item.
            current["items"][-1] += " " + line.strip()
            prev_item = True
        else:
            prev_item = False
    return entries


def load_changelog(app_dir=None):
    path = os.path.join(app_dir or APP_DIR, "CHANGELOG.md")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            entries = parse_changelog(f.read())
    except Exception:
        entries = []
    return {"latest": entries[0] if entries else None,
            "archive": entries}
