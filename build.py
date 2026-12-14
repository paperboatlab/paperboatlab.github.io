#!/usr/bin/env python3
"""Build the org's docs site: every repository's docs across tracked git versions, under one domain.

    python3 build.py --work WORK --fetch                 # clone/fetch what the manifests name
    python3 build.py --work WORK --out OUT --engine paperboat-catalog [--previous PREV]

site.sh runs both, with the catalog tool built in between, and serves the result: the pipeline runs it too.

WORK holds a Simplicial checkout (WORK/simplicial: the engine and its built-in toolkits); every other
repository is cloned next to it from the platform's manifests (toolkits.toml, apps.toml), so this
repository keeps no list of its own. Versions for every repository are tracked directly from git refs
(`v*` release tags, and `dev`; a `release` branch stands in for the newest tag it contains, so a docs fix made
after a release reaches that release's pages). Each site/version is built by docs/site/build.py (here, with its
theme in docs/_static) into OUT/<site>/<version>/, and each site's default version (the newest release, from the
`release` branch when it holds it, > dev) is also served
at OUT/<site>/ for backwards-compatible links and Help lookups.

An app version whose docs/ is a Malachite hub (it has .malachite/) is exported by Malachite reader's site export
(`malachite hub site`, the release MALACHITE names) into OUT/docs/<app>/<version>/ instead (build_hub).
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
# The Malachite release that exports the docs hubs, as the apps' CI pins it (Malachite's hub-site action at the same
# tag): a bump is this line. --fetch downloads its tarball into WORK/malachite-release/; --malachite takes another.
MALACHITE = "v0.7.0"
MALACHITE_URL = "https://github.com/paperboatlab/malachite/releases/download/{tag}/malachite-{version}.tar.gz"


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
    """Discover tracked git versions for `repo`: its `v*` tags, newest first, then `dev`.

    A `release` branch (the newest release with the docs fixes made since: README, "Release branches") is that
    release's version: it is named for the newest `v*` tag it contains and stands in that tag's place, so the
    switcher lists each version once and the tag's pages carry the fixes. A `release` branch with no tag in it is
    listed first, as "release"."""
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
                "design": (docs / "index.rst").exists() and on_design(docs),
                # F1 without the design: help ids exported, no section marked (help_redirects)
                "help_ids": (docs / "index.rst").exists() and bool(help_id_files(docs)),
                # docs/ a Malachite hub: exported at /docs/<app>/<version>/ only (build_hub)
                **({"hub": docs} if is_hub(docs) else {}),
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
        docs = tree / "docs"
        p_entries.append({**v, "tree": tree, "src": docs if (docs / "index.rst").exists() else None,
                          # F1 (/docs/paperboat/<version>/, build_design_docs): the CLI's and the Launcher's help ids
                          "design": (docs / "index.rst").exists() and on_design(docs),
                          "help_ids": (docs / "index.rst").exists() and bool(help_id_files(docs)),
                          # docs/ a Malachite hub: exported at /docs/paperboat/<version>/ only (build_hub)
                          **({"hub": docs} if is_hub(docs) else {})})
    out.append({
        "site": "paperboat",
        "title": "Paperboat",
        "kind": "platform",
        "repo": ORG + "paperboat",
        "description": "The platform: the Launcher, the paperboat CLI and paperboatd. Its user and technical manuals.",
        "versions": p_entries,
    })

    return out


def is_hub(docs: Path) -> bool:
    """Whether a docs folder is a Malachite hub (it has .malachite/), read in Malachite reader: its version is exported
    by `malachite hub site` (build_hub), not built by Sphinx."""
    return (docs / ".malachite").is_dir()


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
    """Every version is built with the current builder, so the whole org site wears one theme (the
    content stays the version's own). A version the current builder cannot build falls back to its own."""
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
    # PB_ORG_URL, PB_DOCS_NAV, PB_PLATFORM_REF, PB_SEARCH_INDEX: main() sets them for every site; env: this build's own
    res = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **(env or {})})
    return res.returncode == 0, (res.stdout + res.stderr)[-4000:]


def pick_engine(version: str, default_engine: str, engines_dir: Path | None) -> str:
    if engines_dir:
        cand = engines_dir / safe_dir_name(version) / "paperboat-catalog"
        if cand.exists():
            return str(cand)
    return default_engine


def help_id_files(docs: Path) -> list[Path]:
    """The help ids a docs folder exports: export/help-ids.json, and export/<name>/help-ids.json for each program of a
    repository that has several (the platform's paperboat/, the CLI, and launcher/, the Launcher), as one set."""
    return [p for p in [docs / "export/help-ids.json", *sorted((docs / "export").glob("*/help-ids.json"))] if p.exists()]


def exported_ids(docs: Path) -> list[dict]:
    seen = {}
    for path in help_id_files(docs):
        for entry in json.loads(path.read_text()).get("ids", []):
            seen.setdefault(entry["id"], entry)
    return list(seen.values())


def on_design(docs: Path | None) -> bool:
    """Whether a docs folder is written to the docs design (docs-design.md): it exports its help ids
    (help_id_files) and marks the sections that document them (help-id, or pb-reference's messages). Such a
    version is published at /docs/<app>/<version>/ too, and its main at /docs/<app>/next/; one from before the design
    is published at /apps/<app>/ only."""
    if not docs or not help_id_files(docs):
        return False
    marks = re.compile(r"^\s*\.\. (help-id::|pb-reference:: *messages)", re.M)
    return any(marks.search(f.read_text(errors="replace")) for f in docs.rglob("*.rst"))


SECTION = re.compile(r'<section id="([^"]+)">\s*<h([1-6])[^>]*>(.*?)</h\2>', re.S)


def heading_key(text: str) -> str:
    """A title as help_redirects compares it: no markup, no (…) aside, no ellipsis, lower case."""
    text = re.sub(r'<a class="headerlink".*?</a>', "", text, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"\([^)]*\)", "", text).replace("…", "").replace("...", "")
    return re.sub(r"\s+", " ", text).strip(" .:").lower()


def help_redirects(src: Path, out: Path, base: str, messages: str = "", keep: bool = False) -> int:
    """F1 for docs not yet on the design: an app whose docs export help ids (help_id_files) but mark no section
    with help-id still gets help/<id>.html, each leading to the best page for its id, so the app's F1 and Learn more
    land in its docs. The best page: a section titled as the id (its title, or its name in words), on a user manual
    page first; else, for a panel, page or dialog, the user manual page; else the start page. Never a page that is
    only a contents list (a toctree page). A kit.msg.* id goes to the platform's Messages page when there is one.
    help.json gets the map too, as the design's build writes it. keep (the platform's docs, which mark their ids
    over time): the ids the build gave a page already keep it, and only the others are written. Returns the number of
    redirects written."""
    ids = exported_ids(src)
    if keep:
        ids = [e for e in ids if not (out / "help" / f"{e['id']}.html").exists()]
    pages = []
    for page in sorted(out.rglob("*.html")):
        rel = page.relative_to(out).as_posix()
        if rel.split("/")[0] in {"_static", "_sources", "help", "blocks"} or rel in {"genindex.html", "search.html"}:
            continue
        rst = src / (rel.removesuffix(".html") + ".rst")
        if not rst.exists() or contents_only(rst.read_text(errors="replace")):
            continue
        pages.append((rel, SECTION.findall(page.read_text(errors="replace"))))
    manual = lambda rel: "user" in rel.lower()   # user_manual.html, user/…
    pages.sort(key=lambda p: not manual(p[0]))
    eligible = {rel for rel, _ in pages}
    start = start_page(out) or ("index.html" if "index.html" in eligible else next((rel for rel, _ in pages), "index.html"))
    manual_page = next((rel for rel, _ in pages if manual(rel) and rel.endswith("index.html")), "") or \
        next((rel for rel, _ in pages if manual(rel)), "")
    targets = {}
    for entry in ids:
        hid, title, kind = entry["id"], entry.get("title", ""), entry.get("kind", "")
        keys = {k for k in (heading_key(title), heading_key(hid.rsplit(".", 1)[-1].replace("-", " "))) if k}
        hit = next(((rel, anchor, level) for rel, sections in pages for anchor, level, text in sections
                    if heading_key(text) in keys), None)
        if hit:
            rel, anchor, level = hit
            targets[hid] = f"../{rel}" + ("" if level == "1" else f"#{anchor}")
        elif hid.startswith("kit.") and messages:
            targets[hid] = messages
        elif kind in ("panel", "page", "dialog") and manual_page:
            targets[hid] = f"../{manual_page}"
        else:
            targets[hid] = f"../{start}"
    titles = {e["id"]: e.get("title") or e["id"] for e in ids}
    (out / "help").mkdir(exist_ok=True)
    for hid, href in targets.items():
        (out / "help" / f"{hid}.html").write_text(redirect_page(href, titles[hid]))
    hj = out / "help.json"
    if hj.exists():
        data = json.loads(hj.read_text())
        mine = {i: h if h.startswith("http") else base + h.removeprefix("../") for i, h in targets.items()}
        data["help_ids"] = dict(sorted(({**data.get("help_ids", {}), **mine} if keep else mine).items()))
        hj.write_text(json.dumps(data, ensure_ascii=False))
    return len(targets)


def contents_only(rst: str) -> bool:
    """Whether a page is only a contents list: its title and a toctree, with no text of its own."""
    body, in_toc = [], False
    for line in rst.splitlines():
        if line.startswith(".. toctree::"):
            in_toc = True
        elif in_toc and (not line.strip() or line[:1].isspace()):
            continue
        else:
            in_toc = False
            body.append(line)
    text = [ln for ln in body if ln.strip() and not re.fullmatch(r"([=\-~^\"'`#*+])\1+", ln.strip())]
    return ".. toctree::" in rst and len(text) <= 1


HREF = re.compile(r'<meta http-equiv="refresh" content="0; url=([^"]+)"')


def launcher_help(src: Path, built: Path, out: Path, url: str, name: str, org_url: str) -> int:
    """The Launcher's F1 and Learn more open /docs/launcher/<version>/help/<id>.html: the Launcher has no docs site of
    its own, so each of its help ids (export/launcher/help-ids.json) leads to the section of the Paperboat docs built
    at `built` (served at `url`) that its help/<id>.html leads to. /docs/launcher/ and /docs/launcher/<version>/ lead
    to the Paperboat docs. Returns the number of help pages written."""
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


def legacy_dev(built: Path, out: Path, url: str) -> int:
    """When the platform's main is a hub, /paperboat/dev/ is no longer built by Sphinx; apps' released docs link its
    pages (Malachite's and Articula's `/paperboat/dev/user/screenshots.html`). Each page of the hub's export built at
    `built` (served at `url`, /docs/paperboat/next/) gets a page at its old address leading to it. Returns the number
    written."""
    root = out / "paperboat/dev"
    n = 0
    for page in sorted(built.rglob("*.html")):
        rel = page.relative_to(built).as_posix()
        if rel.split("/")[0] in {"reader", "help"}:
            continue
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(redirect_page(url + ("" if rel == "index.html" else rel), "Paperboat docs"))
        n += 1
    return n


def release_name(version: str) -> str:
    """A release tag as the apps name the version (/docs/<app>/0.4.0/, what F1 opens): v0.4.0 is 0.4.0."""
    return version.removeprefix("v")


DOCS_NAV = (("paperboat", "Paperboat"), ("malachite", "Malachite"), ("julix", "Julix"), ("articula", "Articula"),
            ("simplicial", "Simplicial"), ("develop", "Develop"))


def docs_nav(all_sites: list[dict], org_url: str) -> list[dict]:
    """The docs' top bar (docs-design §2): the platform, each app and Develop, each to its docs. One with no docs
    yet is left out, never linked to an empty page."""
    by_key = {s["site"].removeprefix("apps/"): s for s in all_sites}
    nav = []
    for key, title in DOCS_NAV:
        s = by_key.get(key)
        tags = design_versions(s["versions"])[1] if s else []
        if tags and tags[0].get("hub"):   # its newest release is a hub: /docs/<app>/ leads to it
            nav.append({"key": key, "title": title, "url": f"{org_url}docs/{key}/"})
            continue
        chosen = default_version([v for v in s["versions"] if v.get("src") is not None]) if s else None
        if chosen:
            start = next((f"{p}.html" for p in ("getting-started", "getting_started") if (chosen["src"] / f"{p}.rst").exists()), "")
            nav.append({"key": key, "title": title, "url": f"{org_url}{s['site']}/{start if s['site'].startswith('apps/') else ''}"})
    return nav


# What every app shares is documented once, on the platform's reference pages (pbref's pb_platform_ref): the page
# for each kind, where the platform's docs have it (the design's reference/, or the user manual's page before it).
PLATFORM_REF = {"keys": ("reference/shortcuts", "user/shortcuts"), "commands": ("reference/commands",),
                "settings": ("reference/settings", "user/settings"), "messages": ("reference/messages", "user/messages-launcher")}


def platform_ref(all_sites: list[dict], org_url: str) -> dict:
    platform = next((s for s in all_sites if s["site"] == "paperboat"), None)
    chosen = default_version([v for v in platform["versions"] if v.get("src") is not None]) if platform else None
    if not chosen:
        return {}
    out = {}
    for kind, pages in PLATFORM_REF.items():
        page = next((p for p in pages if (chosen["src"] / f"{p}.rst").exists()), None)
        if page:
            out[kind] = f"{org_url}paperboat/{page}.html"
    return out


def search_index(out: Path, all_sites: list[dict], org_url: str) -> dict:
    """One index over the whole site, in two schemas in one file (/_hub/search.json):
    - `items`, for the Sphinx docs' top bar search (docs/_static/pbsearch.js): every site's default version, and each
      app's unreleased docs (/docs/<app>/next/), from their help.json, and a hub's pages (next and its newest release);
    - `schema` and `pages`, the merged search Malachite reader's search reads (`malachite hub site --search`,
      malachite-reader-search/1): each guide's pages, with its `guide`, `version` and `url`; from a hub's
      reader/search.json, and from a Sphinx build's help.json, its sections gathered by page."""
    items, pages = [], []
    for s in all_sites:
        key = guide_key(s)
        hubs = [d for d in s.get("docs", []) if d.get("hub") and d.get("search") and (out / d["search"]).exists()]
        hubs = [d for d in hubs if d["version"] == "next"] + [d for d in hubs if d["version"] != "next"][:1]
        bundles = [(s.get("help"), s["title"], release_name(s.get("version", "")))] + [
            (d.get("help"), f"{s['title']} · {d['version']}", d["version"])
            for d in s.get("docs", []) if d.get("version") == "next" and not d.get("hub")]
        for help_path, label, version in bundles:
            if not help_path or not (out / help_path).exists():
                continue
            by_page: dict[str, dict] = {}
            for i in json.loads((out / help_path).read_text())["items"]:
                items.append({"title": i["title"], "page": i["page"], "url": i["url"], "summary": i["summary"], "site": label})
                page = i.get("id", i["url"]).split("#")[0]
                entry = by_page.setdefault(page, {"page": page, "title": i["page"], "headings": [], "text": "",
                                                  "url": i["url"].split("#")[0], "guide": key, "version": version})
                if "#" in i.get("id", ""):
                    entry["headings"].append(i["title"])
                entry["text"] = (entry["text"] + " " + i["summary"]).strip()
            pages += by_page.values()
        for d in hubs:
            for pg in json.loads((out / d["search"]).read_text()).get("pages", []):
                url = f"{org_url}{d['url']}{pg['url']}"
                pages.append({**pg, "url": url, "guide": key, "version": d["version"]})
                items.append({"title": pg["title"], "page": pg["title"], "url": url, "summary": pg.get("text", "")[:200],
                              "site": f"{s['title']} · {d['version']}" if d["version"] == "next" else s["title"]})
    return {"items": items, "schema": "malachite-reader-search/1", "pages": pages}


LINK_ATTR = re.compile(r'\s(?:href|src)="([^"]*)"')
ID_ATTR = re.compile(r'\s(?:id|name)="([^"]*)"')
BASE_TAG = re.compile(r'<base href="([^"]*)"')
XREF = re.compile(r'<a class="[^"]*\bpb-xref\b[^"]*" href="([^"]*)"')
XREF_NOTE = " (a :pb: link: a page still to be written)"
HUB_XREF_NOTE = " (a hub's pb: link into another guide: a page still to be written)"


def hub_roots(out: Path) -> tuple[str, ...]:
    """The folders of the site a hub's export fills (/docs/<app>/<version>/), from sites.json."""
    entries = json.loads((out / "sites.json").read_text()) if (out / "sites.json").exists() else []
    return tuple(d["url"] for e in entries for d in e.get("docs", []) if d.get("hub"))


def hub_xref(page: str, link: str, org_url: str, roots: tuple[str, ...]) -> bool:
    """A link from a hub's export into another guide (a pb: link, which the export writes as a plain link to the page
    on the site, so it can't carry pbxref's class): never fails, as a :pb: link doesn't."""
    root = next((r for r in roots if page.startswith(r)), None)
    if not root or not link.startswith(org_url):
        return False
    guide = "/".join(root.split("/")[:2]) + "/"   # docs/julix/
    return not link[len(org_url):].startswith(guide)


def check_links(out: Path, org_url: str) -> list[tuple[str, str, str]]:
    """Every link from one built page to another in the site, with its #anchor: (page, link, what is wrong).
    Links leaving the site aren't followed."""
    out = out.resolve()
    roots = hub_roots(out)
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
        xrefs = {html.unescape(m) for m in XREF.findall(text)}   # :pb: links (docs/site/pbxref.py): never fail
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
            if target.is_dir():
                target = target / "index.html"
            try:
                target.relative_to(out)
            except ValueError:
                broken.append((rel_page, link, "leads outside the site"))
                continue
            why = ("no such page" if not target.exists() else
                   f"no #{frag} on that page" if frag and target.suffix == ".html" and not has_id(target, urllib.request.url2pathname(frag))
                   else "")
            if why:
                note = XREF_NOTE if link in xrefs else HUB_XREF_NOTE if hub_xref(rel_page, link, org_url, roots) else ""
                broken.append((rel_page, link, why + note))
    return broken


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
        # a section a page has nothing for (no compare and no status, no runs line and no tags, no steps) isn't there
        "differs": "" if not (c.get("compare") or c.get("status")) else (
            '<section aria-labelledby="differs"><h2 id="differs">Compared with other tools</h2><div class="feats cmp">'
            + "".join(f'<div class="feat"><h3>{esc(x["with"])}</h3><p>{esc(x["text"])}</p></div>' for x in c.get("compare", []))
            + '</div>' + (f'<p class="status">{esc(c["status"])}</p>' if c.get("status") else "") + '</section>'),
        # the heading over the intro and the showcase: "What you do with it", or heading = "" for none
        "does_h": f'<h2 id="does">{esc(c.get("heading", "What you do with it"))}</h2>' if c.get("heading", "x") else "",
        "does_label": ' aria-labelledby="does"' if c.get("heading", "x") else "",
        # a feature with a shot is shown large over its picture; one with todo, over an empty frame saying so
        "showcase": "".join(
            f'<div class="show"><div class="txt">' + (f'<p class="part">{esc(f["part"])}</p>' if f.get("part") else "")
            + f'<h3>{esc(f["title"])}</h3><p>{esc(f["text"])}</p></div>'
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
        # what isn't there yet, after what it does: a [[coming]] list (text), each gated like any table
        "coming": "" if not c.get("coming") else (
            '<section aria-labelledby="coming"><h2 id="coming">Coming</h2><ul class="coming">'
            + "".join(f'<li>{esc(x["text"])}</li>' for x in c["coming"]) + '</ul></section>'),
        "features": "".join(f'<div class="feat"><h3>{esc(f["title"])}</h3><p>{esc(f["text"])}</p></div>' for f in c["feature"] if not (f.get("shot") or f.get("todo"))),
        "runs": "" if not (c.get("runs") or c.get("tags")) else (
            '<section' + (' aria-labelledby="runs"><h2 id="runs">What it runs</h2>' if c.get("runs") else ' aria-label="Tags">')
            + '<div class="runs"><div class="tags">' + "".join(f"<i>{esc(t)}</i>" for t in c.get("tags", [])) + '</div>'
            + (f'<p>{esc(c["runs"])}</p>' if c.get("runs") else "") + '</div></section>'),
        "start": "" if not c.get("step") else (
            '<section aria-labelledby="start"><h2 id="start">Get started</h2>' + (f'<p class="note">{esc(c["note"])}</p>' if c.get("note") else "")
            + f'<p class="note">Apps install into Paperboat: <a href="/download/">download the Launcher</a>, then press Install on {esc(c["label"])}\'s card on its Apps page, or use the commands below.</p><ol class="steps">'
            + "".join(f'<li><h3>{esc(x["title"])}</h3><pre>{esc(x["code"])}</pre><p>{esc(x["text"])}</p></li>' for x in c["step"])
            + f'</ol>\n    <a class="more" href="/apps/{app}/{esc(c.get("getting_started", ""))}">Read the getting started</a></section>'),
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


def redirect_page(href: str, title: str) -> str:
    esc = html.escape
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{esc(title)}</title>\n'
            f'<meta http-equiv="refresh" content="0; url={esc(href)}">\n'
            f'<script>location.replace({json.dumps(href)} + location.hash);</script>\n</head>\n'
            f'<body><p><a href="{esc(href)}">{esc(title)}</a></p></body>\n</html>\n')


def start_page(folder: Path) -> str:
    """The page an app's docs open on: Getting started (docs/site/pbstart.py), else the index."""
    return next((p for p in ("getting-started.html", "getting_started.html") if (folder / p).exists()), "")


def design_versions(versions: list[dict]) -> tuple[list[dict], list[dict]]:
    """The versions published at /docs/<app>/: main as next (at most one) and each release tag, each on the design, a
    hub, or exporting help ids without the design (F1's pages: help_redirects)."""
    docs = lambda v: v.get("design") or v.get("help_ids") or v.get("hub")
    return [v for v in versions if docs(v) and v["channel"] == "dev"][:1], [v for v in versions if docs(v) and v.get("tag")]


def guide_key(s: dict) -> str:
    """A site's guide, as a pb: link names it: julix for apps/julix, paperboat for the platform."""
    return s["site"].removeprefix("apps/")


def reader_guides(all_sites: list[dict], org_url: str) -> dict:
    """What a hub's export is told of the other guides, from the platform's apps.toml (sites): `guides`, each guide's
    base URL for a next build and for a release build (`malachite hub site --guides`: a pb: link into another guide
    goes there), and `versions`, the site's list of guides and versions (malachite-reader-versions/1, the reader's
    version picker and guide switcher, `--site`), written into OUT/versions.json beside the site's own keys. Malachite
    takes only https addresses in the guides file: a build served elsewhere (site.sh's http://localhost:8000/) links
    the other guides on paperboatlab.org."""
    base = org_url if org_url.startswith("https://") else SITE_ORG_URL
    nxt, rel, listed = {}, {}, []
    by_key = {guide_key(s): s for s in all_sites if s["kind"] in ("app", "platform")}
    order = [k for k, _ in DOCS_NAV if k in by_key] + [k for k in by_key if k not in dict(DOCS_NAV)]   # the top bar's
    for key in order:
        s = by_key[key]
        nexts, tags = design_versions(s["versions"])
        default = f"{base}{s['site']}/"   # docs from before the design: /apps/<app>/ (the default version)
        newest = f"{base}docs/{key}/{release_name(tags[0]['version'])}/" if tags else None
        nxt[key] = f"{base}docs/{key}/next/" if nexts else newest or default
        rel[key] = newest or default
        versions = ([{"id": "next", "unreleased": True, "url": f"{org_url}docs/{key}/next/"}] if nexts else []) + [
            {"id": release_name(t["version"]), "url": f"{org_url}docs/{key}/{release_name(t['version'])}/",
             "note": "newest" if i == 0 and t.get("hub") else "older site" if not t.get("hub") else ""}
            for i, t in enumerate(tags)] + [
            {"id": release_name(v["version"]), "url": f"{org_url}{s['site']}/{v['version']}/", "note": "older site"}
            for v in s["versions"] if v.get("tag") and v not in tags and v.get("src") is not None]
        if versions:
            listed.append({"id": key, "name": s["title"], "versions": [{k: x for k, x in v.items() if x != ""} for v in versions]})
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


def build_design_docs(s: dict, versions: list[dict], out: Path, org_url: str, builder: Path, engine: str,
                      previous: Path | None, malachite: Path | None = None, guides: dict | None = None) -> int:
    """An app's docs written to the design, at /docs/<app>/<version>/ (each release tag on the design) and
    /docs/<app>/next/ (its main, marked unreleased), beside today's /apps/<app>/, which stay as they are and stay the
    default: /docs/<app>/ leads to the newest release on the design, else to /apps/<app>/. Records them in s["docs"];
    returns the number that failed. The platform's docs the same way, at /docs/paperboat/ beside /paperboat/, from
    0.6.0, whose CLI and Launcher open them on F1; with the Launcher's help pages at /docs/launcher/ (launcher_help).
    A version whose docs/ is a Malachite hub is exported by Malachite (build_hub), with `guides` (each build kind's
    guides file, next and release) for its links into the other guides."""
    app = s["site"].removeprefix("apps/")
    platform = s["kind"] == "platform"
    nexts, tags = design_versions(versions)
    if not nexts and not tags:
        return 0
    root = f"docs/{app}/"
    current = f"{org_url}{s['site']}/{s.get('start', '')}"   # today's docs, the default (/apps/<app>/)
    picker = ([{"version": "next", "url": f"{org_url}{root}next/"}] if nexts else []) + [
        {"version": release_name(v["version"]), "url": f"{org_url}{root}{release_name(v['version'])}/"} for v in tags] + [
        {"version": release_name(v["version"]), "url": f"{org_url}{s['site']}/{v['version']}/"}
        for v in versions if v.get("tag") and v not in tags and v.get("src") is not None]
    failed = 0
    s["docs"] = []
    for name, v in [("next", n) for n in nexts] + [(release_name(t["version"]), t) for t in tags]:
        dest = out / root / name
        hub = bool(v.get("hub"))
        if hub:
            ok, log = build_hub(v, name, dest, malachite, (guides or {}).get("next" if name == "next" else "release"),
                                org_url)
        else:
            env = {"PB_UNRELEASED": current} if name == "next" else {}
            ok, log = build_version(s, {**v, "version": name}, dest, builder, engine, f"{org_url}{root}{name}/",
                                    json.dumps(picker), env=env)
        status = "ok"
        if ok and not hub and (platform or not v.get("design")):   # the platform marks its ids over time: the rest, to the best page
            help_redirects(v["src"], dest, f"{org_url}{root}{name}/",
                           json.loads(os.environ.get("PB_PLATFORM_REF") or "{}").get("messages", ""), keep=platform)
        if not ok:
            failed += 1
            print(f"::error title={root}{name} docs failed::{log}", file=sys.stderr)
            shutil.rmtree(dest, ignore_errors=True)
            prev = previous / root / name if previous else None
            if prev and (prev / ("reader/contents.json" if hub else "help.json")).exists():
                shutil.copytree(prev, dest)
                status = "stale"
            else:
                status = "failed"
        print(f"{root}{name:20} {status}")
        s["docs"].append({"version": name, "channel": "next" if name == "next" else "release", "ref": v["ref"],
                          "commit": v["commit"], "status": status, "url": f"{root}{name}/",
                          **({} if v.get("design") or hub else {"design": False}),
                          **({"hub": True} if hub else {}),
                          **({"search": f"{root}{name}/reader/search.json"} if (dest / "reader/search.json").exists() else {}),
                          **({"help": f"{root}{name}/help.json"} if (dest / "help.json").exists() else {}),
                          **({"start": start_page(dest)} if dest.exists() else {})})
        if platform and (dest / "help").is_dir():
            launcher_help(v.get("hub") or v["src"], dest, out, f"{org_url}{root}{name}/", name, org_url)
        if platform and hub and name == "next" and dest.is_dir():
            legacy_dev(dest, out, f"{org_url}{root}{name}/")
    released = [d for d in s["docs"] if d["channel"] == "release" and d["status"] != "failed"]
    target = f"{org_url}{released[0]['url']}{released[0].get('start', '')}" if released else current
    (out / root).mkdir(parents=True, exist_ok=True)
    (out / root / "index.html").write_text(redirect_page(target, f"{s['title']} docs"))
    if platform and (out / "docs/launcher").is_dir():
        (out / "docs/launcher/index.html").write_text(redirect_page(target, f"{s['title']} docs"))
    return failed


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
    ap.add_argument("--max-tags", type=int, default=0, help="maximum release tags per repository (0 = all)")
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
    # Every docs page's top bar, the platform's pages for what every app shares, and the one search's index.
    os.environ["PB_DOCS_NAV"] = json.dumps(docs_nav(all_sites, org_url))
    os.environ["PB_PLATFORM_REF"] = json.dumps(platform_ref(all_sites, org_url))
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
        versions = s["versions"]
        has_docs = [v for v in versions if v.get("src") is not None]
        # Build version switcher items only for versions that have docs.
        switcher_items = [
            {"version": v["version"], "url": f"{org_url}{s['site']}/{v['version']}/"}
            for v in has_docs
        ] + [  # an app's main on the docs design or a hub: its unreleased docs, at /docs/<app>/next/
            {"version": "next", "url": f"{org_url}docs/{s['site'].removeprefix('apps/')}/next/"}
            for v in design_versions(versions)[0]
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
                if s["site"].startswith("apps/") and start_page(root_dest):
                    s["start"] = start_page(root_dest)   # an app's docs open on its Getting started (docs/site/pbstart.py)
            else:
                print(f"{s['site']:32} readme")
        s["versions"] = built_versions
        if s["kind"] in ("app", "platform"):
            failed += build_design_docs(s, versions, args.out, org_url, fallback_builder,
                                        pick_engine("dev", args.engine, args.engines_dir), args.previous, malachite, guides)
    shutil.rmtree(guides_dir, ignore_errors=True)

    built = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC")
    keys = ("site", "title", "kind", "description", "repo", "version", "channel", "commit", "status", "help", "builtin", "requires", "port", "blocks_count", "versions", "docs")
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
    shutil.copy(HERE / "landing.html", args.out / "index.html")   # the landing; built in the design hub's rebrand/apps/site
    (args.out / "docs").mkdir(exist_ok=True)
    (args.out / "docs/index.html").write_text(hub(all_sites, built))

    static_root = DOCS / "_static"
    shutil.copytree(static_root / "fonts", args.out / "_hub/fonts")
    shutil.copy(static_root / "tokens.css", args.out / "_hub/tokens.css")   # generated from paperboat-ui
    if (static_root / "tiles").exists():
        shutil.copytree(static_root / "tiles", args.out / "_hub/tiles")
    (args.out / "_hub/search.json").write_text(json.dumps(search_index(args.out, all_sites, org_url), ensure_ascii=False))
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


def links_report(site: Path, org_url: str) -> int:
    """--check-links: a broken link on a page written to the docs design (/docs/<app>/…) fails; one elsewhere (the
    docs from before it), or a :pb: link to a page of another section still to be written, is a warning."""
    broken = check_links(site, org_url)
    # /docs/<app>/<version>/ built from docs not on the design (help_redirects) are as lenient as /apps/<app>/
    loose = tuple(d["url"] for e in (json.loads((site / "sites.json").read_text()) if (site / "sites.json").exists() else [])
                  for d in e.get("docs", []) if d.get("design") is False)
    strict = [b for b in broken if b[0].startswith("docs/") and b[0].count("/") >= 3 and not b[0].startswith(loose)
              and not b[2].endswith((XREF_NOTE, HUB_XREF_NOTE))]
    for page, link, why in broken:
        level = "error" if (page, link, why) in strict else "warning"
        print(f"::{level} title=broken link::{page}: {link}: {why}", file=sys.stderr)
    print(f"{len(broken)} broken links, {len(strict)} on pages written to the docs design")
    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main())
