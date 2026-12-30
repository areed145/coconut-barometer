"""Builds the docs pages from README.md, so the README stays the one place to edit.

Each page is one or more of the README's `## ` sections, promoted one heading level.
Links to docs/*.md become links to those pages; other relative links go to the file on GitHub.
"""
import re
from pathlib import Path

from mkdocs.structure.files import File

REPO = "https://github.com/areed145/coconut-barometer/blob/main/"

# page -> (title, README sections in order); None means the text before the first section
PAGES = {
    "index.md": ("Coconut Barometer", [None]),
    "setup.md": ("Setup", ["Setup"]),
    "web-app.md": ("Web app", ["Web app"]),
    "review.md": ("Reviewing photos", ["Workflow: review photo by photo"]),
    "commands.md": ("Commands", ["Useful commands", "Preview without queueing", "What's remembered", "Tests"]),
    "tuning.md": ("Tuning", ["Tuning", "Costs and limits", "Adding a vision provider"]),
}


def _sections(text):
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    out = {None: parts[0]}
    for title, body in zip(parts[1::2], parts[2::2]):
        out[title.strip()] = body
    return out


def _fix_links(md):
    def repl(m):
        target = m.group(1)
        if re.match(r"[a-z]+:|#|/", target):
            return m.group(0)
        if target.startswith("docs/"):
            return f"]({target[len('docs/'):]})"
        return f"]({REPO}{target})"
    return re.sub(r"\]\(([^)\s]+)\)", repl, md)


def _promote(md):
    # ### -> ##, #### -> ###, outside code fences
    out, fence = [], False
    for line in md.splitlines():
        if line.startswith("```"):
            fence = not fence
        if not fence and re.match(r"^#{3,6} ", line):
            line = line[1:]
        out.append(line)
    return "\n".join(out)


LABELS = {"[docs/DEPLOY.md]": "[Deploying]", "[docs/APPLE_MUSIC.md]": "[Apple Music]", "[docs/kitchen.md]": "[Kitchen]"}

NEXT = """
## Where to next

- [Setup](setup.md): install with uv and load the example settings
- [How it works](concepts.md): proposals, review and apply; settings; local and server mode
- [Web app](web-app.md): every page, sign-in and the API
- [Reviewing photos](review.md): process, review, apply or undo
- [Deploying](DEPLOY.md): one Docker image behind a Cloudflare Tunnel
- [All of Adam's projects](https://areed145.github.io/)
"""


def on_files(files, config):
    readme = (Path(config["config_file_path"]).parent / "README.md").read_text(encoding="utf-8")
    # lines marked for GitHub only (such as the link to this site) stay out of the pages
    readme = "\n".join(l for l in readme.splitlines() if "<!-- github-only -->" not in l) + "\n"
    for old, new in LABELS.items():
        readme = readme.replace(old, new)
    sections = _sections(readme)
    for name, (title, wanted) in PAGES.items():
        missing = [s for s in wanted if s not in sections]
        if missing:
            raise ValueError(f"README.md has no section {missing} for {name}; update PAGES in hooks/readme_pages.py")
        if wanted == [None]:
            body = re.sub(r"^# .+\n", "", sections[None], count=1).strip()
            md = f"# {title}\n\n{body}\n{NEXT}"
        elif len(wanted) == 1:
            md = f"# {title}\n\n{_promote(sections[wanted[0]]).strip()}\n"
        else:
            md = f"# {title}\n\n" + "\n\n".join(f"## {s}\n\n{_promote(sections[s]).strip()}" for s in wanted) + "\n"
        files.append(File.generated(config, name, content=_fix_links(md)))
    return files
