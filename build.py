#!/usr/bin/env python3
"""Build the org's site: the guides (each app's docs and the platform's) and the toolkits' docs, under one domain.

    python3 build.py --work WORK --fetch                 # clone/fetch what the manifests name
    python3 build.py --work WORK --out OUT --engine paperboat-catalog [--previous PREV]

site.sh runs both, with the catalog tool built in between, and serves the result: the pipeline runs it too.

WORK holds a Simplicial checkout (WORK/simplicial: the engine, for the catalog tool); every other
repository is cloned next to it (the toolkits from paperboat-index, the apps from paperboat's apps.toml), so this
repository keeps no list of its own. Versions for every repository are tracked directly from git refs
(`v*` release tags, and `dev`; a `release` branch stands in for the newest tag it contains, so a docs fix made
after a release reaches that release's pages).

Each app's docs, and the platform's, are a Malachite hub (docs/.paperboat/ holds its hub.toml and reader.toml; the tags
from before Malachite 0.14.0 keep it as docs/.malachite/): main and every release whose tag carries the hub are exported
by Malachite reader's site export (`malachite hub site`, the release MALACHITE names) into OUT/docs/<app>/<version>/
(next for main; build_hub), and /docs/<app>/ leads to the newest release's, else next's, Getting started. A version from
before the hub isn't published.

Every HTML page under /docs/ (the exports, the Launcher's help redirects, the index) carries the notice of docs-notice.html,
added last (docs_notice); the toolkits' docs, outside /docs/, don't.

Each optional toolkit's docs (rst) are built by Sphinx with docs/site/build.py, its theme in docs/_static, into
OUT/toolkits/<name>/<version>/, and its default version (the newest release, from the `release` branch when it holds
it, > dev) at OUT/toolkits/<name>/ too. The toolkits built into Simplicial have none: their blocks' pages are in
Simplicial's guide (reference/blocks/<toolkit>/<block>.html), where their old addresses lead (not_found_page).

Of each guide and each toolkit, main and the newest KEPT_RELEASES releases are published.
"""

import argparse
import datetime
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE / "docs"   # the toolkits' docs builder (site/) and its theme (_static/); tokens.css from docs/gen_tokens.py
ORG = "https://github.com/paperboatlab/"
SITE_ORG_URL = "https://paperboatlab.org/"
SEMVER_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
LOCAL: Path | None = None   # --local: use the checkouts here, their HEAD as dev, instead of clones
DEV_ONLY = False            # --dev-only: skip the release branch and tags
# The Malachite release that exports the docs hubs: a bump is this line. The apps' CI pins its own (Malachite's hub-site
# action). --fetch downloads its tarball into WORK/malachite-release/; --malachite takes another.
MALACHITE = "v0.19.0"
MALACHITE_URL = "https://github.com/paperboatlab/malachite/releases/download/{tag}/malachite-{version}.tar.gz"
# A docs hub's settings folder (its hub.toml and reader.toml): Malachite 0.14.0 and later read .paperboat/ only, and the
# tags from before it keep .malachite/ for ever. guide() renames that one in the extracted copy of a version, never in
# a repository.
HUB_FOLDER = ".paperboat"
OLD_HUB_FOLDER = ".malachite"
# The newest releases of each guide and of each toolkit's docs the site keeps, beside main's. An address of an older one
# leads to the same help topic or page of the newest (not_found_page). Every copy counts towards GitHub Pages' limit of
# 1 GB for a site.
KEPT_RELEASES = 5


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout.strip()


def git_ok(repo: Path, *args: str) -> bool:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).returncode == 0


def parse_semver(tag: str) -> tuple[int, int, int, int, tuple] | None:
    """Parse a `vX.Y.Z[-pre]` tag into a sortable key (stable sorts higher than prerelease)."""
    m = SEMVER_RE.match(tag)
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4)
    if not pre:
        return (major, minor, patch, 1, ())
    parts = tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split("."))
    return (major, minor, patch, 0, parts)


RELEASE_API = "https://api.github.com/repos/paperboatlab/{repo}/releases/latest"
GATE_VALUE = r"(?:[a-z][a-z0-9-]* )?v?[0-9][0-9A-Za-z.-]*"   # "0.2.9" (paperboat's) or "julix 0.1.8" (an app's own)
GATE_RE = re.compile(rf"<!-- (since|until) ({GATE_VALUE}) -->(.*?)<!-- /\1 -->", re.S)


def latest_release(repo: str = "paperboat") -> str | None:
    """A repository's newest release tag (its releases/latest), which release-gated content is shown for.
    <REPO>_RELEASE pretends one (PAPERBOAT_RELEASE, JULIX_RELEASE: a tag, or "" for none); GITHUB_TOKEN, when set,
    lifts the API's rate limit. None when it can't be read: the site then shows what it showed before that release."""
    env = repo.upper().replace("-", "_") + "_RELEASE"
    if env in os.environ:
        return os.environ[env] or None
    req = urllib.request.Request(RELEASE_API.format(repo=repo), headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)["tag_name"]
    except Exception as e:  # offline, rate-limited, no release: the content from before
        print(f"::warning title={repo} release::{e}: its release-gated content shows as before any release", file=sys.stderr)
        return None


def platform_release() -> str | None:
    """paperboat's newest release tag (latest_release)."""
    return latest_release("paperboat")


def gate_target(value) -> tuple[str, tuple]:
    """A `since`/`until` value as (repository, version): "0.2.9" is paperboat's, "julix 0.1.8" Julix's own."""
    repo, _, version = str(value).rpartition(" ")
    need = parse_semver("v" + version.removeprefix("v"))
    if not need or (repo and not re.fullmatch(r"[a-z][a-z0-9-]*", repo)):
        raise ValueError(f"{value!r} is not a version (\"0.2.9\" or \"julix 0.1.8\")")
    return repo or "paperboat", need


def gated_repos() -> set[str]:
    """Every repository whose release some page waits for (always paperboat): the releases the build reads."""
    found = {"paperboat"}
    def walk(v):
        if isinstance(v, dict):
            found.update(gate_target(v[k])[0] for k in ("since", "until") if k in v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    for toml in PAGES.glob("*.toml"):
        walk(tomllib.loads(toml.read_text()))
    found.update(gate_target(m.group(2))[0] for m in GATE_RE.finditer((PAGES / "download.html").read_text()))
    return found


def released(item: dict, releases) -> bool:
    """Whether a page item is shown for these releases: `since = "0.3.0"` from paperboat's 0.3.0 on, `until = "0.3.0"`
    before it (the text it replaces); `since = "julix 0.1.8"` from Julix's own 0.1.8 on. `releases` maps a repository
    to its latest tag (a bare tag is paperboat's). A release not known: `until` items only."""
    if not isinstance(releases, dict):
        releases = {"paperboat": releases}
    def at(key: str) -> bool:
        repo, need = gate_target(item[key])
        tag = releases.get(repo)
        have = tag and parse_semver("v" + tag.removeprefix("v"))
        return bool(have) and have >= need
    return (not item.get("since") or at("since")) and (not item.get("until") or not at("until"))


def gate(value, release):
    """A page's content with the tables in its lists that this release doesn't have left out (`since`, `until`)."""
    if isinstance(value, dict):
        return {k: gate(v, release) for k, v in value.items()}
    if isinstance(value, list):
        return [gate(v, release) for v in value if not isinstance(v, dict) or released(v, release)]
    return value


def gate_html(text: str, release) -> str:
    """`<!-- since 0.3.0 -->…<!-- /since -->` and `<!-- until 0.3.0 -->…<!-- /until -->` in a page's HTML."""
    return GATE_RE.sub(lambda m: m.group(3) if released({m.group(1): m.group(2)}, release) else "", text)


def checkout(work: Path, name: str, url: str, fetch: bool = False) -> Path:
    path = work / name
    if LOCAL and (LOCAL / Path(url).stem / ".git").exists():
        return LOCAL / Path(url).stem
    if not path.exists():
        # We archive historical tags too. Fetch their files up front so git archive can run offline.
        subprocess.run(["git", "clone", "-q", url, str(path)], check=True)
    elif fetch and git_ok(path, "remote", "get-url", "origin"):
        subprocess.run(
            ["git", "-C", str(path), "fetch", "-q", "--tags", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*"],
            check=False,
        )
    return path


def registry_ref(repo: Path, path: str) -> str | None:
    """The ref a registry is read at: origin's default branch (a local checkout's HEAD), where `path` is."""
    refs = ("HEAD",) if repo.parent == LOCAL else ("refs/remotes/origin/HEAD", "HEAD")
    return next((ref for ref in refs if git_ok(repo, "cat-file", "-e", f"{ref}:{path}")), None)


def index_toolkits(index: Path) -> dict[str, dict]:
    """The optional toolkits, from paperboat's package index: each package with a toolkit add-on, as its newest version
    says it (base is no package: Simplicial's own engine/toolkit/src, built in)."""
    ref = registry_ref(index, "packages")
    if not ref:
        return {}
    newest: dict[str, tuple] = {}
    for f in git(index, "ls-tree", "-r", "--name-only", ref, "packages").splitlines():
        parts = f.split("/")  # packages/<name>/<version>.toml, or packages/<name>/<version>/paperboat-package.toml
        if not (len(parts) == 3 and f.endswith(".toml") or len(parts) == 4 and parts[3] == "paperboat-package.toml"):
            continue
        entry = tomllib.loads(git(index, "show", f"{ref}:{f}"))
        package, key = entry["package"], parse_semver("v" + entry["package"]["version"])
        source = next((a["source"] for a in entry.get("addon", []) if a.get("kind") == "toolkit"), None)
        if source is None or key is None or (package["name"] in newest and key <= newest[package["name"]][0]):
            continue
        newest[package["name"]] = key, {
            "repo": package.get("repo") or source["git"],
            "description": package.get("description", ""),
            "needs": list(entry.get("dependencies", {})),
        }
    return {name: newest[name][1] for name in sorted(newest)}


def resolve_branch_ref(repo: Path, branch: str) -> str | None:
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        if git_ok(repo, "rev-parse", "--verify", "--quiet", ref):
            return ref
    return None


def discover_versions(repo: Path, *, include_prereleases: bool = False, max_tags: int = 0) -> list[dict]:
    """Discover tracked git versions for `repo`: its `v*` tags, newest first, then `dev`.

    A `release` branch (the newest release with the docs fixes made since: README, "Release branches") is that
    release's version: it is named for the newest `v*` tag it contains and stands in that tag's place, so the
    switcher lists each version once and the tag's pages carry the fixes. A `release` branch with no tag in it is
    listed first, as "release". `max_tags` keeps the newest that many tags (0: all), and the release branch's always."""
    versions: list[dict] = []
    seen_versions: set[str] = set()

    raw_tags = [] if DEV_ONLY else git(repo, "tag", "-l", "v*").splitlines()
    parsed = [(parse_semver(t), t) for t in raw_tags]
    valid_tags = [(key, tag) for key, tag in parsed if key is not None]
    valid_tags.sort(key=lambda item: item[0], reverse=True)

    stable_tags = [(key, tag) for key, tag in valid_tags if key[3] == 1]
    pre_tags = [(key, tag) for key, tag in valid_tags if key[3] == 0]

    selected_tags = valid_tags if include_prereleases else (stable_tags or pre_tags[:1])
    if max_tags > 0:
        selected_tags = selected_tags[:max_tags]

    release_ref = None if DEV_ONLY else resolve_branch_ref(repo, "release")
    release_tag = None
    if release_ref:
        merged = [(parse_semver(t), t) for t in git(repo, "tag", "-l", "v*", "--merged", release_ref).splitlines()]
        merged = sorted(((k, t) for k, t in merged if k is not None), reverse=True)
        release_tag = next((t for k, t in merged if k[3] == 1), None) or (merged[0][1] if merged else None)
        if release_tag:
            selected_tags = sorted({*selected_tags, (parse_semver(release_tag), release_tag)}, reverse=True)
        else:
            versions.append({
                "version": "release",
                "ref": release_ref,
                "commit": git(repo, "rev-parse", "--short", release_ref),
                "channel": "release",
                "immutable": False,
            })
            seen_versions.add("release")

    for _, tag in selected_tags:
        if tag in seen_versions:
            continue
        ref = release_ref if tag == release_tag else f"refs/tags/{tag}"
        versions.append({
            "version": tag,
            "ref": ref,
            "commit": git(repo, "rev-parse", "--short", ref),
            "channel": "release",
            "immutable": tag != release_tag,
            "tag": tag,
        })
        seen_versions.add(tag)

    local = LOCAL is not None and repo.parent == LOCAL
    dev_ref = "HEAD" if local else resolve_branch_ref(repo, "dev") or resolve_branch_ref(repo, "main") or "HEAD"
    if "dev" not in seen_versions and git_ok(repo, "rev-parse", "--verify", "--quiet", dev_ref):
        commit = git(repo, "rev-parse", "--short", dev_ref)
        versions.append({
            "version": "dev",
            "ref": dev_ref,
            "commit": commit,
            "channel": "dev",
            "immutable": False,
        })

    return versions


def default_version(versions: list[dict]) -> dict | None:
    """Default version for `/<site>/`: the newest release (the `release` branch when it holds it, else its tag) >
    `dev`."""
    for v in versions:
        if v["channel"] == "release":
            return v
    return versions[0] if versions else None


def materialize_ref(repo: Path, ref: str, dest: Path) -> Path:
    """Export `ref` from `repo` into `dest` via `git archive` (safe across concurrent/dirty checkouts)."""
    commit = git(repo, "rev-parse", ref)   # not the ref's name: a branch or HEAD moves between runs
    if (dest / ".pb-ref").exists() and (dest / ".pb-ref").read_text().strip() == commit:
        return dest
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref], capture_output=True, check=True)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tf:
        tf.extractall(dest, filter="data")
    (dest / ".pb-ref").write_text(commit)
    return dest


def safe_dir_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)


def sites(
    work: Path,
    *,
    fetch: bool = False,
    include_prereleases: bool = False,
    max_tags: int = KEPT_RELEASES,
) -> list[dict]:
    """Every site and its git-tracked versions, from paperboat's package index (toolkits) and apps.toml."""
    trees_root = work / ".trees"

    # Simplicial's dev, which site.sh builds the catalog tool from (WORK/.trees/simplicial/dev).
    simplicial = checkout(work, "simplicial", ORG + "simplicial", fetch=fetch)
    for v in discover_versions(simplicial, max_tags=1):
        if v["channel"] == "dev":
            materialize_ref(simplicial, v["ref"], trees_root / "simplicial/dev")

    # The apps from the platform's registry (paperboatlab/paperboat), the toolkits from its package index.
    # ponytail: read at origin/HEAD only, not per platform version; version it when the platform tags releases.
    platform = checkout(work, "platform", ORG + "paperboat", fetch=fetch)

    def registry(name: str, key: str) -> list[dict]:
        ref = registry_ref(platform, name)
        return tomllib.loads(git(platform, "show", f"{ref}:{name}")).get(key, []) if ref else []

    app_defs = {a["name"]: {**a, "kind": "app"} for a in registry("apps.toml", "apps")}
    toolkit_defs = index_toolkits(checkout(work, "paperboat-index", ORG + "paperboat-index", fetch=fetch))

    out: list[dict] = []

    # Optional toolkits (each tracks its own git refs)
    for name, t in toolkit_defs.items():
        repo = checkout(work, f"toolkit-{name}", t["repo"], fetch=fetch)
        t_versions = discover_versions(repo, include_prereleases=include_prereleases, max_tags=max_tags)
        ver_entries = []
        for v in t_versions:
            tree = materialize_ref(repo, v["ref"], trees_root / f"toolkit-{name}" / safe_dir_name(v["version"]))
            folder = tree / "engine/toolkit" / name
            docs = folder / "docs"
            ver_entries.append({
                **v,
                "tree": tree,
                "src": docs if (docs / "index.rst").exists() else None,
                "package": name,
                "blocks": folder / "src" / name,
            })
        out.append({
            "site": f"toolkits/{name}",
            "title": name,
            "kind": "toolkit",
            "repo": t["repo"].removesuffix(".git"),
            "description": t.get("description", ""),
            "requires": t.get("needs", []),
            "versions": ver_entries,
        })

    # The guides: each app's docs and the platform's (paperboatlab/paperboat docs/), each version whose docs/ is a
    # Malachite hub (hub_versions); a version from before the hub isn't extracted, as nothing of it is published.
    def guide(name: str, repo: Path, entry: dict) -> dict:
        ver_entries = []
        for v in discover_versions(repo, include_prereleases=include_prereleases, max_tags=max_tags):
            if any(git_ok(repo, "cat-file", "-e", f"{v['ref']}:docs/{folder}/hub.toml") for folder in (HUB_FOLDER, OLD_HUB_FOLDER)):
                tree = materialize_ref(repo, v["ref"], trees_root / name / safe_dir_name(v["version"]))
                rename_old_hub_folder(tree / "docs")
                v = {**v, "tree": tree, **({"hub": tree / "docs"} if is_hub(tree / "docs") else {})}
            ver_entries.append(v)
        return {**entry, "versions": ver_entries}

    for name, a in app_defs.items():
        out.append(guide(name, checkout(work, name, a["repo"], fetch=fetch), {
            "site": f"apps/{name}",
            "title": a.get("label") or name,
            "kind": "app",
            "repo": a["repo"].removesuffix(".git"),
            "description": a.get("description", ""),
            "port": a.get("port"),
        }))
    out.append(guide("platform", platform, {
        "site": "paperboat",
        "title": "Paperboat",
        "kind": "platform",
        "repo": ORG + "paperboat",
        "description": "The platform: the Launcher, the paperboat CLI and paperboatd. Its user and technical manuals.",
    }))

    return out


def is_hub(docs: Path) -> bool:
    """Whether a docs folder is a Malachite hub (its .paperboat/ or .malachite/ has a hub.toml), read in Malachite
    reader: its version is exported by `malachite hub site` (build_hub)."""
    return any((docs / folder / "hub.toml").is_file() for folder in (HUB_FOLDER, OLD_HUB_FOLDER))


def rename_old_hub_folder(docs: Path) -> None:
    """A version's extracted docs folder with its hub's settings where Malachite reads them: a version from before
    Malachite 0.14.0 has them in .malachite/, which is renamed .paperboat/ here, in the copy of the version this build
    made (materialize_ref), as the repository keeps its own."""
    old = docs / OLD_HUB_FOLDER
    if old.is_dir() and not (docs / HUB_FOLDER).exists():
        old.rename(docs / HUB_FOLDER)


def malachite_bin(work: Path, given: Path | None = None, fetch: bool = False) -> Path | None:
    """The `malachite` that exports the hubs: --malachite (its bin/malachite, or a built checkout or unpacked release
    folder), else MALACHITE's release tarball in WORK/malachite-release/<tag>/ (WORK/malachite is the app's clone),
    downloaded by --fetch. None when there is none."""
    if given:
        given = given.expanduser().resolve()
        return given if given.is_file() else given / "bin/malachite"
    version = MALACHITE.removeprefix("v")
    home = work / "malachite-release" / MALACHITE
    exe = home / f"malachite-{version}/bin/malachite"
    if fetch and not exe.exists():
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True)
        with urllib.request.urlopen(MALACHITE_URL.format(tag=MALACHITE, version=version), timeout=120) as r:
            with tarfile.open(fileobj=io.BytesIO(r.read()), mode="r:gz") as tf:
                tf.extractall(home, filter="data")
    return exe if exe.exists() else None


def own_builder(ver_entry: dict) -> Path | None:
    """The builder a version shipped with, if it can build a versioned site."""
    tree = ver_entry.get("tree")
    cand = tree / "docs/site/build.py" if tree else None
    return cand if cand and cand.exists() and "--versions-json" in cand.read_text() else None


def theme_stamp(builder: Path) -> str:
    """A fingerprint of the current builder and its theme (docs/site and docs/_static): a cached tag
    build is reused only when it was made with the same one, so a theme change reaches every version."""
    h = hashlib.sha256()
    for root in (builder.parent, builder.parent.parent / "_static"):
        for f in sorted(root.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                h.update(str(f.relative_to(root)).encode()); h.update(f.read_bytes())
    return h.hexdigest()[:16]


def build_version(site: dict, ver: dict, out: Path, builder: Path, *args, env: dict | None = None) -> tuple[bool, str]:
    """A toolkit's version, built with the current builder, so every toolkit's docs wear one theme (the content stays
    the version's own). A version the current builder cannot build falls back to the builder it shipped with."""
    ok, log = build_site(site, ver, out, builder, *args, env=env)
    own = own_builder(ver)
    if not ok and own and own.resolve() != builder.resolve():
        shutil.rmtree(out, ignore_errors=True)
        ok, log = build_site(site, ver, out, own, *args, env=env)
    return ok, log


def build_site(
    site: dict,
    ver: dict,
    out: Path,
    builder: Path,
    engine: str,
    url: str,
    versions_json: str,
    env: dict | None = None,
) -> tuple[bool, str]:
    cmd = [
        sys.executable, str(builder), str(ver["src"]), str(out),
        "--name", site["site"],
        "--title", site["title"],
        "--repo", site["repo"],
        "--version", ver["version"],
        "--url", url,
        "--versions-json", versions_json,
    ]
    if ver.get("package"):
        cmd += ["--engine", engine, "--package", ver["package"], "--blocks", str(ver["blocks"])]
    # PB_ORG_URL, PB_DOCS_NAV, PB_SEARCH_INDEX: main() sets them for every site; env: this build's own
    res = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **(env or {})})
    return res.returncode == 0, (res.stdout + res.stderr)[-4000:]


def pick_engine(version: str, default_engine: str, engines_dir: Path | None) -> str:
    if engines_dir:
        cand = engines_dir / safe_dir_name(version) / "paperboat-catalog"
        if cand.exists():
            return str(cand)
    return default_engine


HREF = re.compile(r'<meta http-equiv="refresh" content="0; url=([^"]+)"')


def launcher_help(src: Path, built: Path, out: Path, url: str, name: str) -> int:
    """The Launcher's F1 and Learn more open /docs/launcher/<version>/help/<id>.html: the Launcher has no guide of its
    own, so each of its help ids (the platform's hub `src`, export/launcher/help-ids.json) leads where the Paperboat
    docs' export at `built` (served at `url`) sends its help/<id>.html. /docs/launcher/<version>/ leads to the
    Paperboat docs. Returns the number of help pages written."""
    path = src / "export/launcher/help-ids.json"
    if not path.exists():
        return 0
    root = out / "docs/launcher" / name
    (root / "help").mkdir(parents=True, exist_ok=True)
    n = 0
    for entry in json.loads(path.read_text()).get("ids", []):
        page = built / "help" / f"{entry['id']}.html"
        if not page.exists():
            continue
        m = HREF.search(page.read_text())
        href = html.unescape(m.group(1)) if m else ""
        target = href if href.startswith("http") else url + href.removeprefix("../")
        (root / "help" / f"{entry['id']}.html").write_text(redirect_page(target, entry.get("title") or entry["id"]))
        n += 1
    (root / "index.html").write_text(redirect_page(url, "Paperboat docs"))
    return n


def release_name(version: str) -> str:
    """A release tag as the apps name the version (/docs/<app>/0.4.0/, what F1 opens): v0.4.0 is 0.4.0."""
    return version.removeprefix("v")


DOCS_NAV = (("paperboat", "Paperboat"), ("malachite", "Malachite"), ("julix", "Julix"), ("articula", "Articula"),
            ("simplicial", "Simplicial"), ("develop", "Develop"))


def docs_nav(all_sites: list[dict], org_url: str) -> list[dict]:
    """The toolkits' docs' top bar (docs-design §2): the platform and each app, each to its guide at /docs/<key>/.
    One with no hub yet is left out, never linked to an empty page."""
    by_key = {guide_key(s): s for s in all_sites if s["kind"] in ("app", "platform")}
    return [{"key": key, "title": title, "url": f"{org_url}docs/{key}/"}
            for key, title in DOCS_NAV if key in by_key and any(hub_versions(by_key[key]["versions"]))]


def search_index(out: Path, all_sites: list[dict], org_url: str) -> dict:
    """One index over the whole site, in two schemas in one file (/_hub/search.json):
    - `schema` and `pages`, the merged search Malachite reader's search reads (`malachite hub site --search`,
      malachite-reader-search/1): each guide's pages (from its hubs' reader/search.json: next and the newest release),
      and each toolkit's (its default version's help.json, its sections gathered by page), with `guide`, `version`, `url`;
    - `items`, for the toolkits' docs' top bar search (docs/_static/pbsearch.js): the same pages, one item per page
      of a guide and per section of a toolkit."""
    items, pages = [], []
    for s in all_sites:
        key = guide_key(s)
        if s["kind"] == "toolkit":
            if not s.get("help") or not (out / s["help"]).exists():
                continue
            by_page: dict[str, dict] = {}
            for i in json.loads((out / s["help"]).read_text())["items"]:
                items.append({"title": i["title"], "page": i["page"], "url": i["url"], "summary": i["summary"], "site": s["title"]})
                page = i.get("id", i["url"]).split("#")[0]
                entry = by_page.setdefault(page, {"page": page, "title": i["page"], "headings": [], "text": "", "url": i["url"].split("#")[0],
                                                  "guide": key, "version": release_name(s.get("version", ""))})
                if "#" in i.get("id", ""):
                    entry["headings"].append(i["title"])
                entry["text"] = (entry["text"] + " " + i["summary"]).strip()
            pages += by_page.values()
            continue
        hubs = [d for d in s.get("docs", []) if d.get("search") and (out / d["search"]).exists()]
        for d in [d for d in hubs if d["version"] == "next"] + [d for d in hubs if d["version"] != "next"][:1]:
            for pg in json.loads((out / d["search"]).read_text()).get("pages", []):
                url = f"{org_url}{d['url']}{pg['url']}"
                pages.append({**pg, "url": url, "guide": key, "version": d["version"]})
                items.append({"title": pg["title"], "page": pg["title"], "url": url, "summary": pg.get("text", "")[:200],
                              "site": f"{s['title']} · {d['version']}" if d["version"] == "next" else s["title"]})
    return {"items": items, "schema": "malachite-reader-search/1", "pages": pages}


LINK_ATTR = re.compile(r'\s(?:href|src)="([^"]*)"')
ID_ATTR = re.compile(r'\s(?:id|name)="([^"]*)"')
BASE_TAG = re.compile(r'<base href="([^"]*)"')
HUB_XREF_NOTE = " (a hub's pb: link into another guide: a page still to be written)"
NEWEST_NOTE = "not in this release, but in the newest, where 404.html leads"
NEXT_NOTE = "not in this release, but in next, where 404.html leads"
OLD_NOTE = "not there yet, but under its old address, where 404.html leads"


def site_entries(out: Path) -> list[dict]:
    """The built site's sites.json."""
    return json.loads((out / "sites.json").read_text()) if (out / "sites.json").exists() else []


def hub_roots(out: Path) -> tuple[str, ...]:
    """The folders of the site a hub's export fills (/docs/<app>/<version>/), from sites.json."""
    return tuple(d["url"] for e in site_entries(out) for d in e.get("docs", []))


def default_docs(out: Path) -> dict[str, str]:
    """Each guide's default version, its newest release when it has one, from sites.json: {"docs/julix": "0.12.0"}."""
    return {d["url"].rsplit("/", 2)[0]: e["version"] for e in site_entries(out) if e.get("version") for d in e.get("docs", [])}


def hub_xref(page: str, link: str, org_url: str, roots: tuple[str, ...]) -> bool:
    """A link from a hub's export into another guide (a pb: link, which the export writes as a plain link to the page
    on the site): never fails, as it may name a page still to be written."""
    root = next((r for r in roots if page.startswith(r)), None)
    if not root or not link.startswith(org_url):
        return False
    guide = "/".join(root.split("/")[:2]) + "/"   # docs/julix/
    return not link[len(org_url):].startswith(guide)


def led_on(out: Path, path: str, newest: dict[str, str]) -> tuple[Path, str] | None:
    """The page that 404.html opens for `path` (docs/<guide>/<release>/…), a page this release lacks: the one of the
    guide's newest release (`newest`: default_docs), else of its next, with the note that says which. None for a page of
    next itself: 404.html leads a reader from there to the newest release too, but next has then lost the page."""
    m = re.fullmatch(r"(docs/[^/]+)/([^/]+)/(.+\.html)", path)   # a page: nothing leads to a missing picture
    if not m or m[2] == "next" or not (out / m[1] / m[2]).is_dir():
        return None
    for version, note in ((newest.get(m[1]), NEWEST_NOTE), ("next", NEXT_NOTE)):
        if version and (page := out / m[1] / version / m[3]).is_file():
            return page, note
    return None


def under_old_address(out: Path, path: str, newest: dict[str, str]) -> bool:
    """Whether 404.html finds `path` (docs/<guide>/<version>/…), a new address that none of the version, the newest
    release and next has yet, under an old address (MOVED_PAGES) in one of them. A link into next: only in next."""
    m = re.fullmatch(r"docs/([^/]+)/([^/]+)/(.+)\.html", path)
    if not m or not (out / "docs" / m[1] / m[2]).is_dir():
        return False
    pages = tomllib.loads(MOVED_PAGES.read_text()).get(m[1], {})
    old = {a.partition("#")[0] for a, to in pages.items() if m[3] in (new.partition("#")[0] for new in moved_to(to))}
    versions = ["next"] if m[2] == "next" else [m[2], newest.get(f"docs/{m[1]}"), "next"]
    return any((out / "docs" / m[1] / v / f"{page}.html").is_file() for v in versions if v for page in old)


def check_links(out: Path, org_url: str) -> list[tuple[str, str, str]]:
    """Every link from one built page to another in the site, with its #anchor: (page, link, what is wrong).
    Links leaving the site aren't followed. One to a page that a guide's release lacks and its newest release has is
    listed with NEWEST_NOTE, else one that its next has with NEXT_NOTE, and one to a page that a guide has only under its
    old address with OLD_NOTE: 404.html leads the reader there."""
    out = out.resolve()
    roots, newest = hub_roots(out), default_docs(out)
    ids: dict[Path, set[str]] = {}
    def has_id(f: Path, frag: str) -> bool:
        if f not in ids:
            ids[f] = set(ID_ATTR.findall(f.read_text(errors="replace")))
        return frag in ids[f]
    broken = []
    for page in sorted(out.rglob("*.html")):
        text = page.read_text(errors="replace")
        rel_page = page.relative_to(out).as_posix()
        base_tag = BASE_TAG.search(text)
        here = (page.parent / base_tag.group(1)).resolve() if base_tag else page.parent   # <base href> (the hub's)
        for link in set(LINK_ATTR.findall(BASE_TAG.sub("", text))):
            link = html.unescape(link)
            if link.startswith(org_url):
                path, root = link[len(org_url):], out
            elif re.match(r"^[a-z][a-z0-9+.-]*:|^//", link) or not link or link.startswith("#") or "{{" in link:
                continue   # another site, mailto:, javascript:, data:; this page's own anchors are Sphinx's
            elif link.startswith("/"):
                path, root = link[1:], out
            else:
                path, root = link, here
            path, _, frag = path.partition("#")
            path = urllib.request.url2pathname(path.split("?", 1)[0])
            target = (root / path).resolve() if path or root != here else page
            if target.is_dir() or path.endswith("/"):
                target = target / "index.html"
            try:
                target.relative_to(out)
            except ValueError:
                broken.append((rel_page, link, "leads outside the site"))
                continue
            why = ("no such page" if not target.exists() else
                   f"no #{frag} on that page" if frag and target.suffix == ".html" and not has_id(target, urllib.request.url2pathname(frag))
                   else "")
            led = led_on(out, target.relative_to(out).as_posix(), newest) if not target.exists() else None
            if led and (not frag or has_id(led[0], urllib.request.url2pathname(frag))):
                broken.append((rel_page, link, led[1]))
            elif not target.exists() and not led and under_old_address(out, target.relative_to(out).as_posix(), newest):
                broken.append((rel_page, link, OLD_NOTE))
            elif why:
                note = HUB_XREF_NOTE if hub_xref(rel_page, link, org_url, roots) else ""
                broken.append((rel_page, link, why + note))
    return broken


REBRAND_APPS = ("simplicial", "articula", "julix", "malachite")  # their own accent and tile (the rebrand)


def card(s: dict) -> str:
    esc = html.escape
    app = s["site"].removeprefix("apps/")
    app = app if s["site"].startswith("apps/") and app in REBRAND_APPS else ""
    home = f"docs/{guide_key(s)}/" if s["kind"] in ("app", "platform") else f"{s['site']}/"   # a guide's: /docs/<app>/
    href = home if s.get("status") in ("ok", "stale") else s["repo"]
    status = {
        "ok": "",
        "stale": '<span class="warn">build failed · last good shown</span>',
        "failed": '<span class="fail">build failed</span>',
    }.get(s.get("status", ""), "<span>README</span>")
    meta: list[str] = []
    if s.get("version"):
        meta.append(f"<b>{esc(s['version'])}</b>")
    if s.get("commit"):
        meta.append(f"<b>{esc(s['commit'])}</b>")
    if s.get("blocks_count"):
        meta.append(f"<b>{s['blocks_count']}</b> blocks")
    for r in s.get("requires", []):
        meta.append(f"needs {esc(r)}")
    if s.get("port"):
        meta.append(f"port {s['port']}")
    built_vers = [v for v in s.get("versions", []) + s.get("docs", []) if v.get("status") in ("ok", "stale")]
    vers_html = ""
    if built_vers:
        pills = "".join(
            f'<a class="vpill{" on" if v["version"] == s.get("version") else ""}" '
            f'data-channel="{esc(v["channel"])}" href="{esc(v["url"])}">{esc(v["version"])}</a>'
            for v in built_vers
        )
        vers_html = f'<div class="vers">{pills}</div>'
    return (
        f'<article class="card" data-channel="{esc(s.get("channel", "dev"))}"{f' data-app="{app}"' if app else ""}>'
        f'<a class="card-main" href="{esc(href)}"><div class="h">'
        f'{f'<img class="ic" src="_hub/tiles/{app}.png" alt="">' if app else ""}'
        f'<span class="n">{esc(s["title"])}</span></div>'
        f'<p>{esc(s.get("description", ""))}</p></a>'
        f'{vers_html}'
        f'<div class="meta">{" ".join(f"<span>{m}</span>" for m in meta)}{status}</div>'
        f'</article>'
    )


PAGES = HERE / "pages"
APPS = ("simplicial", "articula", "julix", "malachite")


def explore_section(section: dict) -> str:
    """All captions occupy one grid cell to keep headings still when a tab changes."""
    esc = html.escape
    title = esc(section["title"])
    controls, captions, pictures = [], [], []
    for tab in section["tab"]:
        active = not captions
        hidden = "" if active else " hidden"
        controls.append(f'<button type="button" aria-pressed="{str(active).lower()}">{esc(tab["name"])}</button>')
        text = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(tab["text"]))
        captions.append(f'<p{hidden}>{text}</p>')
        shot, alt = esc(tab["shot"]), esc(tab["alt"])
        # A cross-app example may show a screenshot from the other app.
        if "/" in shot:
            shot = "/" + shot
        pictures.append(
            f'<button type="button" class="shot" aria-label="Enlarge screenshot — {alt}" aria-haspopup="dialog"{hidden}>'
            f'<img src="{shot}-light.webp" data-dark="{shot}-dark.webp" width="1440" height="900" '
            f'loading="lazy" alt="{alt}"></button>')
    if not captions:
        return ""
    tabs = (f'<div class="choices" role="group" aria-label="{title}">{"".join(controls)}</div>'
            if len(controls) > 1 else "")
    anchor = f' id="{esc(section["id"])}"' if section.get("id") else ""
    return (f'<section class="feature split"{anchor}><div class="words"><h2>{title}</h2>{tabs}'
            f'<div class="explain" aria-live="polite">{"".join(captions)}</div></div>'
            f'<div class="shots">{"".join(pictures)}</div></section>')


def explore_navigation(home: str) -> tuple[str, str]:
    """Reuse the homepage bar and footer on product pages."""
    header = home[home.index('<svg class="defs"'):home.index('</header>') + len('</header>')]
    footer = home[home.index('<footer'):home.index('</footer>') + len('</footer>')]

    def home_links(fragment):
        return fragment.replace('href="#page"', 'href="/"').replace('href="#', 'href="/#')

    return home_links(header), home_links(footer)


def app_page(app: str, release=None) -> str:
    """Render the Explore page with the homepage navigation, app colours and recordings."""
    content = gate(tomllib.loads((PAGES / f"{app}.toml").read_text()), release)
    header, footer = explore_navigation((HERE / "landing.html").read_text())
    fill = {
        "app": app,
        "label": html.escape(content["label"]),
        "line": html.escape(content["line"]),
        "lede": html.escape(content["lede"]),
        "accent": html.escape(content["accent"]),
        "header": header.replace('href="/#apps"', 'href="/#apps" aria-current="page"'),
        "footer": footer,
        "sections": "\n".join(explore_section(s) for s in content["section"]),
        "notice": '<p class="notice">' + html.escape(content["notice"]) + '</p>' if content.get("notice") else "",
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], (PAGES / "app.html").read_text())


def download_page(release=None, docs: str = "/docs/paperboat/next/") -> str:
    """The Launcher uses the homepage montage and its original inline tile."""
    home = (HERE / "landing.html").read_text()
    header, footer = explore_navigation(home)
    start = home.rindex("<svg", 0, home.index('id="pbLauncher-squircle"'))
    end = home.index("</svg", home.index('id="pbLauncher-tile32"'))
    features = tomllib.loads((PAGES / "download.toml").read_text())
    fill = {
        "header": header.replace('href="/download/"', 'href="#get" aria-current="page"'),
        "footer": footer.replace('href="/download/"', 'href="#get"').replace('href="/#horizontal-', 'href="#horizontal-'),
        "tile": home[start:end] + "</svg>",
        "sections": "\n".join(explore_section(s) for s in features["section"]),
        "paperboat_docs": docs,
    }
    shell = (PAGES / "download-shell.html").read_text()
    out = shell.replace("{{content}}", gate_html((PAGES / "download.html").read_text(), release))
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], out)


def block_pages(all_sites: list[dict], out: Path) -> tuple[str, list[str]]:
    """The block pages of Simplicial's guide, for the toolkits built into it: their folder in the newest release that has
    them, else in next, and the toolkits with pages there. ("", []) when neither has them."""
    s = next((s for s in all_sites if s["site"] == "apps/simplicial" and s.get("version")), None)
    for version in (s["version"], "next") if s else ():
        root = f"docs/simplicial/{version}/reference/blocks/"
        if (out / root / "index.html").exists():
            return root, sorted(p.parent.name for p in (out / root).glob("*/index.html"))
    return "", []


def blocks_card(all_sites: list[dict], out: Path) -> str:
    """The docs index's card of the built-in toolkits: it opens the guide's list of blocks, and each toolkit's."""
    root, names = block_pages(all_sites, out)
    if not root:
        return ""
    pills = "".join(f'<a class="vpill" href="{html.escape(root + n)}/index.html">{html.escape(n)}</a>' for n in names)
    return (f'<article class="card"><a class="card-main" href="{html.escape(root)}index.html">'
            f'<div class="h"><span class="n">Built-in blocks</span></div>'
            f'<p>The blocks that come with Simplicial, by toolkit, in its guide.</p></a>'
            f'<div class="vers">{pills}</div></article>')


def hub(all_sites: list[dict], built: str, out: Path) -> str:
    groups = [
        ("Platform", "the Launcher, the CLI and paperboatd", lambda s: s["kind"] == "platform"),
        ("Apps", "paperboat app open <name>", lambda s: s["kind"] == "app"),
        ("Toolkits", "more blocks for Simplicial", lambda s: s["kind"] == "toolkit"),
    ]
    body = ""
    for name, note, pick in groups:
        members = [s for s in all_sites if pick(s)]
        built_in = blocks_card(all_sites, out) if name == "Toolkits" else ""
        if not members and not built_in:
            continue
        body += (
            f'<section><div class="sect-h"><h2>{name}</h2><span>{len(members)} · {html.escape(note)}</span><hr></div>'
            f'<div class="grid">{built_in}{"".join(card(s) for s in members)}</div></section>'
        )
    template = (HERE / "hub.html").read_text()
    return template.replace("{{sections}}", body).replace("{{built}}", built)


def _prev_entry(prev_sites: dict, site_name: str, version: str) -> dict | None:
    site = prev_sites.get(site_name)
    if not site:
        return None
    for v in site.get("versions", []):
        if v.get("version") == version:
            return v
    return None


def redirect_page(href: str, title: str) -> str:
    esc = html.escape
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{esc(title)}</title>\n'
            f'<meta http-equiv="refresh" content="0; url={esc(href)}">\n'
            f'<script>location.replace({json.dumps(href)} + location.hash);</script>\n</head>\n'
            f'<body><p><a href="{esc(href)}">{esc(title)}</a></p></body>\n</html>\n')


def start_page(folder: Path) -> str:
    """The page a guide's export opens on: its Getting started, else its index."""
    return next((p for p in ("getting-started.html", "getting_started.html") if (folder / p).exists()), "")


def hub_versions(versions: list[dict]) -> tuple[list[dict], list[dict]]:
    """A guide's versions published at /docs/<app>/: main as next (at most one) and each release tag, each whose docs/
    is a Malachite hub."""
    hubs = [v for v in versions if v.get("hub")]
    return [v for v in hubs if v["channel"] == "dev"][:1], [v for v in hubs if v.get("tag")]


def guide_key(s: dict) -> str:
    """A site's guide, as a pb: link names it: julix for apps/julix, paperboat for the platform."""
    return s["site"].removeprefix("apps/")


def reader_guides(all_sites: list[dict], org_url: str) -> dict:
    """What a hub's export is told of the other guides, from the platform's apps.toml (sites): `guides`, each guide's
    base URL for a next build and for a release build (`malachite hub site --guides`: a pb: link into another guide
    goes there: its newest release for a release build, else its next), and `versions`, the site's list of guides and
    versions (malachite-reader-versions/1, the reader's version picker and guide switcher, `--site`), written into
    OUT/versions.json beside the site's own keys. Malachite takes only https addresses in the guides file: a build
    served elsewhere (site.sh's http://localhost:8000/) links the other guides on paperboatlab.org."""
    base = org_url if org_url.startswith("https://") else SITE_ORG_URL
    nxt, rel, listed = {}, {}, []
    by_key = {guide_key(s): s for s in all_sites if s["kind"] in ("app", "platform")}
    order = [k for k, _ in DOCS_NAV if k in by_key] + [k for k in by_key if k not in dict(DOCS_NAV)]   # the top bar's
    for key in order:
        s = by_key[key]
        nexts, tags = hub_versions(s["versions"])
        newest = f"{base}docs/{key}/{release_name(tags[0]['version'])}/" if tags else None
        unreleased = f"{base}docs/{key}/next/" if nexts else None
        nxt[key] = unreleased or newest or f"{base}docs/{key}/"
        rel[key] = newest or unreleased or f"{base}docs/{key}/"
        versions = ([{"id": "next", "unreleased": True, "url": f"{org_url}docs/{key}/next/"}] if nexts else []) + [
            {"id": release_name(t["version"]), "url": f"{org_url}docs/{key}/{release_name(t['version'])}/",
             **({"note": "newest"} if i == 0 else {})} for i, t in enumerate(tags)]
        if versions:
            listed.append({"id": key, "name": s["title"], "versions": versions})
    return {"next": nxt, "release": rel, "versions": {"schema": "malachite-reader-versions/1", "guides": listed}}


def build_hub(v: dict, name: str, dest: Path, malachite: Path | None, guides: Path, org_url: str) -> tuple[bool, str]:
    """A version whose docs/ is a Malachite hub, exported by Malachite reader's site export into dest (/docs/<app>/<name>/):
    `malachite hub site <docs> <dest> --check --version <name> [--unreleased] --guides <file> --site <versions.json>
    --search <the merged search>`, as the app's CI checks it. Its help/<id>.html are the export's own."""
    if malachite is None:
        return False, f"no malachite: run build.py --fetch (Malachite {MALACHITE}), or give --malachite"
    shutil.rmtree(dest, ignore_errors=True)
    cmd = [str(malachite), "hub", "site", str(v["hub"]), str(dest), "--check", "--version", name,
           "--guides", str(guides), "--site", f"{org_url}versions.json", "--search", f"{org_url}_hub/search.json"]
    if name == "next":
        cmd.append("--unreleased")
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0, (res.stdout + res.stderr)[-4000:]


def build_guide(s: dict, out: Path, org_url: str, previous: Path | None, malachite: Path | None, guides: dict) -> int:
    """A guide (an app's docs, or the platform's): its main at /docs/<app>/next/ (marked unreleased) and each release
    whose tag carries the hub at /docs/<app>/<version>/, exported by Malachite (build_hub) with `guides` (each build
    kind's guides file, next and release) for its links into the other guides. A version that fails keeps its last good
    export from `previous`. /docs/<app>/ leads to the newest release's Getting started, else next's; the old addresses
    of the guide's docs, /apps/<app>/ (/paperboat/ for the platform's), lead to /docs/<app>/. The platform's guide also
    writes the Launcher's help pages at /docs/launcher/ (launcher_help). Records the versions in s["docs"] and the
    default in s["version"]; returns the number that failed."""
    key = guide_key(s)
    platform = s["kind"] == "platform"
    nexts, tags = hub_versions(s["versions"])
    root = f"docs/{key}/"
    failed = 0
    s["docs"] = []
    for name, v in [("next", n) for n in nexts] + [(release_name(t["version"]), t) for t in tags]:
        dest = out / root / name
        ok, log = build_hub(v, name, dest, malachite, guides["next" if name == "next" else "release"], org_url)
        status = "ok"
        if not ok:
            failed += 1
            print(f"::error title={root}{name} docs failed::{log}", file=sys.stderr)
            shutil.rmtree(dest, ignore_errors=True)
            prev = previous / root / name if previous else None
            if prev and (prev / "reader/contents.json").exists():
                shutil.copytree(prev, dest)
                status = "stale"
            else:
                status = "failed"
        print(f"{root}{name:20} {status}")
        s["docs"].append({"version": name, "channel": "next" if name == "next" else "release", "ref": v["ref"],
                          "commit": v["commit"], "status": status, "url": f"{root}{name}/",
                          **({"search": f"{root}{name}/reader/search.json"} if (dest / "reader/search.json").exists() else {}),
                          **({"start": start_page(dest)} if dest.exists() else {})})
        if platform and (dest / "help").is_dir():
            launcher_help(v["hub"], dest, out, f"{org_url}{root}{name}/", name)
    built = [d for d in s["docs"] if d["status"] != "failed"]
    chosen = next((d for d in built if d["channel"] == "release"), None) or next(iter(built), None)
    s["versions"] = []   # nothing is published from before the hub
    if s["docs"]:
        s["status"] = chosen["status"] if chosen else "failed"
    if not chosen:
        return failed
    s.update(version=chosen["version"], channel=chosen["channel"], commit=chosen["commit"])
    target = f"{org_url}{chosen['url']}{chosen.get('start', '')}"
    page = redirect_page(target, f"{s['title']} docs")
    for index in [out / root, out / s["site"]] + [out / "docs/launcher"] * platform:
        index.mkdir(parents=True, exist_ok=True)
        (index / "index.html").write_text(page)
    return failed


MOVED_PAGES = HERE / "moved-pages.toml"   # the guides' pages that have a new address: old = new

NOT_FOUND = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found</title>
<script>
/* An address the site hasn't, from an installed app or an old link: /docs/<guide>/<version>/…, /docs/launcher/<version>/…,
   /apps/<app>/…, /paperboat/…. GUIDES: each guide's default version, then every version published. MOVED: the pages that
   have a new address (moved-pages.toml). The first of these that exists (asked with HEAD) opens: the page in the version
   asked for (when that is published), in the guide's default one and in next, each once, in each under its own address,
   then under its new one; then the other way round, for a link to a new address of a guide that isn't rewritten yet: the
   page under its old address, in the same versions. Else the guide's start; when the version is published, only while
   next still has the old pages (a link to a page that only the new guide will have), and this page after that.
   So a toolkit's docs (TOOLKITS),
   /toolkits/<name>/<version>/…: the same page of its newest release, else its start. A toolkit that isn't there is one
   built into Simplicial: /toolkits/<name>/[<version>/]blocks/<block>.html is the block's page in Simplicial's guide, in
   the default version, then in next, and anything else the toolkit's list of blocks there. Its docs also listed the
   blocks it takes from continuous, discrete and group. A block that a guide has no page for any more has its line in
   MOVED too. build.py's not_found_page writes this page. */
const GUIDES = {guides};
const TOOLKITS = {toolkits};
const MOVED = {moved};
const p = location.pathname, m = p.match(/^\\/(?:docs\\/([a-z][a-z0-9-]*)\\/([^/]+)|apps\\/([a-z][a-z0-9-]*)(?:\\/(v[0-9][^/]*|dev))?|(paperboat)(?:\\/(v[0-9][^/]*|dev))?)(\\/.*)?$/);
const g = m && (m[1] || m[3] || m[5]), own = g === "launcher" ? "paperboat" : g;
if (m && own in GUIDES) {
  const published = m[1] && GUIDES[own].includes(m[2]), start = "/docs/" + own + "/";
  const rest = (m[7] || "/").slice(1).replace(/\\/$/, "/index.html"), name = rest.replace(/\\.html$/, "");
  const list = g in MOVED ? MOVED[g] : {};
  const line = list[name + location.hash], moved = line || list[name] || "";
  const agent = navigator.userAgent, system = /Macintosh/.test(agent) ? "mac" : /Linux/.test(agent) && !/Android/.test(agent) ? "linux" : "other";
  const [to, heading] = (moved.other ? moved[location.hash ? "other" : system] : moved).split("#");   // a page per system
  const hash = heading ? "#" + heading : line ? "" : location.hash;   // a heading with no line of its own is kept
  // the old addresses of this one: first the line of its very heading, then of the page, then of another heading of it
  const near = (page) => page === name + location.hash ? 0 : page === name ? 1 : page.startsWith(name + "#") ? 2 : 3;
  const back = Object.entries(list).map(([old, now]) => [old, Math.min(...(now.other ? Object.values(now) : [now]).map(near))])
    .filter(([, n]) => n < 3).sort(([a, n], [b, o]) => n - o || a.includes("#") - b.includes("#")).map(([old]) => old.split("#"));
  const at = [], versions = [...new Set([published ? m[2] : GUIDES[own][0], GUIDES[own][0], "next"])].filter((v) => rest && GUIDES[own].includes(v));
  for (const v of versions) {
    if (!(published && v === m[2])) at.push(["/docs/" + g + "/" + v + "/" + rest, location.hash]);
    if (to) at.push(["/docs/" + g + "/" + v + "/" + to + ".html", hash]);
  }
  for (const v of versions) for (const [page, part] of back)
    at.push(["/docs/" + g + "/" + v + "/" + page + ".html", part ? "#" + part : location.hash]);
  const [old] = Object.keys(list);   // a page that goes when the guide is rewritten
  lead(at, start, published && ("/docs/" + g + "/next/" + (old || "").split("#")[0] + ".html"));
}
const t = p.match(/^\\/toolkits\\/([a-z][a-z0-9_-]*)(?:\\/(v?[0-9][^/]*|dev))?(?:\\/(.*))?$/);
if (t && t[1] in TOOLKITS) {
  const start = "/toolkits/" + t[1] + "/", rest = (t[3] || "").replace(/\\/$/, "/index.html");
  if (t[2] && !TOOLKITS[t[1]].includes(t[2]))
    lead(rest ? [[start + TOOLKITS[t[1]][0] + "/" + rest, location.hash]] : [], start);
} else if (t && "simplicial" in GUIDES) {
  const block = (t[3] || "").match(/^blocks\\/(?!index\\b)([^/]+?)(?:\\.html)?$/);
  const guides = [GUIDES.simplicial[0], "next"].map((v) => "/docs/simplicial/" + v + "/reference/blocks/"), at = [];
  const now = block && (MOVED.simplicial || {})["reference/blocks/" + t[1] + "/" + block[1]];
  if (block) for (const guide of guides) {
    for (const name of new Set([t[1], "continuous", "discrete", "group"])) at.push([guide + name + "/" + block[1] + ".html", location.hash]);
    if (now) at.push([guide.replace("reference/blocks/", now + ".html"), location.hash]);
  }
  for (const guide of guides) at.push([guide + t[1] + "/index.html", ""]);
  lead(at, "");
}
// to the first page that is there, else to the start, when there is one: always, or only while the page `sign` is there
async function lead(pages, start, sign) {
  const there = (page) => fetch(page, { method: "HEAD" }).then((r) => r.ok, () => false);
  for (const [page, hash] of pages) if (await there(page)) return location.replace(page + hash);
  if (start && (!sign || await there(sign))) location.replace(start + (sign ? "" : location.hash));
}
</script>
</head>
<body>
<p>This page isn't on the site. <a href="/docs/">All docs</a> · <a href="/">paperboatlab.org</a></p>
</body>
</html>
"""


def not_found_page(all_sites: list[dict]) -> str:
    """/404.html, which GitHub Pages serves for an address the site hasn't: the addresses of the docs from before the
    guides were hubs, which installed apps still open (F1 and Learn more at /docs/<app>/<version>/help/<id>.html, Help
    at /docs/<app>/<version>/ or /apps/<app>/, the Launcher's at /docs/launcher/<version>/help/<id>.html and
    /paperboat/), lead to the newest docs of that guide: the same help id or page when it has it, else its start.
    A page that has moved (MOVED_PAGES) is found at its new address, and a page a release hasn't is looked for in the
    newest release, then in next: a reader stays with what is released while a release has the page. A guide's links go
    to the newest release of the other guides, which may be from before the page was written or moved. The guides are
    rewritten one at a time, and link each other's new addresses: one that is in none of these versions leads to the
    page's old address, or to the guide's start when the page had none. A toolkit's docs of a release that isn't kept
    (/toolkits/<name>/<version>/blocks/<block>.html) lead to the newest release's, and those of a toolkit built into
    Simplicial, with a version or without, to its blocks' pages in Simplicial's guide. Routing only: nothing of a
    guide's own pages is changed."""
    guides = {guide_key(s): [s["version"]] + [d["version"] for d in s["docs"] if d["status"] != "failed" and d["version"] != s["version"]]
              for s in all_sites if s["kind"] in ("app", "platform") and s.get("version")}
    moved = {key: pages for key, pages in tomllib.loads(MOVED_PAGES.read_text()).items() if key in guides}
    toolkits = {s["site"].removeprefix("toolkits/"): [s["version"]] + [v["version"] for v in s.get("versions", []) if v.get("status") in ("ok", "stale") and v["version"] != s["version"]]
                for s in all_sites if s["kind"] == "toolkit" and s.get("version")}
    return (NOT_FOUND.replace("{guides}", json.dumps(guides, sort_keys=True))
            .replace("{toolkits}", json.dumps(toolkits, sort_keys=True))
            .replace("{moved}", json.dumps(moved, separators=(",", ":"))))


DOCS_NOTICE = HERE / "docs-notice.html"   # the notice on every page under /docs/ (docs_notice): delete it to take it off
NOTICE_MARKS = re.compile(r"\n?<!--docs-notice-->.*?<!--/docs-notice-->", re.S)
NOTICE_STYLE = re.compile(r"<style>.*?</style>\s*", re.S)
HEAD_END = re.compile(r"</head\s*>", re.I)
BODY_START = re.compile(r"<body\b[^>]*>", re.I)


def docs_notice_parts() -> tuple[str, str]:
    """The notice (DOCS_NOTICE) as (head, body), each wrapped in the marks that find it again: its <style> goes in a
    page's head, the rest at the top of its body. Both empty when the file is gone: no notice."""
    if not DOCS_NOTICE.exists():
        return "", ""
    text = re.sub(r"<!--.*?-->\s*", "", DOCS_NOTICE.read_text(), flags=re.S)   # the file's own comment stays in the file
    mark = lambda part: f"\n<!--docs-notice-->{part.strip()}<!--/docs-notice-->" if part.strip() else ""
    return mark("".join(NOTICE_STYLE.findall(text))), mark(NOTICE_STYLE.sub("", text))


def add_docs_notice(page: str, head: str, body: str) -> str:
    """A page with the notice once: any earlier copy of it (a page reused from the last deploy) is taken off first, so
    deleting the notice's file clears it from those too, and the page is as it was. The style goes before </head>, the
    note after <body>; a page with no head has both after its <body>, one with no body after its </head>, a bare one
    (a redirect of one tag) at its start, where the parser makes them."""
    page = NOTICE_MARKS.sub("", page)
    if head and (end := HEAD_END.search(page)):
        page, head = page[:end.start()] + head + page[end.start():], ""
    body = head + body
    if not body:
        return page
    if at := BODY_START.search(page) or HEAD_END.search(page):
        return page[:at.end()] + body + page[at.end():]
    return body.lstrip("\n") + page


def docs_notice(docs: Path) -> int:
    """Puts the notice on every HTML page under `docs` (the built site's docs/: the guides' exports in every version,
    the Launcher's help redirects, the index), once, and returns the number of pages. One place for all of them, run
    last, after the pages reused from the last deploy are back. Nothing outside docs/ is touched."""
    head, body = docs_notice_parts()
    n = 0
    for path in sorted(docs.rglob("*.html")):
        page = path.read_text(encoding="utf-8", errors="surrogateescape")   # a page's bytes come back as they were
        new = add_docs_notice(page, head, body)
        if new != page:
            path.write_text(new, encoding="utf-8", errors="surrogateescape")
        n += 1
    return n


def publish_home(out: Path, versions: dict[str, str] | None = None) -> None:
    """Publish the landing page, app recordings and Launcher montage. Its links into a guide's pages, {{<guide>_docs}},
    go to the guide's default version (`versions`), else to next, so they never name a release that goes away."""
    page = (HERE / "landing.html").read_text()
    page = re.sub(r"\{\{(\w+)_docs\}\}", lambda m: f"/docs/{m[1]}/{(versions or {}).get(m[1], 'next')}/", page)
    (out / "index.html").write_text(page)
    shutil.copytree(HERE / "home", out / "home", dirs_exist_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--engine", help="paperboat-catalog, built with every optional toolkit")
    ap.add_argument("--engines-dir", type=Path, help="optional directory of per-version <ver>/paperboat-catalog binaries")
    ap.add_argument("--fetch", action="store_true", help="clone/fetch repositories and tracked git refs, then exit")
    ap.add_argument("--previous", type=Path, help="the last deploy, for failed sites and cached immutable tags")
    ap.add_argument("--org-url", default=SITE_ORG_URL, help="base URL where the site is served")
    ap.add_argument("--include-prereleases", action="store_true", help="include v*-alpha/rc tags even when stable tags exist")
    ap.add_argument("--max-tags", type=int, default=KEPT_RELEASES,
                    help="the newest release tags of each repository that are built (default %(default)s, 0 = all)")
    ap.add_argument("--reuse-tags", action="store_true", help="reuse immutable tag builds from --previous when commit and versions match")
    ap.add_argument("--local", type=Path, help="build the repositories checked out here (their HEAD as dev), cloning the rest")
    ap.add_argument("--dev-only", action="store_true", help="build dev only: no release branch or tags")
    ap.add_argument("--malachite", type=Path, help=f"the malachite that exports docs hubs (its bin/malachite, or a built "
                    f"checkout's folder) in place of the {MALACHITE} release --fetch downloads")
    ap.add_argument("--check-links", type=Path, metavar="SITE",
                    help="check every link between the built pages of SITE (with --org-url, as it was built), then exit")
    args = ap.parse_args()
    if args.check_links:
        return links_report(args.check_links, args.org_url if args.org_url.endswith("/") else args.org_url + "/")
    if not args.work:
        ap.error("--work is needed")
    global LOCAL, DEV_ONLY
    LOCAL, DEV_ONLY = args.local and args.local.expanduser().resolve(), args.dev_only

    org_url = args.org_url if args.org_url.endswith("/") else args.org_url + "/"
    os.environ["PB_ORG_URL"] = org_url   # the theme's links back to the hub and landing
    all_sites = sites(
        args.work,
        fetch=args.fetch,
        include_prereleases=args.include_prereleases,
        max_tags=args.max_tags,
    )
    if args.fetch:
        if any(v.get("hub") for s in all_sites for v in s["versions"]) and not args.malachite:
            malachite_bin(args.work, fetch=True)   # Malachite's release, for the docs hubs
        return 0
    if not (args.out and args.engine):
        ap.error("--out and --engine are needed to build")
    # The toolkits' docs' top bar and the one search's index.
    os.environ["PB_DOCS_NAV"] = json.dumps(docs_nav(all_sites, org_url))
    os.environ["PB_SEARCH_INDEX"] = f"{org_url}_hub/search.json"
    # the docs hubs: Malachite, and what each export is told of the other guides and versions (reader_guides)
    malachite = malachite_bin(args.work, args.malachite)
    reader = reader_guides(all_sites, org_url)
    guides_dir = Path(tempfile.mkdtemp(prefix="pb-guides-"))
    guides = {}
    for kind in ("next", "release"):
        guides[kind] = guides_dir / f"guides-{kind}.json"
        guides[kind].write_text(json.dumps(reader[kind], indent=1))

    fallback_builder = DOCS / "site/build.py"

    theme = theme_stamp(fallback_builder)
    prev_sites: dict[str, dict] = {}
    if args.previous and (args.previous / "sites.json").exists():
        for entry in json.loads((args.previous / "sites.json").read_text()):
            prev_sites[entry["site"]] = entry

    shutil.rmtree(args.out, ignore_errors=True)
    args.out.mkdir(parents=True)
    failed = 0

    for s in all_sites:
        if s["kind"] in ("app", "platform"):   # a guide: its hub's exports (build_guide)
            failed += build_guide(s, args.out, org_url, args.previous, malachite, guides)
            continue
        # A toolkit: each version's docs built by Sphinx at /toolkits/<name>/<version>/, its default at /toolkits/<name>/.
        versions = s["versions"]
        has_docs = [v for v in versions if v.get("src") is not None]
        # Build version switcher items only for versions that have docs.
        switcher_items = [
            {"version": v["version"], "url": f"{org_url}{s['site']}/{v['version']}/"}
            for v in has_docs
        ]
        versions_json = json.dumps(switcher_items) if switcher_items else ""

        built_versions: list[dict] = []
        for v in versions:
            ver_rel_url = f"{s['site']}/{v['version']}/"
            ver_out = args.out / s["site"] / v["version"]
            if v.get("src") is None:
                built_versions.append({
                    "version": v["version"],
                    "channel": v["channel"],
                    "ref": v["ref"],
                    "commit": v["commit"],
                    "url": s["repo"],
                })
                continue

            reused = False
            prev_ver = _prev_entry(prev_sites, s["site"], v["version"])
            prev_dir = args.previous / s["site"] / v["version"] if args.previous else None
            if (
                args.reuse_tags
                and v.get("immutable")
                and prev_ver
                and prev_ver.get("status") == "ok"
                and prev_ver.get("commit") == v["commit"]
                and prev_ver.get("theme") == theme
                and prev_dir
                and (prev_dir / "help.json").exists()
                and prev_sites.get(s["site"], {}).get("versions")
                and [pv["version"] for pv in prev_sites[s["site"]]["versions"] if pv.get("help")] == [x["version"] for x in switcher_items]
            ):
                shutil.copytree(prev_dir, ver_out)
                status = "ok"
                reused = True
            else:
                engine_bin = pick_engine(v["version"], args.engine, args.engines_dir)
                ok, log = build_version(s, v, ver_out, fallback_builder, engine_bin, f"{org_url}{ver_rel_url}", versions_json)
                if ok:
                    status = "ok"
                else:
                    failed += 1
                    print(f"::error title={s['site']}@{v['version']} docs failed::{log}", file=sys.stderr)
                    shutil.rmtree(ver_out, ignore_errors=True)
                    if prev_dir and (prev_dir / "help.json").exists():
                        shutil.copytree(prev_dir, ver_out)
                        status = "stale"
                    else:
                        status = "failed"

            ver_record: dict = {
                "version": v["version"],
                "channel": v["channel"],
                "ref": v["ref"],
                "commit": v["commit"],
                "status": status,
                "url": ver_rel_url,
                "theme": theme,
            }
            if (ver_out / "help.json").exists():
                help_data = json.loads((ver_out / "help.json").read_text())
                ver_record["help"] = f"{ver_rel_url}help.json"
                ver_record["blocks_count"] = len(list((ver_out / "blocks").glob("**/*.html"))) - 1 if (ver_out / "blocks").exists() else 0
                intro = next((i for i in help_data["items"] if i["id"] == "index"), None)
                if not s.get("description") and intro:
                    s["description"] = intro["summary"]
            built_versions.append(ver_record)
            tag = "cached" if reused else status
            print(f"{s['site']}@{v['version']:20} {tag}")

        # Pick the default version to expose at `/<site>/` (the newest release > dev), preferring one with docs.
        doc_built = [v for v in built_versions if v.get("status") in ("ok", "stale")]
        doc_raw_by_ver = {v["version"]: v for v in versions}
        chosen = default_version(doc_built) or default_version(built_versions)
        if chosen:
            s["version"] = chosen["version"]
            s["channel"] = chosen["channel"]
            s["commit"] = chosen["commit"]
            raw_chosen = doc_raw_by_ver[chosen["version"]]
            if raw_chosen.get("src") is not None:
                root_dest = args.out / s["site"]
                engine_bin = pick_engine(chosen["version"], args.engine, args.engines_dir)
                with tempfile.TemporaryDirectory() as tmp_root:
                    tmp_out = Path(tmp_root) / "site"
                    ok, log = build_version(
                        s, raw_chosen, tmp_out, fallback_builder, engine_bin,
                        f"{org_url}{s['site']}/", versions_json,
                    )
                    if ok:
                        shutil.copytree(tmp_out, root_dest, dirs_exist_ok=True)
                        s["status"] = "ok"
                    else:
                        failed += 1
                        print(f"::error title={s['site']} (default {chosen['version']}) docs failed::{log}", file=sys.stderr)
                        prev_root = args.previous / s["site"] if args.previous else None
                        if prev_root and (prev_root / "help.json").exists():
                            root_dest.mkdir(parents=True, exist_ok=True)
                            for item in prev_root.iterdir():
                                if item.name not in {bv["version"] for bv in built_versions}:
                                    dst = root_dest / item.name
                                    if item.is_dir():
                                        shutil.copytree(item, dst, dirs_exist_ok=True)
                                    else:
                                        shutil.copy2(item, dst)
                            s["status"] = "stale"
                        else:
                            s["status"] = "failed"
                if (root_dest / "help.json").exists():
                    s["help"] = f"{s['site']}/help.json"
                    s["blocks_count"] = len(list((root_dest / "blocks").glob("**/*.html"))) - 1 if (root_dest / "blocks").exists() else 0
            else:
                print(f"{s['site']:32} readme")
        s["versions"] = built_versions
    shutil.rmtree(guides_dir, ignore_errors=True)

    built = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC")
    keys = ("site", "title", "kind", "description", "repo", "version", "channel", "commit", "status", "help", "requires", "port", "blocks_count", "versions", "docs")
    serialized_sites = [{k: s[k] for k in keys if s.get(k) not in (None, "", [])} for s in all_sites]
    (args.out / "sites.json").write_text(json.dumps(serialized_sites, indent=1))
    (args.out / "versions.json").write_text(json.dumps({
        **reader["versions"],   # Malachite reader's version picker and guide switcher (`malachite hub site --site`)
        "built": built,
        "sites": [
            {
                "site": s["site"],
                "default": s.get("version"),
                "versions": [
                    {k: v[k] for k in ("version", "channel", "ref", "commit", "status", "url", "help") if v.get(k) is not None}
                    for v in s.get("versions", [])
                ],
            }
            for s in all_sites
        ],
    }, indent=1))
    defaults = {guide_key(s): s["version"] for s in all_sites if s["kind"] in ("app", "platform") and s.get("version")}
    publish_home(args.out, defaults)
    (args.out / "docs").mkdir(exist_ok=True)
    (args.out / "docs/index.html").write_text(hub(all_sites, built, args.out))

    static_root = DOCS / "_static"
    shutil.copytree(static_root / "fonts", args.out / "_hub/fonts")
    shutil.copy(static_root / "tokens.css", args.out / "_hub/tokens.css")   # generated from paperboat-ui
    if (static_root / "tiles").exists():
        shutil.copytree(static_root / "tiles", args.out / "_hub/tiles")
    (args.out / "_hub/search.json").write_text(json.dumps(search_index(args.out, all_sites, org_url), ensure_ascii=False))
    # Each app's page at /<app>/ (the landing's cards open it; its Docs links open its guide, /docs/<app>/), and /download/,
    # as of the newest releases the pages wait for (paperboat's, and an app's own); platform-release.json says which,
    # for the workflow's hourly release check: "tag" is paperboat's, "releases" every one read.
    release = {repo: latest_release(repo) for repo in sorted(gated_repos())}
    (args.out / "platform-release.json").write_text(json.dumps({"tag": release["paperboat"], "releases": release}) + "\n")
    for s in all_sites:
        app = s["site"].removeprefix("apps/")
        if s["kind"] != "app":
            continue
        if not (PAGES / f"{app}.toml").exists():
            print(f"::error title={app} has no page::add pages/{app}.toml (and pages/{app}/tile.png)", file=sys.stderr)
            continue
        shutil.copytree(PAGES / app, args.out / app, dirs_exist_ok=True)
        (args.out / app / "index.html").write_text(app_page(app, release))
    shutil.copytree(PAGES / "download", args.out / "download", dirs_exist_ok=True)   # its pictures
    docs = f"/docs/paperboat/{defaults.get('paperboat', 'next')}/"
    (args.out / "download/index.html").write_text(download_page(release, docs))
    (args.out / "404.html").write_text(not_found_page(all_sites))   # old addresses: to the newest docs (not_found_page)
    (args.out / ".nojekyll").touch()  # the toolkits' Sphinx _static and _images folders
    pages = docs_notice(args.out / "docs")   # last: every page is there, the reused ones too
    print(f"{pages} pages under /docs/", "carry the documentation notice" if DOCS_NOTICE.exists() else "(no docs-notice.html: none added)")
    print(f"{len(all_sites)} sites, {failed} failed")
    return 0


def moved_to(new: str | dict[str, str]) -> list[str]:
    """The new addresses of a line of MOVED_PAGES: one, or one for each of the reader's systems."""
    return list(new.values()) if isinstance(new, dict) else [new]


def check_moved(out: Path) -> list[tuple[str, str, str]]:
    """The lines of MOVED_PAGES whose new address, or its #heading, isn't in the built guide's next: (file, new address,
    what is wrong). A guide whose next still has the old page hasn't moved it yet, so its line is left alone."""
    broken = []
    for guide, pages in tomllib.loads(MOVED_PAGES.read_text()).items():
        root = out / "docs" / guide / "next"
        for old, new in ((o, n) for o, to in pages.items() for n in moved_to(to)) if root.is_dir() else ():
            page, _, heading = new.partition("#")
            target = root / f"{page}.html"
            if (root / f"{old.partition('#')[0]}.html").exists():
                continue
            why = ("no such page" if not target.exists() else
                   f"no #{heading} on that page" if heading and heading not in ID_ATTR.findall(target.read_text(errors="replace")) else "")
            if why:
                broken.append((MOVED_PAGES.name, f"{guide}: {new}", why))
    return broken


def links_report(site: Path, org_url: str) -> int:
    """--check-links: a broken link on a guide's page (/docs/<app>/<version>/…) fails, unless it is a hub's pb: link to
    a page of another guide still to be written, and so does a moved page's new address that isn't there (check_moved);
    a link elsewhere (the toolkits' docs, the site's own pages) is a warning. One to a page that a release lacks and the
    guide's newest release (NEWEST_NOTE) or next (NEXT_NOTE) has, or that is only under its old address (OLD_NOTE), is a
    notice, wherever it stands: 404.html leads the reader on."""
    found, moved = check_links(site, org_url), check_moved(site)
    notes = {NEWEST_NOTE: "page in the newest release", NEXT_NOTE: "page only in next", OLD_NOTE: "page under its old address"}
    broken, led = [b for b in found if b[2] not in notes], [b for b in found if b[2] in notes]
    strict = [b for b in broken if b[0].startswith("docs/") and b[0].count("/") >= 3 and not b[2].endswith(HUB_XREF_NOTE)] + moved
    broken += moved
    for page, link, why in broken:
        level = "error" if (page, link, why) in strict else "warning"
        print(f"::{level} title=broken link::{page}: {link}: {why}", file=sys.stderr)
    for page, link, why in led:
        print(f"::notice title={notes[why]}::{page}: {link}: {why}", file=sys.stderr)
    print(f"{len(broken)} broken links, {len(strict)} on the guides' pages; {len(led)} links that 404.html leads on")
    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main())
