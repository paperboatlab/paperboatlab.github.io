# The Sphinx settings every toolkit's docs share (<toolkit>/docs, built into /toolkits/<name>/). build.py passes the
# site's own values in the environment. A docs folder with no conf.py is built with docs/site/conf.py (just this); one
# that needs more keeps a conf.py that imports this and adds them.
#
#   python3 docs/site/build.py <docs dir> <out dir> --name toolkits/control --title control

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

SITE = os.environ.get("PB_SITE", "paperboat")
ORG = os.environ.get("PB_ORG_URL", "https://paperboatlab.org/")

project = os.environ.get("PB_TITLE", SITE)

# The umbrella's slate and the paperboat tile (an app's guide, with its accent, is its hub's export: build.py).
TILE = "_static/tiles/paperboat.png"
author = "Paperboat"
release = os.environ.get("PB_VERSION", "")
version = release

# help.json, the search bundle of the site's top bar and of the apps' Help (helpjson)
extensions = ["helpjson"]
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

# The docs' top bar (docs-design §2): Paperboat · Malachite · Julix · Articula · Simplicial, each to its guide.
# build.py passes the ones that exist (PB_DOCS_NAV); a site built alone links to all of them.
DOCS_NAV = json.loads(os.environ.get("PB_DOCS_NAV") or "null") or [
    {"key": k, "title": t, "url": f"{ORG}docs/{k}/"}
    for k, t in (("paperboat", "Paperboat"), ("malachite", "Malachite"), ("julix", "Julix"), ("articula", "Articula"),
                 ("simplicial", "Simplicial"))
]

html_theme_options = {
    "color_mode": "auto",
    "light_logo": TILE,
    "dark_logo": TILE,
    "github_url": "https://github.com/paperboatlab",
}
html_context = {
    "pb_org": ORG,
    "pb_lockup_pre": "Paperboat",
    "pb_lockup_name": project,
    "pb_docs_nav": DOCS_NAV,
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
