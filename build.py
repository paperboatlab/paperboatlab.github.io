#!/usr/bin/env python3
"""Build the org's docs site: every repository's docs across tracked git versions, under one domain.

    python3 build.py --work WORK --fetch                 # clone/fetch what the manifests name
    python3 build.py --work WORK --out OUT --engine paperboat-catalog [--previous PREV]

site.sh runs both, with the catalog tool built in between, and serves the result: the pipeline runs it too.

WORK holds a Simplicial checkout (WORK/simplicial: the engine and its built-in toolkits); every other
repository is cloned next to it from the platform's manifests (toolkits.toml, apps.toml), so this
repository keeps no list of its own. Versions for every repository are tracked directly from git refs
(`release` branch if present, `v*` release tags, and `dev`). Each site/version is built by docs/site/build.py (here, with its theme in docs/_static) into
OUT/<site>/<version>/, and each site's default version (release > latest tag > dev) is also served
at OUT/<site>/ for backwards-compatible links and Help lookups.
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
DOCS = HERE / "docs"   # the docs builder (site/) and its theme (_static/); tokens.css from docs/gen_tokens.py
ORG = "https://github.com/paperboatlab/"
SITE_ORG_URL = "https://paperboatlab.org/"
SEMVER_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
LOCAL: Path | None = None   # --local: use the checkouts here, their HEAD as dev, instead of clones
DEV_ONLY = False            # --dev-only: skip the release branch and tags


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
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", url, str(path)], check=True)
    elif fetch and git_ok(path, "remote", "get-url", "origin"):
        subprocess.run(
            ["git", "-C", str(path), "fetch", "-q", "--tags", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*"],
            check=False,
        )
    return path


def resolve_branch_ref(repo: Path, branch: str) -> str | None:
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        if git_ok(repo, "rev-parse", "--verify", "--quiet", ref):
            return ref
    return None


def discover_versions(repo: Path, *, include_prereleases: bool = False, max_tags: int = 0) -> list[dict]:
    """Discover tracked git versions for `repo`: `release` branch (if any), `v*` tags, and `dev`."""
    versions: list[dict] = []
    seen_versions: set[str] = set()

    release_ref = None if DEV_ONLY else resolve_branch_ref(repo, "release")
    if release_ref:
        commit = git(repo, "rev-parse", "--short", release_ref)
        versions.append({
            "version": "release",
            "ref": release_ref,
            "commit": commit,
            "channel": "release",
            "immutable": False,
        })
        seen_versions.add("release")

    raw_tags = [] if DEV_ONLY else git(repo, "tag", "-l", "v*").splitlines()
    parsed = [(parse_semver(t), t) for t in raw_tags]
    valid_tags = [(key, tag) for key, tag in parsed if key is not None]
    valid_tags.sort(key=lambda item: item[0], reverse=True)

    stable_tags = [(key, tag) for key, tag in valid_tags if key[3] == 1]
    pre_tags = [(key, tag) for key, tag in valid_tags if key[3] == 0]

    selected_tags = valid_tags if include_prereleases else (stable_tags or pre_tags[:1])
    if max_tags > 0:
        selected_tags = selected_tags[:max_tags]

    for _, tag in selected_tags:
        if tag in seen_versions:
            continue
        commit = git(repo, "rev-parse", "--short", f"refs/tags/{tag}")
        versions.append({
            "version": tag,
            "ref": f"refs/tags/{tag}",
            "commit": commit,
            "channel": "release",
            "immutable": True,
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
    """Default version for `/<site>/`: `release` branch > newest release tag > `dev`."""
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
    max_tags: int = 0,
) -> list[dict]:
    """Every site and its git-tracked versions, from the platform's toolkits.toml and apps.toml."""
    pb_repo = checkout(work, "simplicial", ORG + "simplicial", fetch=fetch)

    pb_versions = discover_versions(pb_repo, include_prereleases=include_prereleases, max_tags=max_tags)
    trees_root = work / ".trees"

    # Extract each tracked Simplicial ref once so the built-in toolkits come from that version.
    pb_trees: dict[str, Path] = {}
    builtin_names: list[str] = []
    for v in pb_versions:
        tree = materialize_ref(pb_repo, v["ref"], trees_root / "simplicial" / safe_dir_name(v["version"]))
        pb_trees[v["version"]] = tree
        for docs in sorted((tree / "engine/toolkit/src").glob("*/docs")):
            if docs.parent.name not in builtin_names:
                builtin_names.append(docs.parent.name)

    # The platform's registries (paperboatlab/paperboat): its apps, and the toolkits (the only toolkit registry).
    # ponytail: read at origin/HEAD only, not per platform version; version it when the platform tags releases.
    platform = checkout(work, "platform", ORG + "paperboat", fetch=fetch)

    def registry(name: str, key: str) -> list[dict]:
        for ref in ("HEAD",) if platform.parent == LOCAL else ("refs/remotes/origin/HEAD", "HEAD"):
            if git_ok(platform, "cat-file", "-e", f"{ref}:{name}"):
                return tomllib.loads(git(platform, "show", f"{ref}:{name}")).get(key, [])
        return []

    app_defs = {a["name"]: {**a, "kind": "app"} for a in registry("apps.toml", "apps")}
    # base is Simplicial's own engine/toolkit/src, built in above
    toolkit_defs = {t["name"]: t for t in registry("toolkits.toml", "toolkits") if t.get("kind") == "optional"}

    out: list[dict] = []

    # Built-in toolkits (versioned with Simplicial)
    for pkg in sorted(builtin_names):
        pkg_versions = []
        for v in pb_versions:
            tree = pb_trees[v["version"]]
            docs = tree / "engine/toolkit/src" / pkg / "docs"
            pkg_versions.append({
                **v,
                "tree": tree,
                "src": docs if (docs / "index.rst").exists() else None,
                "package": pkg,
                "blocks": docs.parent,
            })
        out.append({
            "site": f"toolkits/{pkg}",
            "title": pkg,
            "kind": "toolkit",
            "builtin": True,
            "repo": ORG + "simplicial",
            "versions": pkg_versions,
        })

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

    # Apps and libraries (each tracks its own git refs)
    for name, a in app_defs.items():
        repo = checkout(work, name, a["repo"], fetch=fetch)
        kind = "app" if a.get("kind") == "app" else "library"
        a_versions = discover_versions(repo, include_prereleases=include_prereleases, max_tags=max_tags)
        ver_entries = []
        for v in a_versions:
            tree = materialize_ref(repo, v["ref"], trees_root / name / safe_dir_name(v["version"]))
            docs = tree / "docs"
            ver_entries.append({
                **v,
                "tree": tree,
                "src": docs if (docs / "index.rst").exists() else None,
            })
        out.append({
            "site": f"apps/{name}",
            "title": a.get("label") or name,
            "kind": kind,
            "repo": a["repo"].removesuffix(".git"),
            "description": a.get("description", ""),
            "port": a.get("port"),
            "versions": ver_entries,
        })

    # The platform's own docs (paperboatlab/paperboat docs/): its user and technical manuals, at /paperboat/.
    p_versions = discover_versions(platform, include_prereleases=include_prereleases, max_tags=max_tags)
    p_entries = []
    for v in p_versions:
        tree = materialize_ref(platform, v["ref"], trees_root / "platform" / safe_dir_name(v["version"]))
        p_entries.append({**v, "tree": tree, "src": tree / "docs" if (tree / "docs/index.rst").exists() else None})
    out.append({
        "site": "paperboat",
        "title": "Paperboat",
        "kind": "platform",
        "repo": ORG + "paperboat",
        "description": "The platform: the Launcher, the paperboat CLI and paperboatd. Its user and technical manuals.",
        "versions": p_entries,
    })

    return out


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


def build_version(site: dict, ver: dict, out: Path, builder: Path, *args) -> tuple[bool, str]:
    """Every version is built with the current builder, so the whole org site wears one theme (the
    content stays the version's own). A version the current builder cannot build falls back to its own."""
    ok, log = build_site(site, ver, out, builder, *args)
    own = own_builder(ver)
    if not ok and own and own.resolve() != builder.resolve():
        shutil.rmtree(out, ignore_errors=True)
        ok, log = build_site(site, ver, out, own, *args)
    return ok, log


def build_site(
    site: dict,
    ver: dict,
    out: Path,
    builder: Path,
    engine: str,
    url: str,
    versions_json: str,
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
    res = subprocess.run(cmd, capture_output=True, text=True)   # PB_ORG_URL: main() sets it from --org-url
    return res.returncode == 0, (res.stdout + res.stderr)[-4000:]


def pick_engine(version: str, default_engine: str, engines_dir: Path | None) -> str:
    if engines_dir:
        cand = engines_dir / safe_dir_name(version) / "paperboat-catalog"
        if cand.exists():
            return str(cand)
    return default_engine


REBRAND_APPS = ("simplicial", "articula", "julix", "malachite")  # their own accent and tile (the rebrand)


def card(s: dict) -> str:
    esc = html.escape
    app = s["site"].removeprefix("apps/")
    app = app if s["site"].startswith("apps/") and app in REBRAND_APPS else ""
    href = f"{s['site']}/{s.get('start', '')}" if s.get("status") in ("ok", "stale") else s["repo"]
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
    if s.get("builtin"):
        meta.append("built in")
    for r in s.get("requires", []):
        meta.append(f"needs {esc(r)}")
    if s.get("port"):
        meta.append(f"port {s['port']}")
    built_vers = [v for v in s.get("versions", []) if v.get("status") in ("ok", "stale")]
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


def _tile(name: str) -> str:
    """An app's tile before its name, or the name alone for anything else ("Every app")."""
    a = name.lower()
    return (f'<img src="/_hub/tiles/{a}.png" alt="" width="20" height="20">' if a in APPS else "") + html.escape(name)


def connect_map(app: str, x: dict) -> str:
    """Malachite's map of the apps: the drawn graph (pages/<app>/<svg>, inline so it takes the page's tokens; hidden
    on phones and from screen readers), the same edges as a list everyone gets, then one chain walked through."""
    esc = html.escape
    svg = (PAGES / app / x["svg"]).read_text()
    edges = "".join(
        f'<li><span class="ends">{_tile(e["from"])}<span aria-label="to"> → </span>{_tile(e["to"])}</span>'
        f'<b>{esc(e["what"])}</b><p>{esc(e["text"])}</p></li>' for e in x["edge"])
    steps = "".join(f'<li><h4>{esc(s["title"])}</h4><p>{esc(s["text"])}</p></li>' for s in x["step"])
    return (f'<div class="intro"><p>{esc(x["intro"])}</p></div>'
            f'<figure class="map"><div class="graph">{svg}</div>'
            f'<figcaption class="sr">What travels between the apps, listed below.</figcaption></figure>'
            f'<ul class="edges" aria-label="What travels between the apps">{edges}</ul>'
            f'<h3 class="chain-h">{esc(x["example"])}</h3><ol class="chain">{steps}</ol>'
            + (f'<p class="limits">{esc(x["limits"])}</p>' if x.get("limits") else "")
            + (f'<div class="shot"><img class="lt" src="{esc(x["shot"])}-light.webp" alt="{esc(x["example"])}" loading="lazy">'
               f'<img class="dk" src="{esc(x["shot"])}-dark.webp" alt="{esc(x["example"])}" loading="lazy"></div>' if x.get("shot") else
               f'<div class="shot empty todo" role="img" aria-label="Screenshot to come"><span>Screenshot to come: {esc(x["todo"])}</span></div>'
               if x.get("todo") else ""))


def works_strip(x: dict) -> str:
    """The short strip on an app's page that names the apps it works with and links to Malachite's map of them."""
    tiles = "".join(f'<img src="/_hub/tiles/{a.lower()}.png" alt="{html.escape(a)}" width="40" height="40">' for a in x["apps"])
    return (f'<section aria-labelledby="works"><h2 id="works">Works with</h2><div class="works"><div class="wt">{tiles}</div>'
            f'<p>{html.escape(x["text"])}</p><a class="more" href="/malachite/#together">See how the apps connect</a></div></section>')


def app_page(app: str, release=None) -> str:
    """An app's page at /<app>/: pages/app.html filled from pages/<app>.toml (what it is, from its README
    and manual), as of `release` (gate: paperboat's tag, or {repository: tag}). Every value is text; the template
    holds all the markup."""
    c = gate(tomllib.loads((PAGES / f"{app}.toml").read_text()), release)
    esc = html.escape
    if c.get("screenshot"):
        shot = ('<div class="shot"><img class="lt" src="light.webp" alt="{0} in light mode">'
                '<img class="dk" src="dark.webp" alt="{0} in dark mode"></div>').format(esc(c["label"]))
    elif any(f.get("shot") or f.get("todo") for f in c["feature"]):   # the features show the app
        shot = ""
    else:  # no screenshot yet: an empty window frame with the tile
        shot = '<div class="shot empty" role="img" aria-label="No screenshot yet"><img src="tile.png" alt=""></div>'
    fill = {
        "app": app,
        "label": esc(c["label"]),
        "line": esc(c["line"]),
        "shot": shot,
        "about": "".join(f"<p>{esc(p)}</p>" for p in c.get("about", [])),
        # how it differs from the tools people usually use for this: one card per tool, then where it stands
        "compare": "".join(f'<div class="feat"><h3>{esc(x["with"])}</h3><p>{esc(x["text"])}</p></div>' for x in c.get("compare", [])),
        "status": f'<p class="status">{esc(c["status"])}</p>' if c.get("status") else "",
        # a feature with a shot is shown large over its picture; one with todo, over an empty frame saying so
        "showcase": "".join(
            f'<div class="show"><div class="txt"><h3>{esc(f["title"])}</h3><p>{esc(f["text"])}</p></div>'
            + (f'<div class="shot"><img class="lt" src="{esc(f["shot"])}-light.webp" alt="{esc(f["title"])}" loading="lazy">'
               f'<img class="dk" src="{esc(f["shot"])}-dark.webp" alt="{esc(f["title"])}" loading="lazy"></div></div>' if f.get("shot") else
               f'<div class="shot empty todo" role="img" aria-label="Screenshot to come"><span>Screenshot to come: {esc(f["todo"])}</span></div></div>')
            for f in c["feature"] if f.get("shot") or f.get("todo")),
        # how it works with the other apps: the map of what travels between them (connect), then a card per app,
        # each over its own picture (or an empty frame saying which); an app without them links to that map (works)
        "together": works_strip(c["works"]) if c.get("works") else "" if not c.get("together") else (
            '<section aria-labelledby="together"><h2 id="together">With the other apps</h2>'
            + (connect_map(app, c["connect"]) if c.get("connect") else "") + '<div class="duo">'
            + "".join(f'<div class="feat"><h3>{esc(x["app"])}</h3><p>{esc(x["text"])}</p>'
                      + (f'<div class="shot"><img class="lt" src="{esc(x["shot"])}-light.webp" alt="{esc(x["app"])} with {esc(c["label"])}" loading="lazy">'
                         f'<img class="dk" src="{esc(x["shot"])}-dark.webp" alt="{esc(x["app"])} with {esc(c["label"])}" loading="lazy"></div></div>' if x.get("shot") else
                         f'<div class="shot empty todo" role="img" aria-label="Screenshot to come"><span>Screenshot to come: {esc(x["todo"])}</span></div></div>')
                      for x in c["together"])
            + '</div></section>'),
        "features": "".join(f'<div class="feat"><h3>{esc(f["title"])}</h3><p>{esc(f["text"])}</p></div>' for f in c["feature"] if not (f.get("shot") or f.get("todo"))),
        "tags": "".join(f"<i>{esc(t)}</i>" for t in c["tags"]),
        "runs": esc(c["runs"]),
        "note": f'<p class="note">{esc(c["note"])}</p>' if c.get("note") else "",
        "steps": "".join(f'<li><h3>{esc(x["title"])}</h3><pre>{esc(x["code"])}</pre><p>{esc(x["text"])}</p></li>' for x in c["step"]),
        "getting_started": esc(c.get("getting_started", "")),
    }
    out = (PAGES / "app.html").read_text()
    for k, v in fill.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def download_page(release=None) -> str:
    """/download/: pages/download.html (the Launcher, the newest release's packages) in app.html's chrome, as
    of `release` (gate_html)."""
    chrome = (PAGES / "app.html").read_text()
    head, rest = chrome.split('<main class="wrap">', 1)
    out = head + gate_html((PAGES / "download.html").read_text(), release) + rest.split("</main>", 1)[1]
    fill = {"app": "paperboat", "label": "Download", "line": "Download the Paperboat Launcher and the paperboat CLI."}
    for k, v in fill.items():
        out = out.replace("{{" + k + "}}", v)
    return out.replace('<a href="/#apps" aria-current="page">Apps</a>', '<a href="/#apps">Apps</a>').replace(
        '<a href="/download/">Download</a>', '<a href="/download/" aria-current="page">Download</a>', 1)


def hub(all_sites: list[dict], built: str) -> str:
    groups = [
        ("Platform", "the Launcher, the CLI and paperboatd", lambda s: s["kind"] == "platform"),
        ("Apps", "paperboat app open <name>", lambda s: s["kind"] == "app"),
        ("Toolkits", "Simplicial's blocks by package", lambda s: s["kind"] == "toolkit"),
        ("Libraries", "what the apps build on", lambda s: s["kind"] == "library"),
    ]
    body = ""
    for name, note, pick in groups:
        members = [s for s in all_sites if pick(s)]
        if not members:
            continue
        body += (
            f'<section><div class="sect-h"><h2>{name}</h2><span>{len(members)} · {html.escape(note)}</span><hr></div>'
            f'<div class="grid">{"".join(card(s) for s in members)}</div></section>'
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--engine", help="paperboat-catalog, built with every optional toolkit")
    ap.add_argument("--engines-dir", type=Path, help="optional directory of per-version <ver>/paperboat-catalog binaries")
    ap.add_argument("--fetch", action="store_true", help="clone/fetch repositories and tracked git refs, then exit")
    ap.add_argument("--previous", type=Path, help="the last deploy, for failed sites and cached immutable tags")
    ap.add_argument("--org-url", default=SITE_ORG_URL, help="base URL where the site is served")
    ap.add_argument("--include-prereleases", action="store_true", help="include v*-alpha/rc tags even when stable tags exist")
    ap.add_argument("--max-tags", type=int, default=0, help="maximum release tags per repository (0 = all)")
    ap.add_argument("--reuse-tags", action="store_true", help="reuse immutable tag builds from --previous when commit and versions match")
    ap.add_argument("--local", type=Path, help="build the repositories checked out here (their HEAD as dev), cloning the rest")
    ap.add_argument("--dev-only", action="store_true", help="build dev only: no release branch or tags")
    args = ap.parse_args()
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
        return 0
    if not (args.out and args.engine):
        ap.error("--out and --engine are needed to build")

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

        # Pick the default version to expose at `/<site>/` (release > latest tag > dev), preferring one with docs.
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
                if s["site"].startswith("apps/") and (root_dest / "getting_started.html").exists():
                    s["start"] = "getting_started.html"   # an app's docs open on its Getting started (docs/site/pbstart.py)
            else:
                print(f"{s['site']:32} readme")
        s["versions"] = built_versions

    built = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC")
    keys = ("site", "title", "kind", "description", "repo", "version", "channel", "commit", "status", "help", "builtin", "requires", "port", "blocks_count", "versions")
    serialized_sites = [{k: s[k] for k in keys if s.get(k) not in (None, "", [])} for s in all_sites]
    (args.out / "sites.json").write_text(json.dumps(serialized_sites, indent=1))
    (args.out / "versions.json").write_text(json.dumps({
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
    shutil.copy(HERE / "landing.html", args.out / "index.html")   # the landing; built in the design hub's rebrand/apps/site
    (args.out / "docs").mkdir(exist_ok=True)
    (args.out / "docs/index.html").write_text(hub(all_sites, built))

    static_root = DOCS / "_static"
    shutil.copytree(static_root / "fonts", args.out / "_hub/fonts")
    shutil.copy(static_root / "tokens.css", args.out / "_hub/tokens.css")   # generated from paperboat-ui
    if (static_root / "tiles").exists():
        shutil.copytree(static_root / "tiles", args.out / "_hub/tiles")
    # Each app's page at /<app>/ (the landing's cards open it; its Docs links open /apps/<app>/getting_started.html), and /download/,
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
    (args.out / "download/index.html").write_text(download_page(release))
    (args.out / ".nojekyll").touch()  # Sphinx's _static and _images folders
    print(f"{len(all_sites)} sites, {failed} failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
