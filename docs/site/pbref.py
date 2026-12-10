"""Sphinx extension: the reference pages generated from an app's export, and its help ids.

An app's docs/export/ holds what its code exports for the docs (paperboat-ui docs/export.md): keys.json,
commands.json, settings.json, messages.json and help-ids.json, committed with the app.

    .. pb-reference:: keys | commands | settings | messages
       :export: launcher
       :shared: own

renders the app's own entries from docs/export/<kind>.json (with :export:, docs/export/<name>/<kind>.json: the
platform exports one folder per program, paperboat/ for the CLI and launcher/ for the Launcher): a table of keys, of Ctrl K commands, of settings, or one
section per message (its title, exactly as the app shows it, as the heading; what it means; what to do). What every
app shares (`"from": "kit"`, a setting's `"app": "all"`) is the platform's: the page says so in a line, and links to
the platform's page when it exists (pb_platform_ref). The platform's own docs document them: :shared: own renders
them as its own entries, each message with its section and help id.

    .. help-id:: julix.panel.figure

right after a section's title says that section documents that help id (several ids: one directive, space-separated).
A message section from pb-reference carries its message's id. The build writes help/<id>.html, a redirect to the
section, where the app's F1 and Learn more go (/docs/<app>/<version>/help/<id>.html), and fails when an id in
export/help-ids.json (and every export/<name>/help-ids.json, one set) has no section or a section names an id that
isn't there. kit.msg.* ids are the platform's: one with no section here is allowed, with a warning, and its redirect
goes to the platform's Messages page (or this site's, until that exists). The platform's docs (pb_help_partial) mark
their ids over time: an id with no section there is a warning, and build.py's help_redirects writes its help/<id>.html
to the best page.

The check runs when the docs use help-id at all and export help ids: docs from before the design have
neither, and build as before.
"""

import html
import json
import re
import sys
from pathlib import Path

from docutils import nodes
from docutils.parsers.rst import directives
from sphinx.errors import ExtensionError
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective

logger = logging.getLogger(__name__)

KINDS = ("keys", "commands", "settings", "messages")
HELP_PAGES = ("reference/messages", "user/messages-launcher", "messages")   # where a kit message without a section of its own is sent, on this site

WHERE = {
    "window": "Anywhere in the window",
    "editor": "In the editor",
    "files": "In Files",
    "console": "In the console",
    "canvas": "On the canvas",
    "debug": "While a debug run waits",
    "dialog": "In a dialog",
}
LEVEL = {"error": "Error", "warning": "Warning", "info": "Information", "done": "Done"}
# The words for each kind's shared entries, and the platform page they are on.
SHARED = {
    "keys": ("The keys every Paperboat app shares, such as {e}, are", "Shortcuts"),
    "commands": ("The commands every Paperboat app shares, such as {e}, are", "Commands"),
    "settings": ("The settings every Paperboat app shares, such as {e}, are", "Settings"),
    "messages": ("The messages every Paperboat app shows the same way, such as {e}, are", "Messages"),
}


def esc(text) -> str:
    """Export text as literal rst."""
    return re.sub(r"([\\`*_|<>\[\]])", r"\\\1", str(text or ""))


URL = re.compile(r"https?://[^\s\"'<>`]+?(?=[.,;:!?)\]}]*(?:[\s\"'<>`]|$))")


def prose(text) -> str:
    """Export text as literal rst, its URLs as code: an address in a message is an example (a setting's value, say),
    never a link Sphinx should make (a link to a page that isn't there fails the site's link check)."""
    text, out, at = str(text or ""), [], 0
    for m in URL.finditer(text):
        out += [esc(text[at:m.start()]), f"\\ ``{m.group(0)}``\\ "]
        at = m.end()
    return "".join(out) + esc(text[at:])


def kbd(keys: str) -> str:
    return f":kbd:`{keys}`" if keys else ""


def mac_of(keys: str) -> str:
    """A key as a Mac writes it, when the app says nothing else: Ctrl is ⌘, Alt is Option."""
    return " ".join({"Ctrl": "⌘", "Alt": "Option"}.get(k, k) for k in keys.split(" "))


def menu_path(menu, label: str) -> str:
    """A command as its menu shows it: **View › Theme › Dark**, or its label alone when no menu has it."""
    parts = ([menu] if isinstance(menu, str) else list(menu or [])) + [label]
    return "**" + esc(" › ".join(parts)) + "**"


def list_table(kind: str, head: list[str], rows: list[list[str]], widths: list[int] | None = None) -> str:
    out = f".. list-table::\n   :header-rows: 1\n   :class: pb-ref pb-ref-{kind}\n"
    if widths:
        out += f"   :widths: {' '.join(map(str, widths))}\n"
    out += "\n"
    for row in [head, *rows]:
        for i, cell in enumerate(row):
            lines = (cell or "").split("\n")
            out += f"   {'*' if i == 0 else ' '} - {lines[0]}\n" + "".join(f"       {ln}\n" if ln else "\n" for ln in lines[1:])
    return out + "\n"


def value(v) -> str:
    if isinstance(v, bool):
        return "``true``" if v else "``false``"
    if v is None or v == "":
        return ""
    if isinstance(v, (dict, list)):
        return f"``{json.dumps(v)}``"
    return f"``{v}``"


def export_dir(srcdir: Path, name: str = "") -> Path:
    """docs/export/, or the export of one of several programs: docs/export/<name>/."""
    return srcdir / "export" / name if name else srcdir / "export"


def help_id_files(srcdir: Path) -> list[Path]:
    """export/help-ids.json and every export/<name>/help-ids.json: the docs' help ids are all of them, as one set."""
    return [p for p in [srcdir / "export/help-ids.json", *sorted((srcdir / "export").glob("*/help-ids.json"))] if p.exists()]


def load(srcdir: Path, kind: str, name: str = "") -> dict:
    path = export_dir(srcdir, name) / f"{kind}.json"
    data = json.loads(path.read_text())
    if not str(data.get("schema", "")).startswith(f"paperboat-{kind}/"):
        raise ValueError(f"{path}: schema {data.get('schema')!r} is not paperboat-{kind}/…")
    return data


def shared(entry: dict, kind: str) -> bool:
    return entry.get("from") == "kit" or (kind == "settings" and entry.get("app") == "all")


def render(kind: str, data: dict, app: str, platform_url: str, shared_own: bool = False) -> str:
    """The rst of one pb-reference: the app's own entries, then a line on the shared ones (with shared_own, the
    platform's docs: every entry is its own)."""
    entries = data[kind]
    own = [e for e in entries if shared_own or not shared(e, kind)]
    common = [e for e in entries if not shared_own and shared(e, kind)]
    out = ""
    if kind == "keys":
        macs = any(e.get("mac") and e["mac"] != mac_of(e["keys"]) for e in own)
        rows = [[kbd(e["keys"]), *([kbd(e.get("mac", ""))] if macs else []), menu_path(e.get("menu"), e["label"]),
                 WHERE.get(e.get("where"), esc(e.get("where", "")))] for e in own]
        if own:
            out += ("On a Mac, Ctrl is Cmd and Alt is Option.\n\n" if not macs else "") + list_table(kind,
                ["Keys", *(["Mac"] if macs else []), "Command", "Where"], rows, [20, *([20] if macs else []), 50, 30])
    elif kind == "commands":
        rows = [[menu_path(e.get("menu"), e["label"]), "\n\n".join(kbd(k) for k in e.get("keys", [])),
                 esc(e.get("when", ""))] for e in own]
        if own:
            out += list_table(kind, ["Command", "Keys", "Runs when"], rows, [45, 25, 30])
    elif kind == "settings":
        def takes(e):
            if e.get("values"):
                labels = e.get("labels") or []
                return ", ".join(f"{esc(labels[i])} ({value(v)})" if i < len(labels) else value(v) for i, v in enumerate(e["values"]))
            if e.get("range"):
                return f"{value(e['range'][0])} to {value(e['range'][1])}"
            return f"any {esc(e.get('type', 'value'))}"
        rows = [[f"**{esc(e.get('label') or e['key'])}**\n\n``{e['key']}``" + (f"\n\n{esc(e['hint'])}" if e.get("hint") else ""),
                 esc(" › ".join(x for x in (e.get("page"), e.get("section")) if x)), value(e.get("default")), takes(e),
                 esc(e.get("applies", ""))] for e in own]
        if own:
            out += list_table(kind, ["Setting", "In Settings", "Default", "Takes", "Applies"], rows, [34, 18, 12, 24, 12])
        else:
            out += f"{esc(app)} has no settings of its own.\n\n"
    elif kind == "messages":
        for e in own:
            title = esc(" ".join(e["title"].split()))   # a title on two lines in the app is one heading
            out += f"{title}\n{'-' * (len(title) + 4)}\n\n.. help-id:: {e['id']}\n\n"
            line = LEVEL.get(e.get("level"), esc(e.get("level", "")))
            if e.get("detail"):
                line += f" · *{esc(e['detail'])}*"
            out += f".. rst-class:: pb-msg-line\n\n{line}\n\n"
            if e.get("params"):
                out += "".join(f":``{{{k}}}``: {prose(v)}\n" for k, v in e["params"].items()) + "\n"
            out += f"{prose(e.get('meaning', ''))}\n\n**What to do:** {prose(e.get('fix', ''))}\n\n"
    if common:
        sentence, page = SHARED[kind]
        sample = " and ".join(
            kbd(e["keys"]) if kind == "keys" else
            f"*{esc(e['title'])}*" if kind == "messages" else
            f"**{esc(e.get('label') or e.get('key'))}**" for e in common[:2])
        where = f"`the Paperboat {page} reference <{platform_url}>`__" if platform_url else f"the Paperboat {page} reference"
        line = sentence.format(e=sample) + f" in {where}."
        shared_line = f".. rst-class:: pb-shared\n\n{line}\n\n"
        # after the table; before the messages, as after a message's section it would be part of it
        out = shared_line + out if kind == "messages" else out + shared_line
    return out


class PbReference(SphinxDirective):
    """.. pb-reference:: keys|commands|settings|messages [:export: <name>] [:shared: own]"""
    required_arguments = 1
    has_content = False
    option_spec = {"export": directives.unchanged_required, "shared": lambda arg: directives.choice(arg, ("own",))}

    def run(self):
        kind = self.arguments[0]
        if kind not in KINDS:
            raise self.error(f"pb-reference: {kind!r} is not one of {', '.join(KINDS)}")
        srcdir = Path(self.env.srcdir)
        name = self.options.get("export", "")
        if name and not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise self.error(f"pb-reference {kind}: :export: {name!r} is not a folder name of export/")
        rel = f"export/{name + '/' if name else ''}{kind}.json"
        path = srcdir / rel
        if not path.exists():
            raise self.error(f"pb-reference {kind}: no {rel} beside the docs (the app's npm run docs:export writes it)")
        self.env.note_dependency(str(path))
        try:
            data = load(srcdir, kind, name)
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            raise self.error(f"pb-reference {kind}: {e}")
        cfg = self.config
        text = render(kind, data, cfg.project, (cfg.pb_platform_ref or {}).get(kind, ""), self.options.get("shared") == "own")
        return self.parse_text_to_nodes(text, allow_section_headings=True)


def anchor(help_id: str) -> str:
    return nodes.make_id(help_id)


class HelpId(SphinxDirective):
    """.. help-id:: <id> [<id> …], right after a section's title."""
    required_arguments = 1
    optional_arguments = 20
    has_content = False

    def run(self):
        section = self.state.parent
        # (docutils puts a note on a title another section has too right after it: not content)
        before = [n for n in section.children if not isinstance(n, nodes.system_message)]
        if not isinstance(section, nodes.section) or len(before) != 1 or not isinstance(before[0], nodes.title):
            raise self.error("help-id goes right after a section's title")
        ids = self.env.pb_help_ids
        for help_id in self.arguments:
            if not re.fullmatch(r"[a-z][a-z0-9]*\.[a-z]+\.[a-z0-9][a-z0-9-]*", help_id):
                raise self.error(f"help-id {help_id!r} is not <app>.<kind>.<name>")
            if help_id in ids and ids[help_id][0] != self.env.docname:
                raise self.error(f"help-id {help_id} is documented twice: here and in {ids[help_id][0]}")
            if help_id in ids:
                raise self.error(f"help-id {help_id} is on two sections of this page")
            target = anchor(help_id)
            section["ids"].append(target)
            self.state.document.ids[target] = section
            ids[help_id] = (self.env.docname, target, self.get_source_info()[1])
        return []


REDIRECT = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url={href}">
<script>location.replace("{href}");</script>
</head>
<body><p><a href="{href}">{title}</a></p></body>
</html>
"""


def _init(app):
    if not hasattr(app.env, "pb_help_ids"):
        app.env.pb_help_ids = {}


def _purge(app, env, docname):
    env.pb_help_ids = {k: v for k, v in getattr(env, "pb_help_ids", {}).items() if v[0] != docname}


def _merge(app, env, docnames, other):
    env.pb_help_ids.update({k: v for k, v in getattr(other, "pb_help_ids", {}).items() if v[0] in docnames})


def known_ids(srcdir: Path) -> list[dict] | None:
    """Every help id the docs export (help_id_files), each once; None when they export none."""
    files = help_id_files(srcdir)
    if not files:
        return None
    out = {}
    for path in files:
        data = json.loads(path.read_text())
        if not str(data.get("schema", "")).startswith("paperboat-help-ids/"):
            raise ExtensionError(f"{path}: schema {data.get('schema')!r} is not paperboat-help-ids/…")
        for k in data["ids"]:
            out.setdefault(k["id"], k)
    return list(out.values())


def problems(env, partial: bool = False) -> tuple[list[str], list[str], list[str]]:
    """(errors, the kit ids allowed missing, the others allowed missing) of this site's help ids against its exports.
    partial (the platform's docs): an id with no section is allowed, and its redirect goes to the best page."""
    known = known_ids(Path(env.srcdir))
    used = env.pb_help_ids
    if known is None or not used:
        return [], [], []
    ids = {k["id"] for k in known}
    errors = [f"{env.doc2path(doc)}:{line}: help-id {i} is not in export/help-ids.json or any export/*/help-ids.json"
              for i, (doc, _, line) in sorted(used.items()) if i not in ids]
    missing = [k for k in known if k["id"] not in used and not k["id"].startswith("kit.")]
    kit = [k["id"] for k in known if k["id"] not in used and k["id"].startswith("kit.")]
    if partial:
        return errors, kit, [k["id"] for k in missing]
    errors += [f"help id {k['id']} ({k.get('kind')}: {k.get('title')}) has no section: put `.. help-id:: {k['id']}` "
               f"after the title of the section that documents it" for k in missing]
    return errors, kit, []


def _check(app, env):
    errors, kit, loose = problems(env, app.config.pb_help_partial)
    for e in errors:
        logger.error(e, type="pb", subtype="help-id")
    if errors:   # a failed build with or without -W: the app's F1 and Learn more would land on no page
        app.statuscode = 1
    if loose:
        print(f"warning: {len(loose)} help ids have no section yet ({', '.join(loose[:3])}{', …' if len(loose) > 3 else ''}); "
              f"their help pages lead to the best page meanwhile", file=sys.stderr)
    if kit:
        print(f"warning: {len(kit)} kit.msg.* help ids have no section here; they belong to the platform's docs "
              f"(and lead to its Messages page meanwhile)", file=sys.stderr)


def _write(app, exc):
    if exc or app.builder.format != "html":
        return
    env = app.env
    used = env.pb_help_ids
    known = known_ids(Path(env.srcdir))
    if not used:
        return
    out = Path(app.outdir) / "help"
    out.mkdir(exist_ok=True)
    titles = {k["id"]: k.get("title", k["id"]) for k in known or []}
    targets = {i: f"../{app.builder.get_target_uri(doc)}#{a}" for i, (doc, a, _) in used.items()}
    page = next((p for p in HELP_PAGES if p in env.found_docs), "")
    msgs = (app.config.pb_platform_ref or {}).get("messages") or (f"../{app.builder.get_target_uri(page)}" if page else "")
    if msgs:
        targets |= {k["id"]: msgs for k in known or [] if k["id"].startswith("kit.") and k["id"] not in used}
    for i, href in sorted(targets.items()):
        (out / f"{i}.html").write_text(REDIRECT.format(title=html.escape(titles.get(i, i)), href=html.escape(href)))
    # help.json carries the map too, for the app's Help window: id -> the section's URL.
    hj = Path(app.outdir) / "help.json"
    if hj.exists():
        data = json.loads(hj.read_text())
        base = app.config.html_baseurl or ""
        data["help_ids"] = {i: (base + h.removeprefix("../") if not h.startswith("http") else h) for i, h in sorted(targets.items())}
        hj.write_text(json.dumps(data, ensure_ascii=False))


def setup(app):
    app.setup_extension("helpjson")   # help.json is written first (its build-finished is connected first)
    app.add_config_value("pb_platform_ref", {}, "env")
    app.add_config_value("pb_help_partial", False, "env")   # the platform's docs: ids marked over time (problems)
    app.add_directive("pb-reference", PbReference)
    app.add_directive("help-id", HelpId)
    app.connect("builder-inited", _init)
    app.connect("env-purge-doc", _purge)
    app.connect("env-merge-info", _merge)
    app.connect("env-check-consistency", _check)
    app.connect("build-finished", _write)
    return {"parallel_read_safe": True, "parallel_write_safe": True, "env_version": 1}
