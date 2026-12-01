# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
history_log — writes docs/HISTORY.md: one entry per build (tag) with its date, size of the change and the ten
code files changed most. Entries already in the file are kept, so builds trimmed from git stay on record.

    python tools/history_log.py
"""
import os
import re
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "docs", "HISTORY.md")
HEAD = ("<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->\n"
        "<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->\n\n"
        "# Build history\n\nOne entry per build, newest first, written by `tools/history_log.py`. Older builds stay "
        "here after they are trimmed from the git history; the full story of each is in the CHANGELOG.\n")


def git(*a):
    return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout


def main():
    old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
    entries = dict(re.findall(r"(?ms)^## (v\S+)\n(.*?)(?=^## v|\Z)", old))
    tags = [t for t in git("tag", "--sort=-creatordate").split() if t.startswith("v")]
    for i, tag in enumerate(tags):
        prev = tags[i + 1] if i + 1 < len(tags) else None
        rng = "%s..%s" % (prev, tag) if prev else tag
        date = git("log", "-1", "--format=%ad", "--date=format:%Y-%m-%d %H:%M", tag).strip()
        stat = git("diff", "--shortstat", *( [prev, tag] if prev else ["4b825dc642cb6eb9a060e54bf8d69288fbee4904", tag])).strip()
        nums = git("diff", "--numstat", *([prev, tag] if prev else ["4b825dc642cb6eb9a060e54bf8d69288fbee4904", tag]))
        rows = []
        for line in nums.splitlines():
            a, d, f = line.split("\t")
            if f.endswith((".py", ".js", ".html", ".toml", ".sh", ".bat", ".command")) and a != "-":
                rows.append((int(a) + int(d), int(a), int(d), f))
        rows.sort(reverse=True)
        body = "%s · %s\n\n" % (date, stat or "no changes") + "".join(
            "- `%s` +%d / -%d\n" % (f, a, d) for _n, a, d, f in rows[:10]) + "\n"
        entries[tag] = body
        del rng
    order = sorted(entries, key=lambda t: [int(x) if x.isdigit() else x for x in re.split(r"[.\-]", t[1:])], reverse=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(HEAD + "\n" + "".join("## %s\n%s" % (t, entries[t]) for t in order))
    print(OUT)


if __name__ == "__main__":
    main()
