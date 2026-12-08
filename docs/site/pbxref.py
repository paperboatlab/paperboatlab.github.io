"""Sphinx extension: links between the sections of the docs (docs-design §2), which are separate builds.

    :pb:`paperboat/reference/interface#trash`
    :pb:`the trash <paperboat/reference/interface#trash>`

<section> is paperboat, malachite, julix, articula, simplicial or develop. With no text of its own, the link reads as
its target's titles when the build has it (Interface, The bar), else as its path in words (Paperboat: Interface, The
bar), never as the path. The link goes to
/docs/<section>/<version>/<page>.html#<anchor>, <version> being the one built (v0.4.0 is 0.4.0) or next for anything
else (main, dev, a branch). A link into the section being built is relative, so it works wherever this build is served.

A target this build can't find (a page or anchor of this section that isn't there, or any page of another section,
which this build doesn't have) still links, and is listed at the end of the build as a warning that never fails it,
even with -W: a page may link a platform page that is still to be written. build.py --check-links lists those across
the whole site the same way, without failing.
"""

import re
import sys

from docutils import nodes
from sphinx.util.docutils import ReferenceRole

SECTIONS = ("paperboat", "malachite", "julix", "articula", "simplicial", "develop")
LABELS = {s: s.title() for s in SECTIONS}


def words(slug: str) -> str:
    """A page or anchor slug as words: getting-started is Getting started."""
    text = " ".join(re.sub(r"[-_.]+", " ", slug).split())
    return text[:1].upper() + text[1:]


def readable(section: str, page: str, anchor: str) -> str:
    """The text of a link with none of its own, when its target isn't in the build: Paperboat: Interface, The bar."""
    return f"{LABELS[section]}: {words(page.rsplit('/', 1)[-1])}" + (f", {words(anchor)}" if anchor else "")
TARGET = re.compile(r"^(?P<section>[a-z]+)/(?P<page>[A-Za-z0-9_./-]+?)(?:\.html)?(?:#(?P<anchor>[A-Za-z0-9_.-]+))?$")
CLASS = "pb-xref"


def version_path(release: str) -> str:
    """The version folder of /docs/<section>/: a release's number, else next."""
    m = re.fullmatch(r"v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)", release or "")
    return m.group(1) if m else "next"


def own_section(config) -> str:
    site = config.pb_site
    return site.removeprefix("apps/") if site.startswith("apps/") or site in ("paperboat", "develop") else ""


class PbRole(ReferenceRole):
    def run(self):
        m = TARGET.match(self.target)
        if not m or m["section"] not in SECTIONS:
            msg = self.inliner.reporter.error(
                f":pb: target {self.target!r} is not <section>/<page>[#anchor], <section> one of {', '.join(SECTIONS)}",
                line=self.lineno)
            return [self.inliner.problematic(self.rawtext, self.rawtext, msg)], [msg]
        section, page, anchor = m["section"], m["page"].strip("/"), m["anchor"] or ""
        org = self.env.config.html_context.get("pb_org", "https://paperboatlab.org/")
        url = f"{org}docs/{section}/{version_path(self.config.release)}/{page}.html" + (f"#{anchor}" if anchor else "")
        ref = nodes.reference(self.rawtext, self.title if self.has_explicit_title else readable(section, page, anchor),
                              refuri=url, classes=[CLASS])
        ref["pb_target"] = (section, page, anchor)
        ref["pb_auto"] = not self.has_explicit_title   # its text is the target's titles, once they are known
        self.env.pb_xrefs.append((self.env.docname, self.lineno, section, page, anchor))
        return [ref], []


def _init(app):
    if not hasattr(app.env, "pb_xrefs"):
        app.env.pb_xrefs = []


def _purge(app, env, docname):
    env.pb_xrefs = [x for x in getattr(env, "pb_xrefs", []) if x[0] != docname]


def _merge(app, env, docnames, other):
    env.pb_xrefs.extend(x for x in getattr(other, "pb_xrefs", []) if x[0] in docnames)


def titles(env, page: str, anchor: str) -> str | None:
    """A target's titles, when this build has it: the page's, and the section's of an anchor (Interface, The bar)."""
    if page not in env.titles:
        return None
    text = env.titles[page].astext()
    if anchor:
        node = next((n for n in env.get_doctree(page).findall(nodes.Element) if anchor in n.get("ids", [])), None)
        while node is not None and not isinstance(node, nodes.section):
            node = node.parent
        if node is None:
            return None
        if node.parent is not None and not isinstance(node.parent, nodes.document):   # not the page's own title
            text += ", " + node[0].astext()
    return text


def _resolved(app, doctree, docname):
    """A link into this section: relative, so it follows this build wherever it is served; one with no text of its own
    takes its target's titles."""
    own = own_section(app.config)
    for ref in doctree.findall(nodes.reference):
        target = ref.get("pb_target")
        if not target or target[0] != own or target[1] not in app.env.found_docs:
            continue
        if app.builder.format == "html":
            uri = app.builder.get_relative_uri(docname, target[1])
            ref["refuri"] = uri + (f"#{target[2]}" if target[2] else "")
        if ref.get("pb_auto") and (text := titles(app.env, target[1], target[2])):
            ref.clear()
            ref += nodes.Text(text)


def missing(app) -> list[str]:
    """The :pb: targets not in this build: (where, target, why)."""
    env, own = app.env, own_section(app.config)
    ids: dict[str, set[str]] = {}
    out = []
    for docname, line, section, page, anchor in sorted(env.pb_xrefs):
        where = f"{env.doc2path(docname)}:{line}"
        target = f"{section}/{page}" + (f"#{anchor}" if anchor else "")
        if section != own:
            out.append(f"{where}: {target} (another section's: not in this build)")
        elif page not in env.found_docs:
            out.append(f"{where}: {target} (no such page)")
        elif anchor:
            if page not in ids:
                ids[page] = {i for n in env.get_doctree(page).findall(nodes.Element) for i in n.get("ids", [])}
            if anchor not in ids[page]:
                out.append(f"{where}: {target} (no #{anchor} on that page)")
    return out


def _finished(app, exc):
    if exc:
        return
    gone = missing(app)
    if gone:   # a warning that never fails the build, not Sphinx's (with -W it would)
        print(f"warning: {len(gone)} :pb: link(s) to targets not in this build:", file=sys.stderr)
        for g in gone:
            print(f"  {g}", file=sys.stderr)


def setup(app):
    app.setup_extension("helpjson")   # pb_site
    app.add_role("pb", PbRole())
    app.connect("builder-inited", _init)
    app.connect("env-purge-doc", _purge)
    app.connect("env-merge-info", _merge)
    app.connect("doctree-resolved", _resolved)
    app.connect("build-finished", _finished)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
