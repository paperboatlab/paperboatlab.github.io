"""Sphinx extension: the checks of docs written to the design (docs-design §4 and §5).

Docs on the design are those that mark their sections with help ids (pbref: `.. help-id::` and export/help-ids.json,
or export/<name>/help-ids.json); docs from before it build as they did. On the design, the build fails when:

- the notation is off: a key written with a plus (Ctrl+K: keys are `:kbd:` with spaces, Ctrl Shift F), or a menu
  path with ▸ (menu paths use ›: **View › Focus mode**);
- a screenshot is missing: an image that isn't there (Sphinx says so), a light one without its dark one or the
  other way round (`<app>-<page>-<what>-light.webp` and `-dark.webp`), or a picture in _static/shots/ that no page
  shows.
"""

import re
from pathlib import Path

from sphinx.util import logging

from pbref import help_id_files

logger = logging.getLogger(__name__)

SHOTS = "_static/shots"
PLUS_KEY = re.compile(r"\b(?:Ctrl|Control|Shift|Alt|Cmd|Command|Option|Opt|Meta|Super|Win|⌘|⌥|⇧)\s*\+\s*\S")
TRIANGLE = re.compile(r"▸")
SHOT_NAME = re.compile(r"^[a-z0-9]+-[a-z0-9-]+-(light|dark)\.(webp|png)$")


def on_design(env) -> bool:
    return bool(getattr(env, "pb_help_ids", None)) and bool(help_id_files(Path(env.srcdir)))


def notation(text: str) -> list[tuple[int, str]]:
    """(line, problem) for each notation slip in a page's source."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if PLUS_KEY.search(line):
            out.append((n, f"a key written with +: {PLUS_KEY.search(line).group(0)!r}; write keys as :kbd: with spaces (Ctrl Shift F)"))
        if TRIANGLE.search(line):
            out.append((n, "a menu path with ▸; menu paths use › (**View › Focus mode**)"))
    return out


def shots(srcdir: Path, images: set[str]) -> list[str]:
    """The screenshot problems: names, light without dark (or dark without light), pictures no page shows."""
    out = []
    used = {i for i in images if i.startswith(SHOTS + "/")}
    for img in sorted(used):
        name = img.rsplit("/", 1)[1]
        if not SHOT_NAME.match(name):
            out.append(f"{img}: a screenshot is named <app>-<page>-<what>-light.webp and -dark.webp")
            continue
        theme = SHOT_NAME.match(name).group(1)
        other = img.replace(f"-{theme}.", "-dark." if theme == "light" else "-light.")
        if other not in used:
            out.append(f"{img} is shown without {other.rsplit('/', 1)[1]}: show both, with :class: only-light and only-dark")
        if not (srcdir / img).exists():
            out.append(f"{img} is not there")
    folder = srcdir / SHOTS
    if folder.is_dir():
        for f in sorted(folder.rglob("*")):
            rel = f.relative_to(srcdir).as_posix()
            if f.is_file() and rel not in used:
                out.append(f"{rel} is shown on no page: show it, or remove it (and its scene)")
    return out


def _check(app, env):
    if not on_design(env):
        return
    errors = []
    for doc in sorted(env.found_docs):
        path = Path(env.doc2path(doc))
        for line, problem in notation(path.read_text()):
            errors.append(f"{path}:{line}: {problem}")
    errors += [f"{env.srcdir}: {p}" for p in shots(Path(env.srcdir), set(env.images))]
    for e in errors:
        logger.error(e, type="pb", subtype="design")
    if errors:   # a failed build, with or without -W
        app.statuscode = 1


def setup(app):
    app.setup_extension("pbref")
    app.connect("env-check-consistency", _check)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
