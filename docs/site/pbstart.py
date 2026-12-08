"""Sphinx extension: an app's docs open on its Getting started, never on a contents page.

An app's site (pb_site "apps/<app>") whose docs have a getting_started page: index.html becomes a
redirect to it (old /apps/<app>/ links keep working), and every link to the home page (the top bar's
lockup, the breadcrumbs, Previous on Getting started) goes to Getting started. index.rst stays the
root doc, so its (hidden) toctree still makes the sidebar.
"""

import html
from pathlib import Path

START = "getting_started"

REDIRECT = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<link rel="canonical" href="{url}">
<meta http-equiv="refresh" content="0; url={href}">
<script>location.replace("{href}" + location.search + location.hash);</script>
</head>
<body><p><a href="{href}">{title}</a></p></body>
</html>
"""


def _starts(app) -> bool:
    return (app.builder.format == "html" and app.config.pb_site.startswith("apps/")
            and START in app.env.found_docs and app.config.root_doc != START)


def _page(app, pagename, templatename, ctx, doctree):
    if not _starts(app):
        return
    ctx["root_doc"] = START   # pathto(root_doc): the lockup, the breadcrumbs, Shibuya's "Home"
    prev = ctx.get("prev")
    if pagename == START and prev and prev.get("link") == ctx["pathto"](app.config.root_doc):
        ctx["prev"] = None    # Getting started is the first page: nothing before it


def _finished(app, exc):
    if exc or not _starts(app):
        return
    title = app.env.titles[START].astext() if START in app.env.titles else "Getting started"
    href = app.builder.get_target_uri(START)
    url = app.config.html_baseurl.rstrip("/") + "/" + href if app.config.html_baseurl else href
    (Path(app.outdir) / app.builder.get_target_uri(app.config.root_doc)).write_text(
        REDIRECT.format(title=html.escape(title), href=href, url=html.escape(url)))


def setup(app):
    app.setup_extension("helpjson")   # pb_site
    app.connect("html-page-context", _page)
    app.connect("build-finished", _finished)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
