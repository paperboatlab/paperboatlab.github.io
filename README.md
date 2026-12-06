# paperboatlab.github.io

The documentation hub for [Paperboat](https://github.com/paperboatlab/paperboat),
<https://paperboatlab.org/>: the landing page, and every repository's documentation built into one site with one
theme, one version switcher, and one search index. No individual repository turns GitHub Pages on
for itself, as a project site would shadow its path here.

| Path | Source |
| --- | --- |
| `/` | the landing (`landing.html`, built by the design hub's `UI kit and design system/files/rebrand/apps/site/build.py` ([cyyth/paperboat_design_documents](https://github.com/cyyth/paperboat_design_documents)): copy its `index.html` here, never edit it here), `sites.json`, and `versions.json` |
| `/docs/` | the docs hub (`hub.html`) |
| `/paperboat/` | the platform's `docs/` (`paperboatlab/paperboat`): its user and technical manuals |
| `/<site>/` | each site's default version (`release` branch > newest `v*` tag > `dev`) |
| `/<site>/<version>/` | versioned builds tracked from git (`release`, `v*` tags, `dev`) |
| `/toolkits/<package>/` | `simplicial/engine/toolkit/src/<package>/docs/` (built-in toolkits) |
| `/toolkits/<name>/` | `engine/toolkit/<name>/docs/` in each optional toolkit's repository |
| `/<app>/` | each app's page, what it is: `pages/app.html` filled from `pages/<app>.toml` (and `pages/<app>/`: the tile, screenshots). `about` (what it is), `[[compare]]` (how it differs from the tools people usually use, plainly) and `status` lead the page. A `[[feature]]` with `shot = "<name>"` is shown large over `<name>-light.webp`/`-dark.webp`, a real 1440x900 window; one with `todo = "<what to show>"` over an empty frame marked "Screenshot to come". `[[together]]` (`app`, `text`, `shot` or `todo`) adds a section before More, With the other apps: a card per app over its picture. `[connect]` (Malachite's: `svg`, a drawing in `pages/<app>/` inlined so it takes the page's tokens, `[[connect.edge]]` what travels between two apps, `[[connect.step]]` one chain walked through, `limits`, `shot` or `todo`) opens that section with the map of how the apps connect; the drawing hides on phones, where the edge list says the same. `[works]` (`apps`, `text`) is the other apps' short strip that links to it A new app is a content file, never a new template; every app in the platform's `apps.toml` needs one |
| `/download/` | the Launcher and the newest release's packages, per target, then how to install the apps and add Paperboat packages (the Launcher's Packages page): `pages/download.html` in `pages/app.html`'s chrome; the buttons are filled in the browser from the GitHub API, so a release needs no rebuild |
| `/apps/<name>/` | `docs/` in each app's repository: the platform's `apps.toml` (`paperboatlab/paperboat`) |

`build.py` reads `toolkits.toml` and `apps.toml` from `paperboat` (the platform's registries), clones the listed
repositories (and `paperboat` itself, for its own `docs/`), discovers tracked versions directly from git refs (`release` branch if present, SemVer
`v*` tags, and `dev`), and builds each version with this repository's `docs/site/build.py` and its theme
in `docs/_static/` (producing HTML and the `help.json` bundle used by each app's Help window). No
private repository is read: the -legacy repositories are private, and their manuals are no longer
published. `tokens.css` is generated from paperboat-ui (checked out beside this repository): run
`python3 docs/gen_tokens.py` when its tokens change (`--check` says whether they did).

## Preview and build

`site.sh` builds the whole site into `_site/` and serves it at <http://localhost:8000/>; the pages
workflow runs the same script with `--no-serve`, so what you review is what deploys:

```sh
./site.sh                                          # clone into work/, build everything, serve
./site.sh --local ~/Projects/paperboatlab --dev-only   # those checkouts' HEAD (an unmerged branch), dev only
```

It needs git, CMake, Ninja and a C++20 compiler (for Simplicial's catalog tool), and installs Sphinx
and Shibuya into `.venv/` if Python lacks them. `--local` builds committed work only; repositories
not checked out there are cloned. Other options go to `build.py`.

Run the unit tests:

```sh
python3 -m unittest test_build.py      # the end-to-end build needs: pip install sphinx shibuya
```

## CI and releasing

[![pages](https://github.com/paperboatlab/paperboatlab.github.io/actions/workflows/pages.yml/badge.svg?branch=release)](https://github.com/paperboatlab/paperboatlab.github.io/actions/workflows/pages.yml?query=branch%3Arelease)

- Changes to the hub/builder land on `dev` (verified on PRs and pushes without publishing).
- Releasing the docs site happens on the `release` branch (merge `dev` into `release`), nightly,
  manually via `workflow_dispatch`, or on `docs` / `release` `repository_dispatch` events.
