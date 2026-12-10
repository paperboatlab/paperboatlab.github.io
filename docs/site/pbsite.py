# The Sphinx settings every Paperboat docs site shares: the engine's (docs/api), each toolkit's
# (<toolkit>/docs) and each program's (<repo>/docs). build.py passes the site's own values in the
# environment. A docs folder with no conf.py is built with docs/site/conf.py (just this); one that
# needs more (the engine's top-bar menus) keeps a conf.py that imports this and adds them.
#
#   python3 docs/site/build.py <docs dir> <out dir> --name control --title "control toolkit"

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SITE = os.environ.get("PB_SITE", "paperboat")
ORG = os.environ.get("PB_ORG_URL", "https://paperboatlab.org/")

project = os.environ.get("PB_TITLE", SITE)

# The rebrand: an app's site takes its accent and tile (tokens.css picks the accent from data-app on <html>);
# the platform, the toolkits and anything else stay on the umbrella's slate and the paperboat tile.
APPS = {"simplicial": "Simplicial", "articula": "Articula", "julix": "Julix", "malachite": "Malachite"}
PB_APP = SITE.removeprefix("apps/") if SITE.removeprefix("apps/") in APPS else ""
TILE = f"_static/tiles/{PB_APP or 'paperboat'}.png"
author = "Paperboat"
release = os.environ.get("PB_VERSION", "")
version = release

# help.json, the apps' Help bundle; an app's docs open on Getting started; the reference generated from an app's export
# and its help ids (pb-reference, help-id); the design's checks (notation, screenshots); :pb: links between sections
extensions = ["helpjson", "pbstart", "pbref", "pbcheck", "pbxref"]
pb_site = SITE
exclude_patterns = ["_build"]
templates_path = [str(HERE / "_templates")]

html_theme = "shibuya"
html_static_path = [str(HERE.parent / "_static")]
html_css_files = ["tokens.css", "brand.css", "blocks.css"]
html_js_files = ["pbsearch.js"]   # one search over the whole site (the top bar's box)
html_title = project
html_baseurl = os.environ.get("PB_SITE_URL", ORG + SITE + "/")
html_favicon = str(HERE.parent / TILE)
html_show_sphinx = False
highlight_language = "none"
primary_domain = None

# The docs' top bar (docs-design §2): Paperboat · Malachite · Julix · Articula · Simplicial · Develop, each to its docs'
# start. build.py passes the ones that exist (PB_DOCS_NAV); a site built alone links to today's sites.
DOCS_NAV = json.loads(os.environ.get("PB_DOCS_NAV") or "null") or [
    {"key": "paperboat", "title": "Paperboat", "url": ORG + "paperboat/"},
    *({"key": a, "title": APPS[a], "url": f"{ORG}apps/{a}/getting_started.html"} for a in ("malachite", "julix", "articula", "simplicial")),
]
# Where the platform's reference pages are, for what every app shares (pbref): {kind: url}; none yet, no link.
pb_platform_ref = json.loads(os.environ.get("PB_PLATFORM_REF") or "{}")
# The platform's docs mark their help ids over time (two exports: export/paperboat/, export/launcher/): an id with no
# section yet is a warning, and its help page leads to the best page (pbref, build.py help_redirects).
pb_help_partial = SITE == "paperboat"
# A build of an app's main, not released (/docs/<app>/next/): every page says so, and links to the released docs.
UNRELEASED = os.environ.get("PB_UNRELEASED", "")

html_theme_options = {
    "color_mode": "auto",
    "light_logo": TILE,
    "dark_logo": TILE,
    "github_url": "https://github.com/paperboatlab",
}
html_context = {
    "pb_app": PB_APP,
    "pb_org": ORG,
    "pb_lockup_pre": "" if SITE == "paperboat" else "Paperboat",
    "pb_lockup_name": APPS.get(PB_APP) or ("Paperboat" if SITE == "paperboat" else project),
    "pb_docs_nav": DOCS_NAV,
    "pb_nav_key": PB_APP or ("paperboat" if SITE == "paperboat" else ""),
    "pb_unreleased": UNRELEASED,   # the released docs' URL, or "-" when there is no release on the design yet
    "pb_search_index": os.environ.get("PB_SEARCH_INDEX", ORG + "_hub/search.json"),
}

_versions_raw = os.environ.get("PB_VERSIONS_JSON", "").strip()
if _versions_raw:
    _parsed = json.loads(_versions_raw)
    _choices = [(v["version"], v["url"]) if isinstance(v, dict) else (v[0], v[1]) for v in _parsed]
    html_context |= {
        "versions": _choices,
        "current_version": release or (_choices[0][0] if _choices else ""),
    }
