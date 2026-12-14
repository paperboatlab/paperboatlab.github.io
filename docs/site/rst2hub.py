"""An app's Sphinx docs (docs/, written to the docs design) as a Malachite hub, for Malachite reader (0.7.0).

    python3 docs/site/rst2hub.py <app>/docs <hub> --app julix --title "Julix docs" --icon pages/julix/tile.png

A one-time move per app (stage 12 of the reader's plan): the hub it writes replaces the app's rst in its repository's
`docs/`, and from then on the docs are kept as Markdown. Each page becomes a note at the same path
(`guides/run-code.rst` → `guides/run-code.md`), so page URLs keep their shape in the export. What the design's Sphinx
docs use, and how the hub says it:

- `toctree::` → a `toctree` block. The root's toctrees list the chapters: a page in a folder brings in that folder's
  `index.md` (written here when the docs have none), whose toctree lists the folder's pages in the root's order, under
  a heading per toctree caption when the folder spans several (Guides: Write, Run, …). The root page is the start
  note (`.malachite/reader.toml`, with the title and the icon).
- `help-id::` → front matter `help: [...]`: the id alone on the page's title, `id#<heading id>` on a section.
- `pb-reference:: <kind>` → a `reference <kind>` block, which the reader draws from the hub's `export/<kind>.json`
  when the docs are built (nothing is written out, so nothing drifts from the code).
- `:doc:`, a section by its title, `:pb:` into this app's docs → Markdown links to the note (`[text](../page.md#id)`,
  the heading's id as the reader gives it, so the link lands on it); a message's Sphinx anchor (`#julix-msg-…`)
  → its help id, the id the reference block gives its section. `:pb:` into another guide → a `pb:` link
  (`[text](pb:paperboat/reference/interface#files)`), which the export resolves per build (`--guides`).
- `figure::`/`image::` → the picture moved into the hub (screenshots from `_static/shots/` to `shots/`) and embedded
  once: a light and dark pair (`:class: only-light` / `only-dark`) is one embed of the `-light` picture, and the
  reader draws its `-dark` twin in the dark theme.
- `:kbd:` → inline code (`Ctrl K`), `:math:`/`math::` → `$…$`/`$$…$$`, admonitions → callouts (`> [!note]`), tables
  → GFM tables (a cell's paragraphs on one line), field and definition lists → bullet lists, `code-block:: julia` →
  a `julia` fence.

The Unreleased banner, the version and the guides are the export's (`malachite hub site --unreleased …`), not the
notes'. Nothing is written into the docs folder; the hub folder is replaced. It needs docutils (Sphinx's).
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from docutils import nodes
from docutils.core import publish_doctree
from docutils.parsers.rst import Directive, directives, roles
from docutils.parsers.rst.directives.body import CodeBlock
from docutils.statemachine import StringList

SECTIONS = ("paperboat", "malachite", "julix", "articula", "simplicial", "develop")
SKIP_DIRS = {"_build", "_static", "_templates", "export", "shots"}
ADMONITIONS = {"note": "note", "tip": "tip", "hint": "tip", "important": "important", "warning": "warning",
               "caution": "caution", "attention": "attention", "danger": "danger", "error": "error", "seealso": "info",
               "todo": "todo"}


# --- the parse: docutils with the design's roles and directives -----------------------------------------------------

class hublink(nodes.Inline, nodes.TextElement):
    """A link into the hub: `page` (a docname), `anchor` (a section id or ''), `explicit` (the text was given)."""


class extlink(nodes.Inline, nodes.TextElement):
    """A `:pb:` link out of this app's docs: `url` (`pb:<guide>/<page>#<heading>`)."""


class refblock(nodes.General, nodes.Element):
    """A `pb-reference::`: `kind`."""


class toc(nodes.Element):
    """A toctree: `entries` (docnames, relative to the page), `caption`."""


class mathinline(nodes.Inline, nodes.TextElement):
    pass


class mathblock(nodes.General, nodes.Element):
    pass


_TEXT_TARGET = re.compile(r"^(.*?)\s*<([^<>]+)>$", re.S)


def _split(text: str) -> tuple[str, str]:
    m = _TEXT_TARGET.match(text)
    return (m.group(1), m.group(2)) if m else ("", text)


def doc_role(name, rawtext, text, lineno, inliner, options=None, content=None):
    label, target = _split(text)
    n = hublink(rawtext, label or target)
    n["page"], n["anchor"], n["explicit"], n["rel"] = target, "", bool(label), True
    return [n], []


def pb_role(name, rawtext, text, lineno, inliner, options=None, content=None):
    label, target = _split(text)
    section, _, rest = target.partition("/")
    page, _, anchor = rest.partition("#")
    if section not in (*SECTIONS, inliner.document.settings.pb_app) or not page:
        msg = inliner.reporter.error(f":pb: {target!r} is not <section>/<page>[#anchor]", line=lineno)
        return [inliner.problematic(rawtext, rawtext, msg)], [msg]
    if section == inliner.document.settings.pb_app:
        n = hublink(rawtext, label or target)
        n["page"], n["anchor"], n["explicit"], n["rel"] = page, anchor, bool(label), False
        return [n], []
    url = f"pb:{section}/{page}" + (f"#{anchor}" if anchor else "")
    words = label or f"{section.capitalize()}: {page.split('/')[-1].replace('-', ' ').capitalize()}"
    n = extlink(rawtext, words)
    n["url"] = url
    return [n], []


def kbd_role(name, rawtext, text, lineno, inliner, options=None, content=None):
    return [nodes.literal(rawtext, text, classes=["kbd"])], []


def math_role(name, rawtext, text, lineno, inliner, options=None, content=None):
    return [mathinline(rawtext, text)], []


class Toctree(Directive):
    has_content = True
    option_spec = {"hidden": directives.flag, "caption": directives.unchanged, "maxdepth": directives.unchanged,
                   "titlesonly": directives.flag, "glob": directives.flag, "numbered": directives.unchanged,
                   "name": directives.unchanged, "includehidden": directives.flag}

    def run(self):
        n = toc()
        n["entries"] = [_split(line.strip())[1] for line in self.content if line.strip()]
        n["caption"] = self.options.get("caption", "")
        return [n]


class HelpId(Directive):
    """`.. help-id::` right after a section's title: the ids go on the section."""
    required_arguments = 1
    optional_arguments = 20

    def run(self):
        section = self.state.parent
        if not isinstance(section, (nodes.section, nodes.document)):
            raise self.error("help-id goes right after a section's title")
        section.setdefault("helpids", []).extend(self.arguments)
        for i in self.arguments:   # the anchor the Sphinx build gives it, so `:pb:` links to it resolve
            section["ids"].append(nodes.make_id(i))
        return []


class PbReference(Directive):
    """`.. pb-reference:: <kind>`: the hub's `reference <kind>` block."""
    required_arguments = 1

    def run(self):
        n = refblock()
        n["kind"] = self.arguments[0]
        return [n]


class Ignored(Directive):
    """`rst-class` and the like: nothing to say in the hub."""
    optional_arguments = 20
    final_argument_whitespace = True
    has_content = True

    def run(self):
        return []


class MathDirective(Directive):
    has_content = True
    optional_arguments = 1
    final_argument_whitespace = True
    option_spec = {"label": directives.unchanged, "nowrap": directives.flag, "name": directives.unchanged}

    def run(self):
        tex = "\n".join(self.content) or (self.arguments[0] if self.arguments else "")
        n = mathblock()
        n["tex"] = tex
        return [n]


class Code(CodeBlock):
    """Sphinx's code-block: the language kept for the fence, no highlighting."""
    option_spec = {**CodeBlock.option_spec, "caption": directives.unchanged, "emphasize-lines": directives.unchanged,
                   "linenos": directives.flag, "lineno-start": int, "dedent": directives.unchanged,
                   "force": directives.flag}

    def run(self):
        lang = self.arguments[0] if self.arguments else ""
        n = nodes.literal_block("\n".join(self.content), "\n".join(self.content))
        n["lang"] = lang
        return [n]


def register():
    roles.register_local_role("doc", doc_role)
    roles.register_local_role("pb", pb_role)
    roles.register_local_role("kbd", kbd_role)
    roles.register_local_role("math", math_role)
    roles.register_local_role("ref", doc_role)
    for name, d in {"toctree": Toctree, "help-id": HelpId, "pb-reference": PbReference, "rst-class": Ignored,
                    "only": Ignored, "index": Ignored, "highlight": Ignored, "code-block": Code, "sourcecode": Code,
                    "code": Code, "math": MathDirective}.items():
        directives.register_directive(name, d)


LEADING_FIELDS = re.compile(r"\A(?:[ \t]*\n)*(?::(?:orphan|nocomments|tocdepth):[^\n]*\n)+")


def parse(path: Path, docs: Path, app: str) -> nodes.document:
    # Sphinx's file-wide fields (`:orphan:`) go first: left in, they would stop the first title being the page's
    text = LEADING_FIELDS.sub(lambda m: "\n" * m.group(0).count("\n"), path.read_text())
    return publish_doctree(
        text, source_path=str(path),
        settings_overrides={"report_level": 3, "halt_level": 5, "file_insertion_enabled": False, "raw_enabled": False,
                            "doctitle_xform": True, "input_encoding": "utf-8", "pb_app": app})


# --- the hub: a page's Markdown -------------------------------------------------------------------------------------

@dataclass
class Page:
    name: str                 # docname: guides/run-code
    doc: nodes.document
    title: str = ""
    help: list[str] = field(default_factory=list)
    orphan: bool = False


MD_SPECIAL = re.compile(r"([\\`*_\[\]<>$~|])")


def esc(text: str) -> str:
    return MD_SPECIAL.sub(r"\\\1", text)


def code_span(text: str) -> str:
    ticks = max((len(m) for m in re.findall(r"`+", text)), default=0) + 1
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{'`' * ticks}{pad}{text}{pad}{'`' * ticks}"


def slug(text: str) -> str:
    """A heading's id as the reader makes it (malachite shared/reader/book.ts): letters and digits, `-` between."""
    return re.sub(r"[\W_]+", "-", text.lower()).strip("-") or "section"


def heading_ids(doc: nodes.document) -> dict[int, str]:
    """Each section's heading id as the reader gives it (by the section node's id()): only h2 and h3 have one, a
    second heading of the same words gets `-2`. A section's level is its depth (the page's title is h1)."""
    out: dict[int, str] = {}
    seen: set[str] = set()

    def walk(node, level):
        for c in node.children:
            if isinstance(c, nodes.section):
                if level in (2, 3):
                    base = slug(c.next_node(nodes.title).astext())
                    sid, n = base, 2
                    while sid in seen:
                        sid, n = f"{base}-{n}", n + 1
                    seen.add(sid)
                    out[id(c)] = sid
                walk(c, level + 1)
    walk(doc, 2)
    return out


def link_text(text: str) -> str:
    return " ".join(text.replace("[", "\\[").replace("]", "\\]").split())


class Writer:
    """One page's doctree to Markdown."""

    def __init__(self, hub: Hub, page: Page):
        self.hub, self.page = hub, page
        self.dir = PurePosixPath(page.name).parent

    # inline ---------------------------------------------------------------------------------------------------------
    def inline(self, node) -> str:
        if isinstance(node, nodes.Text):
            return esc(str(node).replace("\n", " "))
        if isinstance(node, (nodes.system_message, nodes.comment, nodes.footnote_reference)):
            return ""
        if isinstance(node, hublink):
            return self.link(node)
        if isinstance(node, extlink):
            return f"[{self.inlines(node)}]({node['url']})"
        if isinstance(node, mathinline):
            return f"${node.astext()}$"
        if isinstance(node, nodes.literal):
            return code_span(node.astext().replace("\n", " "))
        if isinstance(node, nodes.emphasis):
            inner = self.inlines(node)
            return f"*{inner}*" if inner.strip() else inner
        if isinstance(node, nodes.strong):
            inner = self.inlines(node)
            return f"**{inner}**" if inner.strip() else inner
        if isinstance(node, nodes.reference):
            text = self.inlines(node)
            if node.get("refuri"):
                uri = node["refuri"]
                return f"[{text}]({uri})" if not uri.startswith("#") else text
            ref = node.get("refid") or (node.get("refname") and nodes.fully_normalize_name(node["refname"]))
            if ref:
                return self.section_link(self.page.name, ref, node.astext())
            return text
        if isinstance(node, nodes.image):
            return self.image(node)
        if isinstance(node, (nodes.problematic, nodes.target, nodes.inline, nodes.abbreviation, nodes.title_reference,
                             nodes.subscript, nodes.superscript, nodes.substitution_reference)):
            return self.inlines(node)
        return self.inlines(node) if isinstance(node, nodes.Element) else esc(node.astext())

    def inlines(self, node) -> str:
        return "".join(self.inline(c) for c in node.children)

    def link(self, n: hublink) -> str:
        target = n["page"]
        page = self.hub.docname(self.page.name, target, rel=n["rel"])
        if page is None:
            self.hub.warn(f"{self.page.name}: link to {target!r}: no such page; written as text")
            return esc(n.astext())
        if n["anchor"]:
            return self.section_link(page, n["anchor"], n.astext() if n["explicit"] else None)
        text = n.astext() if n["explicit"] else self.hub.pages[page].title
        return f"[{link_text(text)}]({self.rel(page)}.md)"

    def rel(self, page: str) -> str:
        """A note's path from this note's folder, as a Markdown link names it."""
        return posixpath.relpath(page, self.dir.as_posix())

    def section_link(self, page: str, anchor: str, text: str | None) -> str:
        msg = re.fullmatch(rf"{re.escape(self.hub.app)}-msg-(.+)", anchor)
        if msg and f"{self.hub.app}.msg.{msg.group(1)}" in self.hub.messages:
            # a message's section: the reference block gives its heading the message's help id
            hid = f"{self.hub.app}.msg.{msg.group(1)}"
            return f"[{link_text(text or self.hub.messages[hid])}]({self.rel(page)}.md#{hid})"
        heading = self.hub.anchors.get(page, {}).get(anchor)
        if heading is None:
            self.hub.warn(f"{self.page.name}: link to {page}#{anchor}: no such section; linked to the page")
            return f"[{link_text(text or self.hub.pages[page].title)}]({self.rel(page)}.md)"
        words, sid = heading
        if sid is None:   # an h1 (the page) or an h4: the reader gives it no id
            return f"[{link_text(text or words)}]({self.rel(page)}.md)"
        return f"[{link_text(text or words)}]({self.rel(page)}.md#{sid})"

    def image(self, node) -> str:
        if "only-dark" in node.get("classes", []):
            self.hub.dark.append((self.page.name, node["uri"]))   # its -light twin's embed draws it
            self.hub.picture(self.page.name, node["uri"])
            return ""
        hub_path = self.hub.picture(self.page.name, node["uri"])
        alt = " ".join(node.get("alt", "").split())
        return f"![{esc(alt)}]({self.rel(hub_path)})"

    # blocks ---------------------------------------------------------------------------------------------------------
    def blocks(self, node, level: int) -> list[str]:
        out: list[str] = []
        for c in node.children:
            out += self.block(c, level)
        return [b for b in out if b.strip()]

    def block(self, node, level: int) -> list[str]:
        if isinstance(node, (nodes.title, nodes.comment, nodes.target, nodes.substitution_definition,
                             nodes.system_message, nodes.docinfo, nodes.raw)):
            if isinstance(node, nodes.system_message) and node.get("level", 0) >= 2:
                self.hub.warn(f"{self.page.name}: {node.astext()}")
            return []
        if isinstance(node, toc):
            self.hub.tocs.setdefault(self.page.name, []).append(node)
            return []
        if isinstance(node, refblock):
            return [f"```reference {node['kind']}\n```"]
        if isinstance(node, nodes.section):
            title = node.next_node(nodes.title)
            anchor = self.hub.ids[self.page.name].get(id(node))
            for i in node.get("helpids", []):
                if anchor is None:
                    self.hub.warn(f"{self.page.name}: help id {i} is on a heading the reader gives no id (h4 or "
                                  f"deeper): it points at the page")
                    self.page.help.append(i)
                else:
                    self.page.help.append(f"{i}#{anchor}")
            return [f"{'#' * min(level, 6)} {self.inlines(title)}", *self.blocks(node, level + 1)]
        if isinstance(node, nodes.paragraph):
            text = self.inlines(node).strip()
            return [re.sub(r"^([#+=-]|\d+[.)])(?=\s|$)", r"\\\1", text)] if text else []
        if isinstance(node, nodes.bullet_list):
            return [self.listing(node, lambda i: "- ", level)]
        if isinstance(node, nodes.enumerated_list):
            start = node.get("start", 1)
            return [self.listing(node, lambda i: f"{start + i}. ", level)]
        if isinstance(node, nodes.literal_block):
            text = node.astext()
            lang = node.get("lang") or next((c for c in node.get("classes", []) if c != "code"), "")
            fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
            return [f"{fence}{lang}\n{text}\n{fence}"]
        if isinstance(node, mathblock):
            return [f"$$\n{node['tex'].strip()}\n$$"]
        if isinstance(node, nodes.figure):
            img = node.next_node(nodes.image)
            pic = self.image(img) if img else ""
            cap = node.next_node(nodes.caption)
            legend = node.next_node(nodes.legend)
            if not pic:
                return []
            return [pic, *([f"*{self.inlines(cap)}*"] if cap else []), *(self.blocks(legend, level) if legend else [])]
        if isinstance(node, nodes.image):
            pic = self.image(node)
            return [pic] if pic else []
        if isinstance(node, nodes.table):
            return [self.table(node)]
        if isinstance(node, nodes.Admonition):
            kind = node.tagname if node.tagname != "admonition" else "note"
            title = node.next_node(nodes.title) if node.tagname == "admonition" else None
            head = f"> [!{ADMONITIONS.get(kind, 'note')}]" + (f" {self.inlines(title)}" if title else "")
            body = "\n\n".join(self.blocks(node, level))
            return [head + "\n" + "\n".join(f"> {ln}" if ln else ">" for ln in body.split("\n"))]
        if isinstance(node, (nodes.topic, nodes.sidebar)):
            title = node.next_node(nodes.title)
            body = "\n\n".join(self.blocks(node, level))
            return [f"> [!abstract] {self.inlines(title) if title else ''}".rstrip() + "\n" +
                    "\n".join(f"> {ln}" if ln else ">" for ln in body.split("\n"))]
        if isinstance(node, nodes.block_quote):
            body = "\n\n".join(self.blocks(node, level))
            return ["\n".join(f"> {ln}" if ln else ">" for ln in body.split("\n"))]
        if isinstance(node, nodes.field_list):
            items = []
            for f in node.children:
                name, body = f.children[0], f.children[1]
                items.append(self.item(f"- ", [f"{self.inlines(name)}: " + " ".join(self.blocks(body, level))]))
            return ["\n".join(items)]
        if isinstance(node, nodes.definition_list):
            items = []
            for d in node.children:
                term = d.next_node(nodes.term)
                body = d.next_node(nodes.definition)
                items.append(self.item("- ", [f"**{self.inlines(term)}**: " + (self.blocks(body, level) or [""])[0],
                                              *self.blocks(body, level)[1:]]))
            return ["\n".join(items)]
        if isinstance(node, nodes.line_block):
            return ["  \n".join(self.inlines(ln) for ln in node.children if isinstance(ln, nodes.line))]
        if isinstance(node, nodes.transition):
            return ["---"]
        if isinstance(node, nodes.rubric):
            return [f"**{self.inlines(node)}**"]
        if isinstance(node, (nodes.compound, nodes.container, nodes.legend, nodes.Element)):
            return self.blocks(node, level)
        return [esc(node.astext())]

    def item(self, marker: str, blocks: list[str]) -> str:
        pad = " " * len(marker)
        text = "\n\n".join(blocks)
        lines = text.split("\n")
        return marker + lines[0] + "".join(f"\n{pad}{ln}" if ln else "\n" for ln in lines[1:])

    def listing(self, node, marker, level) -> str:
        items = [self.blocks(li, level) for li in node.children if isinstance(li, nodes.list_item)]
        tight = all(len(b) <= 1 for b in items)
        return ("\n" if tight else "\n\n").join(self.item(marker(i), b or [""]) for i, b in enumerate(items))

    def table(self, node) -> str:
        group = node.next_node(nodes.tgroup)
        head = group.next_node(nodes.thead)
        body = group.next_node(nodes.tbody)

        def cells(row):
            return [" · ".join(b.replace("\n", " ") for b in self.blocks(e, 99)).replace("|", "\\|")
                    for e in row.children if isinstance(e, nodes.entry)]
        rows = [cells(r) for r in (head.children if head else [])] + [cells(r) for r in body.children]
        if not head:   # GFM needs a head: an empty one
            rows.insert(0, [""] * len(rows[0]))
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)

    def markdown(self) -> str:
        doc = self.page.doc
        for i in doc.get("helpids", []):
            self.page.help.append(i)
        body = self.blocks(doc, 2)
        return "\n\n".join([f"# {self.inlines(doc.next_node(nodes.title))}"
                            if doc.next_node(nodes.title) else "", *body]).strip() + "\n"


class Hub:
    def __init__(self, docs: Path, app: str, title: str):
        self.docs, self.app, self.title = docs, app, title
        self.pages: dict[str, Page] = {}
        self.anchors: dict[str, dict[str, tuple[str, str | None]]] = {}   # page → section id → (words, heading id)
        self.ids: dict[str, dict[int, str]] = {}        # page → section node → its heading id in the reader
        msgs = docs / "export" / "messages.json"        # the app's messages, by help id (their sections' ids)
        self.messages: dict[str, str] = {e["id"]: e.get("title", e["id"]) for e in (
            json.loads(msgs.read_text()).get("messages", []) if msgs.exists() else []) if e.get("id")}
        self.tocs: dict[str, list[toc]] = {}
        self.pictures: dict[str, Path] = {}             # hub path → source file
        self.dark: list[tuple[str, str]] = []
        self.warnings: list[str] = []
        register()
        for f in sorted(docs.rglob("*.rst")):
            rel = f.relative_to(docs)
            if any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts[:-1]):
                continue
            name = rel.with_suffix("").as_posix()
            doc = parse(f, docs, app)
            page = Page(name, doc, title=(doc.get("title") or name), orphan=":orphan:" in f.read_text()[:200])
            self.pages[name] = page
            ids = self.ids[name] = heading_ids(doc)
            anchors = {}
            for n in [doc, *doc.findall(nodes.section)]:
                t = n.next_node(nodes.title)
                here = (t.astext() if t else page.title, ids.get(id(n)))
                for i in n.get("ids", []):
                    anchors[i] = here
                for nm in n.get("names", []):
                    anchors.setdefault(nodes.fully_normalize_name(nm), here)
            self.anchors[name] = anchors

    def warn(self, msg: str):
        self.warnings.append(msg)

    def docname(self, here: str, target: str, rel: bool) -> str | None:
        """A `:doc:` target (relative to `here`, or absolute with a leading /) as a docname, when the docs have it."""
        target = target.removesuffix(".rst")
        if rel and not target.startswith("/"):
            parts = []
            for p in (*PurePosixPath(here).parent.parts, *PurePosixPath(target).parts):
                if p == "..":
                    parts and parts.pop()
                elif p != ".":
                    parts.append(p)
            target = "/".join(parts)
        target = target.lstrip("/")
        return target if target in self.pages else None

    def picture(self, here: str, uri: str) -> str:
        src = (self.docs / PurePosixPath(here).parent / uri).resolve()
        rel = src.relative_to(self.docs.resolve()).as_posix()
        hub_path = rel.removeprefix("_static/") if rel.startswith("_static/shots/") else (
            "images/" + rel.removeprefix("_static/") if rel.startswith("_static/") else rel)
        if not src.exists():
            self.warn(f"{here}: picture {uri} is missing")
        self.pictures[hub_path] = src
        return hub_path

    def write(self, out: Path, icon: Path | None) -> dict:
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        texts = {}
        for name, page in self.pages.items():
            texts[name] = Writer(self, page).markdown()
        folders = self.chapters()
        for name, text in texts.items():
            if name in self.tocs and name == "index":
                text = text.rstrip() + "\n\n" + toctree(folders["index"]["entries"])
            elif name in self.tocs:
                text = text.rstrip() + "\n\n" + "\n\n".join(
                    (f"## {esc(t['caption'])}\n\n" if t["caption"] else "") +
                    toctree(self.docname(name, e, True) or e for e in t["entries"]) for t in self.tocs[name])
            self.note(out, name, self.pages[name].title, self.pages[name].help, text)
        for folder, spec in folders.items():
            if folder == "index":
                continue
            captions = [c for c, _ in spec["groups"]]
            single = len(captions) == 1
            title = captions[0] if single and captions[0] else folder.split("/")[-1].replace("-", " ").capitalize()
            body = f"# {esc(title)}\n\n" + "\n\n".join(
                (f"## {esc(c)}\n\n" if c and not single else "") + toctree(es) for c, es in spec["groups"])
            self.note(out, f"{folder}/index", title, [], body)
        for hub_path, src in self.pictures.items():
            (out / hub_path).parent.mkdir(parents=True, exist_ok=True)
            if src.exists():
                shutil.copy2(src, out / hub_path)
        conf = out / ".malachite"
        conf.mkdir()
        (conf / "hub.toml").write_text(f'name = {json.dumps(self.title)}\n')
        # what `paperboat hub config <hub> reader.title …` writes (start and other_pages are their defaults)
        reader = ["# How Malachite reader shows this hub. Set from Settings › Hub › Reader or `paperboat hub config`.",
                  f"title = {json.dumps(self.title)}"]
        if icon:
            shutil.copy2(icon, out / f"icon{icon.suffix}")
            reader.append(f'icon = "icon{icon.suffix}"')
        (conf / "reader.toml").write_text("\n".join(reader) + "\n")
        return {"notes": len(self.pages) + len(folders) - 1, "pictures": len(self.pictures), "pairs": len(self.dark)}

    def chapters(self) -> dict:
        """The root's toctrees as chapters: a page in a folder brings that folder's index note in, once, where the
        folder's first page is; the folder's index lists its pages, grouped by the root toctree's caption."""
        root_entries: list[str] = []
        folders: dict[str, dict] = {}
        for t in self.tocs.get("index", []):
            for e in t["entries"]:
                name = self.docname("index", e, True)
                if name is None:
                    self.warn(f"index: toctree entry {e!r}: no such page")
                    continue
                folder = PurePosixPath(name).parent.as_posix()
                if folder == "." or name == f"{folder}/index":
                    root_entries.append(name)
                    continue
                if f"{folder}/index" in self.pages:   # the docs have the folder's own index: it says its order
                    if f"{folder}/index" not in root_entries:
                        root_entries.append(f"{folder}/index")
                    continue
                spec = folders.setdefault(folder, {"groups": []})
                if f"{folder}/index" not in root_entries:
                    root_entries.append(f"{folder}/index")
                if not spec["groups"] or spec["groups"][-1][0] != t["caption"]:
                    spec["groups"].append((t["caption"], []))
                spec["groups"][-1][1].append(name)
        folders["index"] = {"entries": root_entries}
        return folders

    @staticmethod
    def note(out: Path, name: str, title: str, help_ids: list[str], body: str):
        # the reader's title is the note's first heading: a `title` only where the page's title says otherwise
        first = re.search(r"^# (.*)$", body, re.M)
        front = [] if first and first.group(1) == esc(title) else [f"title: {json.dumps(title, ensure_ascii=False)}"]
        if help_ids:
            front.append("help: [" + ", ".join(json.dumps(h, ensure_ascii=False) for h in help_ids) + "]")
        path = out / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(("---\n" + "\n".join(front) + "\n---\n\n" if front else "") + body.rstrip() + "\n")


def toctree(entries) -> str:
    return "```toctree\n" + "".join(f"[[{e}]]\n" for e in entries) + "```"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("docs", type=Path, help="the app's docs/ (Sphinx, on the docs design)")
    ap.add_argument("hub", type=Path, help="the hub folder to write (replaced)")
    ap.add_argument("--app", required=True, help="the docs' section: julix, malachite, …")
    ap.add_argument("--title", required=True, help="the reader's title (reader.toml), e.g. 'Julix docs'")
    ap.add_argument("--icon", type=Path, help="a square picture for the reader's bar")
    a = ap.parse_args(argv)
    if a.hub.resolve() == a.docs.resolve() or a.docs.resolve() in a.hub.resolve().parents:
        ap.error("the hub goes outside the docs")
    hub = Hub(a.docs, a.app, a.title)
    stats = hub.write(a.hub, a.icon)
    for w in hub.warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(f"rst2hub: {stats['notes']} notes, {stats['pictures']} pictures ({stats['pairs']} light and dark pairs, "
          f"one embed each) → {a.hub}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
