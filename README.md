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
| `/<site>/` | each site's default version: the newest release (from the repository's `release` branch when it holds that release, below) > `dev` |
| `/<site>/<version>/` | versioned builds tracked from git (`v*` tags, the `release` branch at its tag's version, `dev`) |
| `/toolkits/<package>/` | `simplicial/engine/toolkit/src/<package>/docs/` (built-in toolkits) |
| `/toolkits/<name>/` | `engine/toolkit/<name>/docs/` in each optional toolkit's repository |
| `/<app>/` | each app's page, what it is: `pages/app.html` filled from `pages/<app>.toml` (and `pages/<app>/`: the tile, screenshots). `about` (what it is), `[[compare]]` (how it differs from the tools people usually use, plainly) and `status` lead the page. A section a page has nothing for isn't there: no `[[compare]]` and no `status` shows no Compared with other tools, no `runs` line no What it runs heading (the `tags` stay, alone), no `[[step]]` no Get started, no `[[together]]` no With the other apps; `heading = ""` drops the What you do with it heading over the intro and the features. A `[[feature]]` with `shot = "<name>"` is shown large over `<name>-light.webp`/`-dark.webp`, a real 1440x900 window (a narrow-window shot is as narrow as it shows: Julix's `narrow` 900x900, Articula's 960x900); one with `todo = "<what to show>"` over an empty frame marked "Screenshot to come". `part` on a showcased feature names the group it opens, over its title. `[[coming]]` (`text`) lists what isn't there yet, in a Coming section after the features; gate an entry with `until` at the release that ships it. `[[together]]` (`app`, `text`, `shot` or `todo`) adds a section before More, With the other apps: a card per app over its picture. `[connect]` (Malachite's: `svg`, a drawing in `pages/<app>/` inlined so it takes the page's tokens, `[[connect.edge]]` what travels between two apps, `[[connect.step]]` one chain walked through, `limits`, `shot` or `todo`) opens that section with the map of how the apps connect; the drawing hides on phones, where the edge list says the same. `[works]` (`apps`, `text`) is the other apps' short strip that links to it A new app is a content file, never a new template; every app in the platform's `apps.toml` needs one |
| `/download/` | the Launcher and the newest release's packages, per target, then how to install the apps and add Paperboat packages (the Launcher's Packages page): `pages/download.html` in `pages/app.html`'s chrome; the buttons are filled in the browser from the GitHub API, so a release needs no rebuild |
| `/apps/<name>/` | `docs/` in each app's repository: the platform's `apps.toml` (`paperboatlab/paperboat`) |
| `/docs/<app>/next/` | an app's `main` when its `docs/` is written to the docs design (below), marked unreleased on every page |
| `/docs/<app>/<version>/` | each release tag on the design (`v0.4.0` at `0.4.0/`, what the app's F1 opens), from the `release` branch for the release it holds |
| `/docs/<app>/next/`, `/docs/<app>/<version>/` from a hub | a version whose `docs/` is a Malachite hub (it has `.malachite/`): Malachite reader's site export of it (below), with the reader's own bar, version picker and guide switcher; Julix's `main` from 2026-12 |
| `/docs/<app>/` | leads to the newest release on the design (or with help ids, below); until there is one, to `/apps/<app>/`, which stays the default |
| `/docs/paperboat/<version>/`, `/docs/paperboat/next/` | the platform's docs the same way, from the first version that exports help ids (0.6.0, its `release` branch) and its `main`, beside `/paperboat/`, which stays; older versions stay in the picker at `/paperboat/<tag>/`. The CLI's F1 and Learn more open `help/<id>.html` here |
| `/docs/launcher/<version>/help/<id>.html` | the Launcher's F1 and Learn more: each of its help ids (`docs/export/launcher/help-ids.json`) leads to the section of `/docs/paperboat/<version>/` that documents it; the Launcher has no docs of its own |

`build.py` reads `toolkits.toml` and `apps.toml` from `paperboat` (the platform's registries), clones the listed
repositories (and `paperboat` itself, for its own `docs/`), discovers tracked versions directly from git refs (SemVer
`v*` tags, a `release` branch standing in for its tag, and `dev`), and builds each version with this repository's `docs/site/build.py` and its theme
in `docs/_static/` (producing HTML and the `help.json` bundle used by each app's Help window). No
private repository is read: the -legacy repositories are private, and their manuals are no longer
published. `tokens.css` is generated from paperboat-ui (checked out beside this repository): run
`python3 docs/gen_tokens.py` when its tokens change (`--check` says whether they did).

## Docs written to the design

The docs design (one skeleton per app: Getting started, Tutorials, Guides, Concepts, Reference, With other apps, Release
notes) is built by the same `docs/site/` with three Sphinx extensions:

- `.. pb-reference:: keys|commands|settings|messages` (`pbref.py`) renders a reference from the app's committed
  `docs/export/<kind>.json` (paperboat-ui's `docs/export.md`; with `:export: <name>`, `docs/export/<name>/<kind>.json`:
  the platform exports one folder per program, `paperboat/` for the CLI and `launcher/` for the Launcher): a table of the app's own keys, Ctrl K commands or
  settings, or one section per message, its title as the app shows it as the heading, then what it means and what to
  do. What every app shares (`"from": "kit"`, a setting's `"app": "all"`) is the platform's: the page says so in a
  line, linking the platform's page when its docs have one (`reference/<page>.rst`, or the user manual's `shortcuts`
  and `settings` meanwhile). In the platform's own docs `:shared: own` renders the kit's entries as its own, each message
  with its section and help id.
- `.. help-id:: <id>` right after a section's title says that section documents the help id (pb-reference gives each
  message its own). The build writes `help/<id>.html`, a redirect to the section, which the app's F1 and Learn more
  open, and adds `help_ids` to `help.json`. It fails, with `-W` or without, when an id in `export/help-ids.json` has
  no section or a section names one that isn't there; a `kit.msg.*` id is the platform's, allowed missing with a
  warning, and its redirect goes to the platform's Messages page (this site's until there is one). The help ids are
  `export/help-ids.json` and every `export/<name>/help-ids.json`, as one set. The platform's docs mark theirs over time:
  there an id with no section is a warning, and its `help/<id>.html` leads to the best page (as below).
- `pbcheck.py`: no key written with `+` (`Ctrl+K`: keys are `:kbd:` with spaces), no `▸` in a menu path (`›`), and
  every screenshot in `_static/shots/` shown, light and dark both (`<app>-<page>-<what>-light.webp` and `-dark.webp`,
  `:class: only-light` and `only-dark`), and present.

- `` :pb:`the trash <paperboat/reference/interface#trash>` `` (`pbxref.py`) links another section of the docs
  (`paperboat`, `malachite`, `julix`, `articula`, `simplicial`, `develop`): `/docs/<section>/<version>/<page>.html#<anchor>`,
  the version being built (`v0.4.0` is `0.4.0`), else `next`; into the section being built, relatively. With no text of its own it reads as the target's titles (`Interface, The bar`) when the build has it, else as
  its path in words (`Paperboat: Interface, The bar`). A target the
  build doesn't have (a page or anchor of its own section, or any other section's page) still links, and is listed at
  the end of the build as a warning that never fails it, even with `-W`; `--check-links` lists such links as warnings.

Docs are on the design when they have `export/help-ids.json` and mark a section with `help-id` (or render the
messages); others build as before, without the checks. Docs that export help ids but mark no section yet (an app whose
F1 already opens `/docs/<app>/<version>/help/<id>.html`, such as Simplicial 0.4.1) are published at `/docs/<app>/…` too,
from their usual build, with `help/<id>.html` written by `build.py` (`help_redirects`): to a section titled as the id,
on a user manual page first; else, for a panel, page or dialog, to the user manual page; else to the start page; never
to a page that is only a contents list. Their links are checked as `/apps/<app>/`'s are, as warnings. Once the docs
mark their sections, the design's build takes over. Those versions are published at `/docs/<app>/…` as well
(`/docs/<app>/next/` from `main`, with the Unreleased banner linking today's docs), and `/apps/<app>/` stays as it is.
An app's CI can run the same build on its own docs, which fails on the same problems:

```sh
python3 docs/site/build.py docs out --name apps/julix --title Julix --version next --unreleased -
```

Every docs page has the docs' top bar: Paperboat, Malachite, Julix, Articula, Simplicial and Develop, each to its docs
(one with none is left out), the version picker, and one search over the whole site (`docs/_static/pbsearch.js`,
over `/_hub/search.json`, which `build.py` writes from every site's `help.json`). After a build,
`python3 build.py --check-links _site` checks every link between the built pages and its `#anchor`: one broken on a
page on the design fails (the pages workflow: on a PR or a push to dev; a deploy only warns), one elsewhere warns.

## Docs that are a Malachite hub

An app's docs move from Sphinx to a Malachite hub, read in Malachite reader (the owner's decision, 2026-12-09): its
repository's `docs/` becomes the hub (`.malachite/`, Markdown notes at the rst pages' paths, `toctree` blocks,
`help:` front matter, `reference` blocks reading `docs/export/*.json`, `pb:` links, light and dark pictures under
`shots/`). `docs/site/rst2hub.py` converts an app's rst once; the app keeps the Markdown from then on. Julix's `main`
is the first.

`build.py` publishes such a version (`is_hub`) only at `/docs/<app>/<version>/` (`next` for `main`), exported by
Malachite's site export (`build_hub`):

```sh
malachite hub site <repo>/docs _site/docs/julix/next --check --version next --unreleased \
  --guides <guides file> --site https://paperboatlab.org/versions.json --search https://paperboatlab.org/_hub/search.json
```

- **The Malachite** is the release `build.py`'s `MALACHITE` names (`v0.7.0`), the one the apps' CI pins in
  Malachite's `hub-site` action: a bump is that line. `build.py --fetch` downloads its tarball into
  `work/malachite-release/<tag>/`; `--malachite <folder or bin>` takes another (a built checkout). It needs Node 22.18 or newer
  (the pages workflow sets up Node 22).
- **The guides file** (`--guides`) gives each guide of the platform's `apps.toml`, and the platform's, its base URL for
  this build: for a `next` build each guide's `next/`, else its newest release, else `/apps/<app>/`; for a release
  build, each guide's newest release. A `pb:` link into another guide goes there.
- **`versions.json`** (`--site`) holds, beside the site's own `sites`, the reader's list of guides and versions
  (`malachite-reader-versions/1`): each guide's `next`, its releases at `/docs/<app>/<version>/` (a Sphinx one is
  an "older site"), and its older releases at `/apps/<app>/<tag>/`. The reader's version picker and guide switcher read it.
- **`/_hub/search.json`** (`--search`) holds, beside the Sphinx search's `items`, the reader's merged search
  (`malachite-reader-search/1`): each hub export's pages and each Sphinx build's pages, with their guide and version.
- **F1**: the export writes `help/<id>.html` for every help id itself, at the address the app's F1 and Learn more
  open; `--check` fails when an id of `docs/export/help-ids.json` has no page, so a hub that fails it is a failed
  version (the last good build stays, as for Sphinx).
- **Released versions stay as built**: a tag whose `docs/` is still rst keeps its Sphinx build at
  `/docs/<app>/<version>/` and `/apps/<app>/`. Only versions from the first one with the hub are exported, and
  `/docs/<app>/` still leads to the newest release, whichever it is.

`--check-links` treats a hub page's link into another guide as a `:pb:` link: a page still to be written warns.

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
text, so it went in plainly, with no gate. Malachite's 0.3.0 (a narrow window and the bar's icons only, malachite#265 and #266; the stopped-server card,
#264; keys typed after New note, #270) was released with its text, so it went in plainly. Its cells writing into the
hub (malachite#263) need paperboatd's `readonly_paths`, which is in paperboat v0.6.0: that text shows plainly, saying
it needs Paperboat 0.6.0, and its `0.6.0` gate and the read-only text before it are gone. Malachite's 0.4.0 (Malachite reader, malachite#339; the toctree
block and its Contents card, #334 and #337; Settings › Hub › Reader, #335; Export hub as a site and `paperboat hub
site`, and Export note as HTML, #343; the `<malachite-reader>` element and `?embed`, #342; Reveal in Files and web
pages, #328; the kit's graph without jitter and the bar's fit at every scale, #306 and #279) was released with its
text, so it went in plainly. Malachite's 0.5.0 (an app's docs as a hub: `malachite hub site` from a checkout with
`--check` and `--json`, malachite#357 and #381; `help/<id>.html`, #359; light and dark picture pairs, #360; the
reference block, #361; `pb:` links between guides, #363; the hub-site action, #367 to #369; versions, the Unreleased
banner and search across guides in `reader.js`, #365; the kit's thin accent selection in diagrams, #371) was released
with its text, so it went in plainly, with its known limits (a wikilink's `#heading`, malachite#385; Open in browser
on an export, paperboat-ui#347) where an author meets them. Malachite's 0.5.1 (Files in contents order, its fixes,
the renames both ways and the drag, malachite#384; inline code and a code block, #394; a shape's text over several
lines, #395; a version after two idle minutes, the rapid edits grouped and what a version would change, #399 and
#401; the margin presets in the app, in the reader and in an export, #400; the link actions and the renames that
rewrite the links, #402; the kit's diff viewer and action menu, paperboat-ui#349 and #352) was released with its text,
so it went in plainly. Malachite's 0.6.0 and 0.6.1 (a Paperboat with no package command said in its own toast, malachite#386 and #387; test fixes and docs markers, #408) were released with their text, so it went in plainly. Since 0.6.2 the page is the owner's product page (the design hub's Product pages/Malachite.md): it names no version, release or issue, and what isn't shipped is in its `[[coming]]` list. Simplicial's Make a package from these… (simplicial#337, #339 and #342) is in
its v0.3.0, its first release after v0.2.0 (there was no 0.2.1), and shows plainly; a `.pss`'s needs were in 0.2.0.

A C++ station's module built in Paperboat's build image (`paperboat module build`, paperboat#300 and #381), so a
host needs podman or docker and no CMake or compiler, is in paperboat v0.4.0: `/download/` says so plainly, and its
gate (`0.3.2`) is gone. Simplicial's pack building the module (simplicial#348) is in its v0.3.0 and shows plainly; the
text about rebuilding with `scripts/build_station_module.sh` and its `simplicial 0.2.1` gates are gone. Articula's export building it (articula#200, #243), on
Articula's page and in Malachite's connect steps, is in Articula v0.2.0 and shows plainly. Articula v0.4.0 has no FMU path (articula#291) and converts an
old FMU-path `.pst` with `articula export --from-pst` (articula#295), released with its text, so it went in plainly. Simplicial
refusing a station that runs an FMU in check, pack and start, naming that command (simplicial#401), is in its v0.4.1 (v0.4.0
was tagged, never published), with Screenshot and annotate, F1, the bar's icons only and faster runs: plainly, no
simplicial gate. Its Board loading the faces of toolkits a module takes from the build image (simplicial#413) needs
`paperboat module build` to place them (paperboat#452), which is in paperboat v0.6.0: that text shows plainly, saying
it needs Paperboat 0.6.0, over the toolkit-station shot taken at 0.6.0, and its `0.6.0` gate and the installed-toolkit
text before it are gone. Paperboat 0.6.0's own changes (Node.js for the apps that need it, where each app came from,
app update installing again the add-ons an app hosts, an index entry's prebuilt plugin, app check) went on
`/download/` plainly, with their known limits (paperboat#537, #538) where a user meets them. Paperboat 0.7.0's `.pbr` file type (`views` in `apps.toml`, the Launcher opening a results file in the app that wrote it, paperboat#536) is on
`/download/` plainly, with the Launcher shots retaken at 0.7.0.
The station host that runs a C++ station from its module (`paperboat-station`, paperboat#301, W4) is in paperboat v0.5.0,
with the optional toolkits in the build image (paperboat#392), and Simplicial v0.3.0 starts stations with it and needs
Paperboat 0.5.0: `/download/` and Simplicial's page say so plainly. A station that needs a toolkit the image lacks, or one an
Articula older than 0.4.0 made on its FMU path, still runs natively on the host's CMake.

## Release branches: docs fixes after a release

A docs fix for a released version reaches that version's pages through the repository's `release` branch. Every
repository with docs on the site (julix, malachite, articula, simplicial, paperboat) keeps one.

- **What the build does.** `build.py` names a repository's `release` branch for the newest `v*` tag it contains and
  builds it in that tag's place: `release` from `v0.3.0` plus fixes is "v0.3.0" in the version switcher, at
  `/<site>/v0.3.0/` (and `/docs/<app>/0.3.0/` on the docs design), listed once, never as "release". The newest
  release is each site's default (`/<site>/`), so the default shows the fixes. A `release` branch the newest tag isn't
  in yet (not moved at a release) stays its own tag's version, and the newest tag is the default; one with no tag in
  it is listed first, as "release".
- **At each release,** move `release` to the new tag, in each repository that released:
  `git push --force origin v0.4.0:refs/heads/release`. Fixes made on `release` for the older version are then left
  behind: they are on `main` too (next point), so the new tag has them.
- **A docs fix for the released version** is a PR against `release`, and lands on `main` too (the same commits,
  cherry-picked, or the same PR's change on `main`). Only docs that describe what that release does go on
  `release`: never docs for unreleased features (they stay on `main`, at `/docs/<app>/next/` for an app on the
  design), and never code.
- **Going live.** The nightly run rebuilds the site; to publish at once, run the pages workflow
  (`gh workflow run pages.yml -R paperboatlab/paperboatlab.github.io --ref dev`).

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
