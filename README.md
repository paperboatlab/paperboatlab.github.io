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
| `/<app>/` | each app's page, what it is: `pages/app.html` filled from `pages/<app>.toml` (and `pages/<app>/`: the tile, screenshots). `about` (what it is), `[[compare]]` (how it differs from the tools people usually use, plainly) and `status` lead the page. A `[[feature]]` with `shot = "<name>"` is shown large over `<name>-light.webp`/`-dark.webp`, a real 1440x900 window (a narrow-window shot is as narrow as it shows: Julix's `narrow` 900x900, Articula's 960x900); one with `todo = "<what to show>"` over an empty frame marked "Screenshot to come". `[[together]]` (`app`, `text`, `shot` or `todo`) adds a section before More, With the other apps: a card per app over its picture. `[connect]` (Malachite's: `svg`, a drawing in `pages/<app>/` inlined so it takes the page's tokens, `[[connect.edge]]` what travels between two apps, `[[connect.step]]` one chain walked through, `limits`, `shot` or `todo`) opens that section with the map of how the apps connect; the drawing hides on phones, where the edge list says the same. `[works]` (`apps`, `text`) is the other apps' short strip that links to it A new app is a content file, never a new template; every app in the platform's `apps.toml` needs one |
| `/download/` | the Launcher and the newest release's packages, per target, then how to install the apps and add Paperboat packages (the Launcher's Packages page): `pages/download.html` in `pages/app.html`'s chrome; the buttons are filled in the browser from the GitHub API, so a release needs no rebuild |
| `/apps/<name>/` | `docs/` in each app's repository: the platform's `apps.toml` (`paperboatlab/paperboat`) |

`build.py` reads `toolkits.toml` and `apps.toml` from `paperboat` (the platform's registries), clones the listed
repositories (and `paperboat` itself, for its own `docs/`), discovers tracked versions directly from git refs (`release` branch if present, SemVer
`v*` tags, and `dev`), and builds each version with this repository's `docs/site/build.py` and its theme
in `docs/_static/` (producing HTML and the `help.json` bundle used by each app's Help window). No
private repository is read: the -legacy repositories are private, and their manuals are no longer
published. `tokens.css` is generated from paperboat-ui (checked out beside this repository): run
`python3 docs/gen_tokens.py` when its tokens change (`--check` says whether they did).

## Content that waits for a release

Text about something on paperboat's main, or on an app's main, but not yet released can go in now and show by itself
once it is released. `build.py` reads paperboat's latest release (`repos/paperboatlab/paperboat/releases/latest`; with
`GITHUB_TOKEN` when set), and the latest release of each app a page names, and renders each page as of those releases:

- In `pages/<app>.toml`, any table in a list (`[[feature]]`, `[[step]]`, `[[compare]]`, `[[together]]`, …) may carry
  `since = "0.2.9"` (shown from paperboat's 0.2.9 on) or `until = "0.2.9"` (shown before it). To replace a text, keep
  the old table with `until` and add the new one with `since`, at the same version.
- A gate names an app's own release with the app's repository first: `since = "julix 0.1.8"` shows from Julix's
  0.1.8 on, read from `repos/paperboatlab/julix/releases/latest`.
- In `pages/download.html`, wrap HTML in `<!-- since 0.2.9 -->…<!-- /since -->` or
  `<!-- until 0.2.9 -->…<!-- /until -->` (or `<!-- since julix 0.1.8 -->`).
- If a release can't be read (offline, rate-limited), the site shows what it showed before: `until` content,
  never `since`. `PAPERBOAT_RELEASE=v0.3.0` pretends a release (`PAPERBOAT_RELEASE=` none), and `JULIX_RELEASE`,
  `MALACHITE_RELEASE`, … an app's, for a preview: `PAPERBOAT_RELEASE=v0.2.9 JULIX_RELEASE=v0.1.8 ./site.sh`.
- The site writes the releases it was built for to `/platform-release.json`: `tag` is paperboat's, `releases` every
  repository's it read. The pages workflow's hourly run compares each with that repository's latest release and
  rebuilds and deploys when one differs, so new text goes live within the hour of a release, with no merge. A gate
  on an app no page named before goes into the stamp at the next deploy (the nightly one at the latest). A `release`
  `repository_dispatch` from paperboat's release workflow rebuilds at once (it needs a token with access to this
  repository).

The packages text of P5 to P7 (the user scope, the Launcher's Packages page, Make a package…) waited on `0.2.9`, and
shows plainly since paperboat's v0.3.1 (v0.3.0 was never published); its gates and the text it replaced are gone.
Preview tabs, undo history and P7's Make a package from these… are in each app's first release after them:
Articula's (articula#218 to #227) and Julix's (julix#120, #121, #125 and #129) in their v0.2.0, Malachite's
(malachite#208 to #224: preview tabs, undo, a hub's needs, Make a package, New note from a template) in its v0.2.1 (its
v0.2.0 tag published nothing). They show plainly, and their gates (`articula 0.1.2`, `julix 0.1.8`, `malachite 0.1.11`)
and the text they replaced are gone. Julix's and Articula's 0.3.0 (Julix: scripts writing into the opened folder,
julix#158 with paperboat#430 in paperboat v0.5.0; the Figure panel's Save, julix#162; narrow windows, julix#164 and
#165; Articula: narrow windows with the Variables sheet in the fit, articula#284 and #285) were released with their
text, so it went in plainly, with no gate. Simplicial's Make a package from these… (simplicial#337, #339 and #342) is in
its v0.3.0, its first release after v0.2.0 (there was no 0.2.1), and shows plainly; a `.pss`'s needs were in 0.2.0.

A C++ station's module built in Paperboat's build image (`paperboat module build`, paperboat#300 and #381), so a
host needs podman or docker and no CMake or compiler, is in paperboat v0.4.0: `/download/` says so plainly, and its
gate (`0.3.2`) is gone. Simplicial's pack building the module (simplicial#348) is in its v0.3.0 and shows plainly; the
text about rebuilding with `scripts/build_station_module.sh` and its `simplicial 0.2.1` gates are gone. Articula's export building it (articula#200, #243), on
Articula's page and in Malachite's connect steps, is in Articula v0.2.0 and shows plainly. Articula v0.4.0 has no FMU path (articula#291) and converts an
old FMU-path `.pst` with `articula export --from-pst` (articula#295), released with its text, so it went in plainly. Simplicial
refusing an FMU-path `.pst` in check, pack and start is on Simplicial's main, not released: no page says it yet.
The station host that runs a C++ station from its module (`paperboat-station`, paperboat#301, W4) is in paperboat v0.5.0,
with the optional toolkits in the build image (paperboat#392), and Simplicial v0.3.0 starts stations with it and needs
Paperboat 0.5.0: `/download/` and Simplicial's page say so plainly. A station that needs a toolkit the image lacks, or one an
Articula older than 0.4.0 made on its FMU path, still runs natively on the host's CMake.

## Preview and build

`site.sh` builds the whole site into `_site/` and serves it at <http://localhost:8000/>; the pages
workflow runs the same script with `--no-serve`, so what you review is what deploys:

```sh
./site.sh                                          # clone into work/, build everything, serve
./site.sh --local ~/Projects/paperboatlab --dev-only   # those checkouts' HEAD (an unmerged branch), dev only
```

It needs git, CMake, Ninja and a C++20 compiler (for Simplicial's catalog tool), and installs Sphinx
and Shibuya into `.venv/` if Python lacks them. The catalog tool has an optional toolkit's blocks only when that
toolkit's dependencies are installed, as CI installs them: the opencv toolkit's site needs OpenCV's development files
(`opencv-devel` on Fedora, `libopencv-dev` on Debian and Ubuntu, `opencv` on Homebrew). Without them every other site
builds, `site.sh` says so after configuring, and that site fails with the same reason. Ipopt's
(`coin-or-Ipopt-devel`, `coinor-libipopt-dev`) are optional: without them the optimization toolkit's NLP block is
still listed. `--local` builds committed work only; repositories
not checked out there are cloned. Other options go to `build.py`.

Run the unit tests:

```sh
python3 -m unittest test_build.py      # the end-to-end build needs: pip install sphinx shibuya
```

## CI and releasing

[![pages](https://github.com/paperboatlab/paperboatlab.github.io/actions/workflows/pages.yml/badge.svg?branch=release)](https://github.com/paperboatlab/paperboatlab.github.io/actions/workflows/pages.yml?query=branch%3Arelease)

- Changes to the hub/builder land on `dev` (verified on PRs and pushes without publishing).
- Releasing the docs site happens on the `release` branch (merge `dev` into `release`), nightly,
  manually via `workflow_dispatch`, or on `docs` / `release` `repository_dispatch` events; and within the hour
  of a paperboat release, or of an app release a page waits for (the hourly release check above). Scheduled runs
  build the default branch, `dev`.
