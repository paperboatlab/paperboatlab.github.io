> [!NOTE]
> Versions before 1.0.0 are pre-release software and may change.

# Paperboat website

This repository builds [paperboatlab.org](https://paperboatlab.org/), including the Explore pages, downloads and [documentation](https://paperboatlab.org/docs/).

## Preview locally

Run `./site.sh` and open [localhost:8000](http://localhost:8000/). The first build downloads the source repositories into `work/` and writes the site to `_site/`.

Install Git, Python 3.12, Node.js 22.18+, CMake, Ninja and a C++20 compiler. The OpenCV toolkit also needs OpenCV development headers. The script installs Sphinx and Shibuya if needed.

## Where to edit

| Page | Source |
| --- | --- |
| Homepage | [landing.html](landing.html) and [home/](home/) |
| Explore | [pages/app.html](pages/app.html), `pages/<app>.toml` and paired light and dark screenshots in `pages/<app>/` |
| Downloads | [pages/download.html](pages/download.html) and [pages/download-shell.html](pages/download-shell.html) |
| Documentation | [hub.html](hub.html) for the index and each project’s `docs/` folder for its guide |
| Documentation notice | [docs-notice.html](docs-notice.html), added to every page under `/docs/`. Delete the file to take it off |

[build.py](build.py) exports guides with Malachite and builds toolkit references with Sphinx.

## Versions kept

The site keeps the five newest releases of each guide (`/docs/`) and each optional toolkit (`/toolkits/`), and what is built from `main`: `KEPT_RELEASES` in [build.py](build.py). An address of an older release, which installed apps still open, leads to the same help topic or page of the newest (`404.html`).

The toolkits built into Simplicial have no pages of their own: their blocks are in Simplicial’s guide, and `404.html` sends their old addresses under `/toolkits/` there.

When a guide’s page moves, add its old and new address to [moved-pages.toml](moved-pages.toml): released apps and installers keep opening the old one, and `404.html` sends the reader on. It also works the other way round: while a guide still has its old page, a link to the new address leads there. `build.py --check-links _site` fails on a new address that isn’t there.

On our own pages, link to a guide’s page with `{{julix_docs}}guides/….html`, never with a version.

## Release branches

The site builds each project’s `release` branch in place of its latest tag on that branch. Apply guide corrections there and on the development branch.

## Check and publish

Run `python3 -m unittest test_build.py` in the environment with Sphinx and Shibuya. Check both themes on desktop and mobile.

Pull requests and pushes to `dev` run checks. The [Pages workflow](https://github.com/paperboatlab/paperboatlab.github.io/actions/workflows/pages.yml) publishes nightly and on release events. To publish immediately, run it manually from `dev`.

[GPL-3.0 license](LICENSE)
