#!/usr/bin/env python3
"""Unit and integration tests of build.py: the guides' hub exports, the toolkits' docs across git-tracked versions."""

import contextlib
import html
import io
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import build

SPHINX = unittest.skipUnless(subprocess.run([sys.executable, "-c", "import sphinx, shibuya"]).returncode == 0, "needs sphinx and shibuya")


def git(repo: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return res.stdout.strip()


def init_repo(path: Path, files: dict[str, str], branch: str = "dev") -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    git(path, "config", "user.name", "Test")
    git(path, "config", "user.email", "test@example.com")
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", f"init {branch}")


class BuildVersioningTests(unittest.TestCase):
    def test_parse_semver_ordering(self) -> None:
        tags = ["v0.1.0-alpha.2", "v0.1.0", "v0.1.0-alpha.10", "v0.2.0", "v0.1.5", "not-a-tag"]
        valid = sorted((t for t in tags if build.parse_semver(t)), key=build.parse_semver, reverse=True)
        self.assertEqual(valid, ["v0.2.0", "v0.1.5", "v0.1.0", "v0.1.0-alpha.10", "v0.1.0-alpha.2"])

    def test_discover_versions_prefers_release_branch_then_latest_stable_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "app"
            init_repo(repo, {"docs/index.rst": "App\n===\n\nDev.\n"}, branch="dev")
            git(repo, "tag", "v0.1.0-alpha.1")
            git(repo, "tag", "v0.1.0")
            (repo / "docs/index.rst").write_text("App\n===\n\nRelease 0.2.\n")
            git(repo, "commit", "-am", "v0.2.0")
            git(repo, "tag", "v0.2.0")

            vers = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers], ["v0.2.0", "v0.1.0", "dev"])
            self.assertEqual(build.default_version(vers)["version"], "v0.2.0")

            # A release branch from v0.2.0 with a docs fix: it is v0.2.0, once, in the tag's place, and the default
            git(repo, "checkout", "-q", "-b", "release", "v0.2.0")
            (repo / "docs/index.rst").write_text("App\n===\n\nRelease 0.2, fixed.\n")
            git(repo, "commit", "-qam", "docs fix")
            vers = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers], ["v0.2.0", "v0.1.0", "dev"])
            self.assertEqual(vers[0]["ref"], "refs/heads/release")
            self.assertEqual(vers[0]["commit"], git(repo, "rev-parse", "--short", "release"))
            self.assertFalse(vers[0]["immutable"])
            self.assertEqual(vers[0]["tag"], "v0.2.0")
            self.assertEqual(build.default_version(vers)["ref"], "refs/heads/release")

            # A newer tag the branch hasn't been moved to yet: the newest tag is the default; the branch stays v0.2.0's
            git(repo, "checkout", "-q", "dev")
            git(repo, "commit", "-q", "--allow-empty", "-m", "v0.3.0")
            git(repo, "tag", "v0.3.0")
            vers = build.discover_versions(repo)
            self.assertEqual([(v["version"], v["ref"]) for v in vers],
                             [("v0.3.0", "refs/tags/v0.3.0"), ("v0.2.0", "refs/heads/release"),
                              ("v0.1.0", "refs/tags/v0.1.0"), ("dev", "refs/heads/dev")])
            self.assertEqual(build.default_version(vers)["version"], "v0.3.0")
            # cut by --max-tags, it is still listed, in its place
            self.assertEqual([v["version"] for v in build.discover_versions(repo, max_tags=1)], ["v0.3.0", "v0.2.0", "dev"])

            # A release branch with no tag in it is listed first, as "release"
            git(repo, "checkout", "-q", "--orphan", "release2")
            git(repo, "commit", "-qm", "untagged")
            git(repo, "branch", "-q", "-D", "release")
            git(repo, "branch", "-q", "-m", "release")
            vers = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers], ["release", "v0.3.0", "v0.2.0", "v0.1.0", "dev"])
            self.assertEqual(build.default_version(vers)["version"], "release")

    def test_local_checkout_builds_its_head_as_dev(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            init_repo(repo, {"docs/index.rst": "App\n===\n\nDev.\n"}, branch="dev")
            git(repo, "tag", "v0.1.0")
            git(repo, "checkout", "-q", "-b", "feature")
            (repo / "docs/index.rst").write_text("App\n===\n\nUnmerged.\n")
            git(repo, "commit", "-qam", "feature")
            try:
                build.LOCAL, build.DEV_ONLY = root, True
                self.assertEqual(build.checkout(root / "work", "app", "https://example.org/x/app.git"), repo)
                vers = build.discover_versions(repo)
                self.assertEqual([(v["version"], v["ref"]) for v in vers], [("dev", "HEAD")])
                tree = build.materialize_ref(repo, "HEAD", root / "tree")
                self.assertIn("Unmerged.", (tree / "docs/index.rst").read_text())
                git(repo, "checkout", "-q", "dev")   # HEAD moved: the cached tree follows it
                tree = build.materialize_ref(repo, "HEAD", root / "tree")
                self.assertIn("Dev.", (tree / "docs/index.rst").read_text())
            finally:
                build.LOCAL, build.DEV_ONLY = None, False

    def test_optional_toolkits_come_from_the_package_index(self) -> None:
        # simplicial#132: one registry, the package index's; a toolkits.toml, Simplicial's or paperboat's, is not read
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            meshop = tmp / "remotes/meshop"
            init_repo(meshop, {"engine/toolkit/meshop/docs/index.rst": "Meshop\n======\n"}, branch="dev")
            work = tmp / "work"
            init_repo(work / "simplicial", {"toolkits.toml": '[[toolkits]]\nname = "stale"\nrepo = "nowhere"\n'}, branch="dev")
            init_repo(work / "platform", {"toolkits.toml": '[[toolkits]]\nname = "stale"\nkind = "optional"\nrepo = "nowhere"\n'},
                      branch="main")
            entry = lambda name, version, kind, repo, more="": (
                f'[package]\nname = "{name}"\nversion = "{version}"\ndescription = "{name} {version}"\nrepo = "{repo}"\n{more}'
                f'[[addon]]\nkind = "{kind}"\nname = "{name}"\nsource = {{ git = "{repo}" }}\n')
            init_repo(work / "paperboat-index", {   # the newest version's, wherever its entry sits; no other add-on kind
                "packages/meshop/0.9.0.toml": entry("meshop", "0.9.0", "toolkit", "nowhere"),
                "packages/meshop/0.10.0/paperboat-package.toml": entry(
                    "meshop", "0.10.0", "toolkit", meshop, '[dependencies]\noptimization = "*"\n'),
                "packages/plot/1.0.0.toml": entry("plot", "1.0.0", "julia-package", "nowhere"),
            }, branch="main")
            toolkits = {s["site"]: s for s in build.sites(work) if s["kind"] == "toolkit"}
            self.assertEqual(list(toolkits), ["toolkits/meshop"])
            self.assertEqual(toolkits["toolkits/meshop"]["requires"], ["optimization"])
            self.assertEqual(toolkits["toolkits/meshop"]["description"], "meshop 0.10.0")

    def test_the_newest_releases_of_a_toolkit_only(self) -> None:
        """A toolkit keeps dev and its KEPT_RELEASES newest releases; one built into Simplicial has no pages, and the
        catalog tool still finds Simplicial's dev."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            init_repo(work / "simplicial", {"engine/toolkit/src/base/docs/index.rst": "Base\n====\n"})
            init_repo(work / "toolkit-extra", {"engine/toolkit/extra/docs/index.rst": "Extra\n=====\n"})
            for repo in ("simplicial", "toolkit-extra"):
                for minor in range(1, 12):   # v0.1.0 to v0.11.0: by version, not by name
                    git(work / repo, "tag", f"v0.{minor}.0")
            init_repo(work / "platform", {"apps.toml": ""}, branch="main")
            init_repo(work / "paperboat-index", {"packages/extra/0.1.0.toml": '[package]\nname = "extra"\nversion = "0.1.0"\n'
                                                 '[[addon]]\nkind = "toolkit"\nsource = { git = "https://example.org/extra" }\n'}, branch="main")
            found = {s["site"]: [v["version"] for v in s["versions"]] for s in build.sites(work) if s["kind"] == "toolkit"}
            kept = ["v0.11.0", "v0.10.0", "v0.9.0", "v0.8.0", "v0.7.0", "dev"]
            self.assertEqual(found, {"toolkits/extra": kept})
            self.assertEqual([p.name for p in (work / ".trees/simplicial").iterdir()], ["dev"])
            self.assertTrue((work / ".trees/simplicial/dev/engine/toolkit/src/base").is_dir())

    def test_prerelease_fallback_when_no_stable_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "pre"
            init_repo(repo, {"README.md": "hi"}, branch="dev")
            git(repo, "tag", "v0.1.0-alpha.1")
            git(repo, "tag", "v0.1.0-alpha.2")
            vers = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers], ["v0.1.0-alpha.2", "dev"])
            self.assertEqual(build.default_version(vers)["version"], "v0.1.0-alpha.2")

    @SPHINX
    def test_end_to_end_multi_version_build_and_cache_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work = tmp / "work"
            out = tmp / "out"
            prev = tmp / "prev"
            import shutil

            # An optional toolkit's docs at v0.1.0, v0.2.0, a release branch from v0.2.0, and dev.
            docs = "engine/toolkit/demo/docs/index.rst"
            page = lambda text: f"Demo\n====\n\n{text}\n\n.. toctree::\n\n   blocks/index\n"
            init_repo(work / "simplicial", {"engine/toolkit/src/base/docs/index.rst": "Base\n====\n"}, branch="dev")   # built in
            demo = work / "toolkit-demo"
            init_repo(demo, {docs: page("Version 0.1.0.")}, branch="dev")
            git(demo, "tag", "v0.1.0")
            (demo / docs).write_text(page("Version 0.2.0."))
            git(demo, "commit", "-qam", "v0.2.0")
            git(demo, "tag", "v0.2.0")
            git(demo, "checkout", "-q", "-b", "release")
            (demo / docs).write_text(page("Release channel."))
            git(demo, "commit", "-qam", "release channel")
            git(demo, "checkout", "-q", "dev")
            (demo / docs).write_text(page("Dev channel."))
            git(demo, "commit", "-qam", "dev channel")
            engine = tmp / "paperboat-catalog"   # the catalog tool: one block
            engine.write_text("#!/bin/sh\necho '{\"blocks\": [{\"type\": \"demo/gain\", \"label\": \"Gain\", \"group\": \"Math\", \"description\": \"Scales.\"}]}'\n")
            engine.chmod(0o755)
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)

            # An app: v0.1.0 from before its hub (rst), v0.2.0 and main a hub. The platform's docs from before its hub.
            app_remote = tmp / "remotes/julix"
            init_repo(app_remote, {"docs/index.rst": "Julix\n=====\n\nOld docs.\n"}, branch="main")
            git(app_remote, "tag", "v0.1.0")
            git(app_remote, "rm", "-q", "-r", "docs")
            init_repo(app_remote, {"docs/.paperboat/hub.toml": 'name = "Julix docs"\n', "docs/index.md": "# Julix\n"}, branch="main")
            git(app_remote, "tag", "v0.2.0")
            init_repo(work / "paperboat-index", {"packages/demo/0.2.0.toml": '[package]\nname = "demo"\nversion = "0.2.0"\n'
                                                 '[[addon]]\nkind = "toolkit"\nsource = { git = "https://example.org/demo" }\n'}, branch="main")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "julix"\nrepo = "{app_remote}"\ndescription = "Julia"\n',
                                          "docs/index.rst": "Paperboat\n=========\n\nThe platform manuals.\n"}, branch="main")
            # The real builder and theme, copied so the theme change below leaves this repository alone.
            shutil.copytree(build.DOCS, tmp / "docs")
            self.addCleanup(setattr, build, "DOCS", build.DOCS)
            build.DOCS = tmp / "docs"

            old_argv = sys.argv
            def run(*extra: str) -> None:
                try:
                    sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", str(engine),
                                "--malachite", str(malachite), *extra]
                    self.assertEqual(build.main(), 0)
                finally:
                    sys.argv = old_argv
            run()

            # The toolkit: each version, its default at /toolkits/demo/, Shibuya's switcher, sites.json, versions.json.
            site = out / "toolkits/demo"
            self.assertEqual([p.name for p in (out / "toolkits").iterdir()], ["demo"])   # none for the built-in ones
            self.assertFalse((site / "release").exists())   # the release branch is v0.2.0
            self.assertIn("Release channel.", (site / "v0.2.0/index.html").read_text())
            self.assertTrue((site / "v0.1.0/index.html").exists())
            self.assertIn("Dev channel.", (site / "dev/index.html").read_text())
            self.assertTrue((site / "dev/blocks/demo/gain.html").exists())
            default_html = (site / "index.html").read_text()
            self.assertIn("Release channel.", default_html)
            self.assertIn("nav-versions", default_html)
            self.assertIn("v0.1.0", default_html)
            self.assertIn(build.SITE_ORG_URL + "docs/", default_html)   # "All docs" leads to the hub
            self.assertIn(f'href="{build.SITE_ORG_URL}docs/julix/">Julix</a>', default_html)   # the top bar: the guides
            self.assertNotIn(">Paperboat</a></li>", default_html.split("pb-docs-nav")[1].split("</nav>")[0])   # no hub yet

            sites_json = json.loads((out / "sites.json").read_text())
            demo = next(s for s in sites_json if s["site"] == "toolkits/demo")
            self.assertEqual((demo["version"], demo["channel"], demo["help"]), ("v0.2.0", "release", "toolkits/demo/help.json"))
            self.assertEqual([v["version"] for v in demo["versions"]], ["v0.2.0", "v0.1.0", "dev"])
            # Every version is built with the current builder, and records its theme for the tag cache.
            self.assertEqual({v["theme"] for v in demo["versions"]}, {build.theme_stamp(build.DOCS / "site/build.py")})

            # The app: main and the release carrying the hub, exported; nothing from before the hub.
            self.assertTrue((out / "docs/julix/next/reader/contents.json").exists())
            self.assertTrue((out / "docs/julix/0.2.0/reader/contents.json").exists())
            self.assertFalse((out / "docs/julix/0.1.0").exists())
            self.assertFalse((out / "apps/julix/v0.1.0").exists())
            start = f"url={build.SITE_ORG_URL}docs/julix/0.2.0/getting-started.html"
            self.assertIn(start, (out / "docs/julix/index.html").read_text())   # the newest release's Getting started
            self.assertIn(start, (out / "apps/julix/index.html").read_text())   # its old address leads there too
            self.assertIn('const GUIDES = {"julix": ["0.2.0", "next"]};', (out / "404.html").read_text())   # older ones: there
            self.assertIn('const TOOLKITS = {"demo": ["v0.2.0", "v0.1.0", "dev"]};', (out / "404.html").read_text())
            julix = next(s for s in sites_json if s["site"] == "apps/julix")
            self.assertEqual((julix["kind"], julix["version"], julix["status"]), ("app", "0.2.0", "ok"))
            self.assertNotIn("versions", julix)
            self.assertEqual([d["version"] for d in julix["docs"]], ["next", "0.2.0"])
            hub_page = (out / "docs/index.html").read_text()
            self.assertIn("paperboat app open", hub_page)
            self.assertIn('href="docs/julix/"', hub_page)
            # The app's page at /<app>/: its Docs links open its guide, on Getting started.
            self.assertIn('href="/docs/julix/"', (out / "julix/index.html").read_text())
            self.assertTrue((out / "julix/tile.png").exists())
            home = (out / "index.html").read_text()
            self.assertIn('href="/docs/julix/0.2.0/guides/organise/open-an-example.html"', home)   # a guide's default version
            self.assertNotIn("{{", home)
            self.assertTrue((out / "home/media/simplicial-dark.mp4").is_file())

            # The platform's docs from before its hub: nothing at /paperboat/ or /docs/paperboat/.
            self.assertFalse((out / "paperboat").exists())
            self.assertFalse((out / "docs/paperboat").exists())
            platform = next(s for s in sites_json if s["site"] == "paperboat")
            self.assertEqual(platform["kind"], "platform")
            self.assertNotIn("docs", platform)
            self.assertIn("<h2>Platform</h2>", hub_page)
            self.assertEqual(len(json.loads((out / "versions.json").read_text())["sites"]), 3)

            # --reuse-tags copies the immutable tag v0.1.0 from --previous.
            shutil.copytree(out, prev)
            (prev / "toolkits/demo/v0.1.0/.cached-marker").write_text("reused")
            run("--previous", str(prev), "--reuse-tags")
            self.assertTrue((out / "toolkits/demo/v0.1.0/.cached-marker").exists())

            # A theme change invalidates the cached tag builds once.
            (build.DOCS / "_static/brand.css").write_text("/* changed */")
            run("--previous", str(prev), "--reuse-tags")
            self.assertFalse((out / "toolkits/demo/v0.1.0/.cached-marker").exists())


class CatalogWithoutAToolkit(unittest.TestCase):
    """A catalog tool built without an optional toolkit (site.sh on a computer without its dependencies: the opencv
    toolkit compiles in only with OpenCV's development files) fails that toolkit's site: say why, not a traceback."""

    def test_a_toolkit_the_catalog_tool_lacks_is_named_with_what_it_needs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            engine = t / "paperboat-catalog"
            engine.write_text('#!/bin/sh\necho "$1: import: no package \\"opencv\\" (known: base, board, control)" >&2\nexit 1\n')
            engine.chmod(0o755)
            (t / "docs").mkdir()
            (t / "docs" / "index.rst").write_text("opencv\n======\n")
            res = subprocess.run([sys.executable, "docs/site/build.py", str(t / "docs"), str(t / "out"), "--name", "toolkits/opencv",
                                  "--engine", str(engine), "--package", "opencv"], capture_output=True, text=True,
                                 cwd=Path(__file__).resolve().parent)
            self.assertNotEqual(res.returncode, 0)
            self.assertNotIn("Traceback", res.stderr)
            self.assertIn('no package "opencv"', res.stderr)
            self.assertIn("built without the opencv toolkit", res.stderr)
            self.assertIn("OpenCV", res.stderr)
            self.assertIn("libopencv-dev", res.stderr)
            self.assertIn("opencv-devel", res.stderr)

    def test_another_failure_of_the_catalog_tool_is_told_as_it_is(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            engine = t / "paperboat-catalog"
            engine.write_text('#!/bin/sh\necho "$1: parse error at line 1" >&2\nexit 1\n')
            engine.chmod(0o755)
            (t / "docs").mkdir()
            (t / "docs" / "index.rst").write_text("opencv\n======\n")
            res = subprocess.run([sys.executable, "docs/site/build.py", str(t / "docs"), str(t / "out"), "--name", "toolkits/opencv",
                                  "--engine", str(engine), "--package", "opencv"], capture_output=True, text=True,
                                 cwd=Path(__file__).resolve().parent)
            self.assertNotEqual(res.returncode, 0)
            self.assertNotIn("Traceback", res.stderr)
            self.assertIn("parse error at line 1", res.stderr)
            self.assertNotIn("built without", res.stderr)


# ── A hub's export (paperboat-ui docs/export.md) ──

def export(app: str = "demo") -> dict[str, str]:
    """A small export (paperboat-ui docs/export.md): one own entry and one shared entry of each kind."""
    head = lambda kind: {"schema": f"paperboat-{kind}/1", "app": app, "version": "0.4.0"}
    files = {
        "keys": {**head("keys"), "keys": [
            {"keys": "F5", "mac": "F5", "command": "kernel.run", "label": "Run the script", "menu": "Kernel", "where": "window"},
            {"keys": "Ctrl S", "mac": "⌘ S", "command": "file.save", "label": "Save", "menu": "File", "where": "window", "from": "kit"}]},
        "commands": {**head("commands"), "commands": [
            {"id": "kernel.run", "label": "Run the script", "menu": ["Kernel"], "keys": ["F5", "Ctrl Shift Enter"], "when": "a script is open"},
            {"id": "file.save", "label": "Save", "menu": ["File"], "keys": ["Ctrl S"], "from": "kit"}]},
        "settings": {**head("settings"), "settings": [
            {"key": "demo.wrap", "type": "boolean", "default": True, "app": app, "page": "Demo", "section": "Editor", "label": "Wrap lines", "applies": "now"},
            {"key": "theme", "type": "string", "default": "system", "values": ["light", "dark", "system"], "app": "all", "page": "General", "section": "Theme", "label": "Theme"}]},
        "messages": {**head("messages"), "messages": [
            {"id": f"{app}.msg.save-failed", "level": "error", "from": "page", "title": "Couldn't save {name}",
             "detail": "{error}", "params": {"name": "the file's name", "error": "why"}, "meaning": "Nothing was written.", "fix": "Save again."},
            {"id": f"{app}.msg.started", "level": "info", "from": "page", "title": "Starting", "meaning": "It starts.", "fix": "Wait."},
            {"id": f"{app}.msg.preparing", "level": "info", "from": "page", "title": "Starting", "meaning": "It prepares.",
             "fix": "Wait, or set { \"docs\": \"https://example.org/docs/0.4/\" } (see https://example.org/help)."},
            {"id": "kit.msg.copied", "level": "done", "from": "kit", "title": "{what} copied", "meaning": "Copied.", "fix": "Nothing."}]},
        "help-ids": {**head("help-ids"), "ids": [
            {"id": f"{app}.panel.figure", "kind": "panel", "title": "Figure"},
            {"id": f"{app}.msg.save-failed", "kind": "message", "title": "Couldn't save {name}"},
            {"id": f"{app}.msg.started", "kind": "message", "title": "Starting"},
            {"id": f"{app}.msg.preparing", "kind": "message", "title": "Starting"},
            {"id": "kit.msg.copied", "kind": "message", "title": "{what} copied"}]},
    }
    return {f"export/{k}.json": json.dumps(v) for k, v in files.items()}


class LinkCheck(unittest.TestCase):
    def test_links_and_anchors_between_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            pages = {
                "index.html": '<a href="docs/demo/next/a.html#here">a</a> <a href="https://other.example/x">out</a>',
                "docs/index.html": '<base href="../"><a href="docs/demo/next/a.html">a</a>',
                "docs/demo/next/a.html": '<h2 id="here">Here</h2><a href="b.html#gone">b</a> <a href="/">home</a>'
                                         ' <a href="https://paperboatlab.org/docs/demo/next/missing.html">x</a>',
                "docs/demo/next/b.html": '<p>B</p><a href="a.html#here">a</a> <a href="../../../apps/demo/">old</a>',
                "apps/demo/index.html": '<a href="nope.html">nope</a>',
            }
            for rel, text in pages.items():
                (site / rel).parent.mkdir(parents=True, exist_ok=True)
                (site / rel).write_text(text)
            broken = {(p, l, why) for p, l, why in build.check_links(site, "https://paperboatlab.org/")}
            self.assertEqual(broken, {
                ("docs/demo/next/a.html", "b.html#gone", "no #gone on that page"),
                ("docs/demo/next/a.html", "https://paperboatlab.org/docs/demo/next/missing.html", "no such page"),
                ("apps/demo/index.html", "nope.html", "no such page"),
            })
            # a hub's link into another guide, to a page still to be written, only warns
            (site / "sites.json").write_text(json.dumps([{"site": "apps/demo", "docs": [{"url": "docs/demo/next/"}]}]))
            (site / "docs/demo/next/c.html").write_text('<a href="https://paperboatlab.org/docs/paperboat/next/x.html">x</a>')
            self.assertIn(("docs/demo/next/c.html", "https://paperboatlab.org/docs/paperboat/next/x.html", "no such page" + build.HUB_XREF_NOTE),
                          build.check_links(site, "https://paperboatlab.org/"))
            # a broken link on a guide's page fails; one elsewhere only warns
            self.assertEqual(build.links_report(site, "https://paperboatlab.org/"), 1)
            (site / "docs/demo/next/a.html").write_text('<h2 id="here">Here</h2>')
            self.assertEqual(build.links_report(site, "https://paperboatlab.org/"), 0)

    def test_a_page_still_under_its_old_address(self) -> None:
        """A link to a moved page's new address is a notice while the guide has the old page, in that version or in next;
        an error once it has neither, and for an address that isn't in the list."""
        org = "https://paperboatlab.org/"
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            def write(rel: str, text: str = "") -> None:
                (site / rel).parent.mkdir(parents=True, exist_ok=True)
                (site / rel).write_text(text)
            def said() -> set[tuple[str, str]]:
                return {(page, why) for page, _, why in build.check_links(site, org)}
            link = '<a href="https://paperboatlab.org/docs/paperboat/{}/reference/messages/launcher.html">x</a>'
            for old in tomllib.loads(build.MOVED_PAGES.read_text())["paperboat"]:   # today's guide
                write(f"docs/paperboat/next/{old.partition('#')[0]}.html")
            write("docs/paperboat/next/user/messages-launcher.html", link.format("next"))
            write("docs/paperboat/0.16.0/user/messages-launcher.html", link.format("0.16.0"))
            write("index.html", '<a href="/docs/paperboat/0.16.0/guides/install/linux.html">x</a>')
            self.assertEqual(said(), {(page, build.OLD_NOTE) for page in (
                "docs/paperboat/next/user/messages-launcher.html", "docs/paperboat/0.16.0/user/messages-launcher.html", "index.html")})
            self.assertEqual(build.links_report(site, org), 0)
            write("docs/paperboat/next/a.html", link.format("0.9.0"))   # a release that isn't published
            self.assertIn(("docs/paperboat/next/a.html", "no such page"), said())
            write("docs/paperboat/next/a.html", '<a href="reference/nope.html">x</a>')   # not in the list
            self.assertIn(("docs/paperboat/next/a.html", "no such page"), said())
            self.assertEqual(build.links_report(site, org), 1)

    def test_a_page_that_only_next_has_yet(self) -> None:
        """A link to a page a guide's release lacks but its next has is a notice, as 404.html leads there: from the
        guide itself, from another guide and from the site's own pages. Anything else missing stays an error."""
        org = "https://paperboatlab.org/"
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            def write(rel: str, text: str = "") -> None:
                (site / rel).parent.mkdir(parents=True, exist_ok=True)
                (site / rel).write_text(text)
            write("docs/demo/next/new.html", '<h2 id="here">Here</h2>')
            write("docs/demo/next/run/index.html")
            write("docs/demo/1.0.0/index.html")
            only_next = {"docs/demo/1.0.0/a.html": f"{org}docs/demo/1.0.0/new.html", "docs/demo/1.0.0/b.html": "new.html#here",
                         "docs/demo/1.0.0/c.html": "run/", "docs/other/1.0.0/a.html": f"{org}docs/demo/1.0.0/new.html",
                         "index.html": "/docs/demo/1.0.0/new.html"}
            for page, link in only_next.items():
                write(page, f'<a href="{link}">x</a>')
            self.assertEqual({p: (l, why) for p, l, why in build.check_links(site, org)},
                             {p: (l, build.NEXT_NOTE) for p, l in only_next.items()})
            said = io.StringIO()
            with contextlib.redirect_stderr(said):
                self.assertEqual(build.links_report(site, org), 0)
            self.assertEqual(len(re.findall("^::notice ", said.getvalue(), re.M)), len(only_next))
            self.assertNotIn("::error", said.getvalue())
            for link, why in {"gone.html": "no such page",   # in neither
                              "new.html#gone": "no such page",   # its heading isn't in next
                              f"{org}docs/demo/0.9.0/new.html": "no such page",   # a release that isn't published
                              f"{org}docs/demo/next/index.html": "no such page"}.items():   # in the release, not in next
                write("docs/demo/1.0.0/a.html", f'<a href="{link}">x</a>')
                self.assertIn(("docs/demo/1.0.0/a.html", link, why), build.check_links(site, org))
                self.assertEqual(build.links_report(site, org), 1, link)
            write("docs/demo/next/picture.svg")
            write("docs/demo/1.0.0/a.html", '<img src="picture.svg">')   # 404.html leads to pages only
            self.assertEqual(build.links_report(site, org), 1)


class Homepage(unittest.TestCase):
    def test_modular_apps_shows_only_the_project_connections(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        section = page.split("<h2>Modular apps, one project</h2>")[1].split("</article>")[0]
        self.assertIn('id="appmap"', section)
        self.assertEqual(section.count('aria-controls="example"'), len(build.APPS))
        self.assertNotIn('id="planned"', section)
        self.assertNotIn('id="showPlan"', section)
        self.assertNotIn('figure eight', section.lower())

    def test_packages_follow_the_open_source_projects(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        section = page.split("<h2>Never reinvent the wheel</h2>")[1].split("<h2>Repeatable by design</h2>")[0]
        self.assertIn('<h2>Extensible</h2>', section)
        self.assertIn('href="https://github.com/paperboatlab/paperboat-index"', section.split("</ul>")[-1])
        packages = section.split('<h2>Extensible</h2>')[1].split("</ul>")[0]
        for repo, title in (
            ("paperboatlab/simplicial-toolkit-opencv", "OpenCV"),
            ("paperboatlab/simplicial-toolkit-optimization", "Optimization"),
        ):
            self.assertIn(f'href="https://github.com/{repo}"', packages)
            self.assertIn(f"<strong>{title}</strong>", packages)

    def test_app_accent_text_reaches_aa_contrast_in_both_themes(self) -> None:
        def rgb(hex_: str) -> list[float]:
            return [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]

        def luminance(c: list[float]) -> float:
            r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        def ratio(a: list[float], b: list[float]) -> float:
            hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        def over(fg: list[float], share: float, bg: list[float]) -> list[float]:   # color-mix(in srgb, fg share, bg)
            return [f * share + b * (1 - share) for f, b in zip(fg, bg)]

        css = (build.HERE / "home/home.css").read_text()
        light, dark = {"paper": "#fbfbfa", "panel": "#ffffff"}, {"paper": "#111113", "panel": "#1b1b1e"}   # #page's --paper and --panel
        for mode, surfaces in (("", light), ('[data-mode="dark"]', dark)):
            for n in range(4):
                block = re.search(r"#page%s \.c%d \{\s*--hue: (#\w{6});\s*--tint: (#\w{6});" % (re.escape(mode), n), css)
                self.assertTrue(block, f"c{n} {mode}")
                hue, tint = rgb(block[1]), rgb(block[2])
                for name, ground in {**{k: rgb(v) for k, v in surfaces.items()}, "panel under a tint of the hue": over(hue, 0.08, rgb(surfaces["panel"]))}.items():
                    self.assertGreaterEqual(ratio(tint, ground), 4.5, f"c{n} {mode or 'light'} on {name}")
        # the kit's tokens, with the apps' new accents appended: the label shades on the hub's greys and on the chip they sit in
        tokens = (build.DOCS / "_static/tokens.css").read_text()
        shade = {m[1]: rgb(m[2]) for m in re.finditer(r"--([a-z]+-\d+): (#\w{6})", tokens)}   # a later declaration wins, as in CSS
        greys = {"light": ("#dcdcd8", "#eaeae6", "#f2f2ef", 0.14), "dark": ("#111111", "#1a1a1a", "#222222", 0.20)}
        for hue in ("vermilion", "blue", "purple", "green", "cyan"):
            for mode, (ground, panel, raised, chip) in greys.items():
                label, fill = (shade[f"{hue}-700"], shade[f"{hue}-600"]) if mode == "light" else (shade[f"{hue}-300"],) * 2
                grounds = {"ground": rgb(ground), "panel": rgb(panel), "raised": rgb(raised), "chip": over(fill, chip, rgb(raised))}
                for name, under in grounds.items():
                    self.assertGreaterEqual(ratio(label, under), 4.5, f"{hue} {mode} on {name}")

    def test_fold_buttons_have_resting_icons_and_animation_strips(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        self.assertIn('src="home/folds.js"', page)
        apps = re.findall(r'<button[^>]+class="fold"[^>]*>\s*<img[^>]+src="home/icons/(\w+)\.webp"', page)
        self.assertCountEqual(apps, [*build.APPS, "chiselwork"])

        def webp_size(image: bytes) -> tuple[int, int]:
            self.assertEqual(image[12:16], b"VP8X")   # the canvas of an image with alpha
            return int.from_bytes(image[24:27], "little") + 1, int.from_bytes(image[27:30], "little") + 1

        script = (build.HERE / "home/folds.js").read_text()
        clipped = re.search(r"const clipped = new Set\(\[(.*?)\]\)", script)[1].replace('"', "").replace(" ", "").split(",")
        for app in apps:
            for suffix in (".webp", "-fold.webp"):
                image = build.HERE / "home/icons" / (app + suffix)
                self.assertEqual(image.read_bytes()[8:12], b"WEBP", image)
            width, height = webp_size((build.HERE / "home/icons" / f"{app}.webp").read_bytes())
            self.assertEqual(width, height, app)   # the still is square
            width, height = webp_size((build.HERE / "home/icons" / f"{app}-fold.webp").read_bytes())
            self.assertEqual(width, 25 * height, app)   # the strip is 25 square frames
            path = build.HERE / "home/icons" / f"{app}-fold.webm"   # the clip that browsers with VP9 alpha play instead
            self.assertEqual(path.exists(), app in clipped, app)   # folds.js names the apps that have one
            if path.exists():
                clip = path.read_bytes()
                self.assertEqual(clip[:4], b"\x1a\x45\xdf\xa3", app)
                self.assertTrue(b"webm" in clip[:64] and b"V_VP9" in clip[:2048], app)
                self.assertTrue(b"\x53\xc0\x81\x01" in clip[:2048], app)   # the track's AlphaMode element: VP9 with alpha
        self.assertTrue(set(clipped) <= set(apps))

    def test_homepage_banner_uses_resonance_and_the_original_mark(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        hero = page.split('<h1 class="hero">')[1].split("</h1>")[0]
        self.assertIn('<canvas id="resonance" role="img">', hero)
        self.assertIn('src="home/resonance.js"', page)
        self.assertNotIn(">The apps<", page)
        self.assertIn('id="apps" aria-label="Apps"', page)
        self.assertEqual(re.findall(r"<span>(.*?)</span>", hero),
                         ["Built on open science.", "Designed to work together."])
        self.assertNotIn("<svg", hero)
        self.assertIn('id="horizontal-logomark"', page)
        self.assertNotIn("<video", hero)
        self.assertNotIn("<button", hero)

    def test_faq_has_answers_and_next_steps(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        faq = page.split('id="faq"', 1)[1].split("</section>", 1)[0]
        entries = re.findall(r"<details>(.*?)</details>", faq, re.S)
        self.assertTrue(entries)
        for entry in entries:
            self.assertRegex(entry, r"<summary>[^<]+\?</summary>")
            self.assertRegex(entry, r"<p>\s*\S")
        self.assertIn('href="/download/"', faq)
        self.assertIn('href="{{julix_docs}}guides/organise/open-an-example.html"', faq)

    def test_our_own_pages_name_no_release_of_a_guide(self) -> None:
        """A link to /docs/<guide>/<release>/ breaks once that release is no longer kept: {{<guide>_docs}} instead."""
        for page in (build.HERE / "landing.html", build.HERE / "hub.html", *build.PAGES.glob("*.html"), *build.PAGES.glob("*.toml")):
            self.assertEqual(re.findall(r"/docs/[a-z]+/v?\d[^\"' ]*", page.read_text()), [], page.name)

    def test_published_home_has_both_edits_and_posters(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            site = Path(temp)
            build.publish_home(site)
            page = (site / "index.html").read_text()
            self.assertIn('href="/docs/malachite/next/concepts/hubs-and-files.html"', page)   # no guide's version given
            self.assertNotIn("{{", page)
            for asset in re.findall(r'(?:src|href)="(home/[^"]+)"', page):
                self.assertTrue((site / asset).is_file(), asset)
            for font in re.findall(r'url\("([^"]+)"\)', (site / "home/home.css").read_text()):
                self.assertTrue((site / "home" / font).is_file(), font)
            films = re.findall(r"<video[^>]+>", page)
            self.assertCountEqual([re.search(r'data-film="(\w+)"', v)[1] for v in films],
                                  [*build.APPS, "collaboration"])
            for video in films:
                for attr in ("muted", "autoplay", "loop", "playsinline"):
                    self.assertIn(attr, video)
                self.assertNotIn("controls", video)
            for film in (*build.APPS, "montage"):
                for theme in ("light", "dark"):
                    for ext in ("mp4", "webp"):
                        asset = site / "home/media" / f"{film}-{theme}.{ext}"
                        self.assertGreater(asset.stat().st_size, 0, asset)
            for ext in ("mp4", "webp"):
                self.assertGreater((site / "home/media" / f"collaboration.{ext}").stat().st_size, 0)
            self.assertNotIn("Video coming soon", page)
            for app in build.APPS:
                self.assertIn(f'href="/{app}/"', page)
                self.assertIn(f'href="/docs/{app}/"', page)


class AppPages(unittest.TestCase):
    def test_every_page_renders_and_links_its_manual(self) -> None:
        for app in build.APPS:
            page = build.app_page(app)
            self.assertNotIn("{{", page, app)
            self.assertIn(f'data-app="{app}"', page)
            self.assertIn(f'href="/docs/{app}/"', page)
            self.assertIn('href="/download/"', page)
            self.assertIn('href="/#apps"', page)
            self.assertIn('href="/#faq"', page)
            self.assertIn(f'href="https://github.com/paperboatlab/{app}"', page)
            self.assertNotIn('href="/apps/', page)
            self.assertNotIn("Screenshot to come", page)
            self.assertTrue((build.PAGES / app / "tile.png").exists(), app)
            self.assertIn(f'href="/{app}/"', (build.HERE / "landing.html").read_text())

    def test_explore_uses_the_homepage_artwork(self) -> None:
        for app in build.APPS:
            page = build.app_page(app)
            self.assertIn('data-mode="light"', page)
            self.assertIn('muted autoplay loop playsinline', page)
            self.assertNotIn(" controls", page.split("<video")[1].split(">")[0])
            self.assertIn(f'poster="/home/media/{app}-light.webp"', page)
            self.assertIn(f'src="/home/icons/{app}.webp"', page)
            for asset in ("home.css", "explore.css", "explore.js", "folds.js"):
                self.assertIn(f'"/home/{asset}"', page)
                self.assertTrue((build.HERE / "home" / asset).is_file())

    def test_each_example_has_a_caption_and_two_real_screenshots(self) -> None:
        for app in build.APPS:
            page = build.app_page(app)
            groups = tomllib.loads((build.PAGES / f"{app}.toml").read_text())["section"]
            self.assertEqual(page.count('class="feature split"'), len(groups))
            self.assertEqual(page.count('class="choices"'), sum(len(s["tab"]) > 1 for s in groups))
            for section in groups:
                self.assertTrue(section["tab"])
                for tab in section["tab"]:
                    self.assertTrue(all(tab[k] for k in ("name", "text", "shot", "alt")))
                    shot = tab["shot"]
                    for theme in ("light", "dark"):
                        file = f"{shot}-{theme}.webp"
                        self.assertIn(file + '"', page)
                        asset = build.PAGES / (file if "/" in shot else f"{app}/{file}")
                        self.assertEqual(asset.read_bytes()[8:12], b"WEBP", str(asset))

    def test_first_example_is_selected_and_the_others_keep_their_space(self) -> None:
        for app in build.APPS:
            for group in build.app_page(app).split('<section class="feature split"')[1:]:
                section = group.split("</section>")[0]
                n = section.count('class="shot"')
                self.assertGreater(n, 0)
                self.assertEqual(section.count('aria-pressed="true"'), int(n > 1))
                self.assertEqual(section.count('aria-pressed="false"'), n - 1)
                self.assertEqual(section.count('<p hidden>'), n - 1)
                self.assertEqual(section.count('aria-haspopup="dialog" hidden'), n - 1)
                self.assertIn('aria-live="polite"><p>', section)

    def test_explore_escapes_text_and_handles_inline_code(self) -> None:
        t = {"name": "A & B", "shot": "run", "text": "Test `x < y` & <tag>", "alt": 'A "plot"'}
        page = build.explore_section({"title": "<title>", "tab": [t]})
        self.assertIn("&lt;title&gt;", page)
        self.assertIn("<code>x &lt; y</code> &amp; &lt;tag&gt;", page)
        self.assertIn('alt="A &quot;plot&quot;"', page)
        self.assertNotIn('class="choices"', page)

    def test_explore_release_gates_hide_unavailable_examples(self) -> None:
        early = {"name": "Early", "shot": "early", "text": "A", "alt": "A"}
        late = dict(early, name="Later", shot="later", since="julix 0.9.0")
        section = {"title": "Plot", "tab": [late, early]}
        before = build.explore_section(build.gate(section, {"julix": "v0.8.0"}))
        after = build.explore_section(build.gate(section, {"julix": "v0.9.0"}))
        self.assertNotIn("later-light", before)
        self.assertNotIn('class="choices"', before)
        self.assertIn('aria-pressed="true">Later', after)
        self.assertIn('aria-pressed="false">Early', after)
        self.assertEqual(build.explore_section({"title": "Empty", "tab": []}), "")

    def test_explore_describes_the_apps_without_release_notes(self) -> None:
        for app in build.APPS:
            page = build.app_page(app)
            self.assertNotRegex(re.sub(r"<[^>]+>", " ", page), r"\bv?\d+\.\d+\.\d+\b")
            self.assertNotIn("Where it stands", page)
            self.assertNotIn("Compared with other tools", page)
            self.assertIn('id="together"', page)

    def test_malachite_notebook(self) -> None:
        page = build.app_page("malachite")
        self.assertIn("Everything is now in one place.", page)
        self.assertIn("<code>![[design/lqr.jl]]</code>", page)
        for shot in ("hub", "syntax", "equations", "media", "housekeeping", "graph", "views", "apps-in-a-note",
                     "cells", "restore", "toctree", "export-site", "chain"):
            self.assertIn(f"{shot}-light.webp", page)
        for shot in ("syntax", "cells", "restore"):
            for theme in ("light", "dark"):
                self.assertIn(b"ANIM", (build.PAGES / "malachite" / f"{shot}-{theme}.webp").read_bytes()[:64])

    def test_explore_demonstrations_loop_in_both_themes(self) -> None:
        for app, shot in (("articula", "3d"), ("julix", "results"), ("malachite", "chain")):
            page = build.app_page(app)
            for mode in ("light", "dark"):
                name = f"{shot}-{mode}.webp"
                self.assertIn(name, page)
                with (build.PAGES / app / name).open("rb") as media:
                    header = media.read(64)
                self.assertIn(b"ANIM", header, name)
                start = header.index(b"ANIM") + 12
                self.assertEqual(header[start:start + 2], bytes(2), name)

    def test_explore_subsections(self) -> None:
        for app in build.APPS:
            page = build.app_page(app)
            self.assertNotIn(">Focus</button>", page)
            self.assertNotIn("Ctrl Shift F", page)
        self.assertNotIn(">Layout</button>", build.app_page("articula"))
        self.assertNotIn("Replay", build.app_page("simplicial"))
        julix = build.app_page("julix")
        for text in (">Figures</button>", ">Board</button>", "board-light.webp", "board-dark.webp"):
            self.assertIn(text, julix)

    def test_articula_model_to_station(self) -> None:
        page = build.app_page("articula")
        for text in ("Modelica Standard Library", "Re-simulate", "MultiBody", "station for Simplicial", "Julix"):
            self.assertIn(text, page)
        self.assertNotIn("FMU path", page)

    def test_simplicial_station_and_flow(self) -> None:
        page = build.app_page("simplicial")
        for text in ("Scratchpad", "station", "flow", "Board", "solver", ".pbr", "From Julix", "Packages page", "OpenCV",
                     "ISA-88", "CVODE", "IDA", "C++", "WebAssembly", ".pst"):
            self.assertIn(text, page)
        self.assertNotIn("runs as an FMU", page)

    def test_julix_workbench(self) -> None:
        page = build.app_page("julix")
        for text in ("heatmap", "sparkline", "JulixPlot", "SVG", "PNG", "From Julix", "Malachite", "The MathWorks"):
            self.assertIn(text, page)
        self.assertNotIn("package install julixplot", page)

    def test_download_page_renders(self) -> None:
        page = build.download_page()
        self.assertIn('class="promise">Manager</p>', page)
        self.assertIn('id="pbLauncher-tile32"', page)
        self.assertIn('href="/docs/paperboat/next/reference/launcher.html"', page)
        self.assertIn('href="https://github.com/paperboatlab/paperboat/releases"', page)
        anchors = [page.index(f'id="{name}"') for name in ("then", "pkgs", "get", "dls")]
        self.assertEqual(anchors, sorted(anchors))
        self.assertLess(page.index("<h2>Add packages</h2>"), page.index("Get release files"))
        self.assertLess(page.index("Get release files"), page.index("<footer"))
        self.assertNotIn("{{", page)
        self.assertIn('aria-current="page">Download', page)
        self.assertIn("api.github.com/repos/paperboatlab/paperboat/releases", page)
        self.assertIn('href="/docs/paperboat/next/guides/install/index.html"', page)
        self.assertIn('href="/docs/paperboat/0.9.0/guides/install/index.html"', build.download_page(docs="/docs/paperboat/0.9.0/"))

    @unittest.skipUnless((Path(build.HERE) / "work/platform/.git").exists(), "needs the platform checkout (CI: work/platform)")
    def test_every_registered_app_has_a_page(self) -> None:
        registry = tomllib.loads(build.git(Path(build.HERE) / "work/platform", "show", "HEAD:apps.toml"))
        for a in registry.get("apps", []):
            self.assertTrue((build.PAGES / f"{a['name']}.toml").exists(), f"{a['name']} has no pages/{a['name']}.toml")


class ReleaseGate(unittest.TestCase):
    """Content marked `since`/`until` a platform release (build.gate, build.gate_html): the P5/P6 packages text
    shows once paperboat releases after v0.2.8, and the text it replaces until then."""

    def test_since_and_until(self) -> None:
        since, until = {"since": "0.2.9"}, {"until": "v0.2.9"}
        for release, new in ((None, False), ("v0.2.8", False), ("v0.2.9-rc.1", False), ("v0.2.9", True), ("0.3.0", True)):
            self.assertEqual(build.released(since, release), new, release)
            self.assertEqual(build.released(until, release), not new, release)
            self.assertTrue(build.released({}, release))
        with self.assertRaises(ValueError):
            build.released({"since": "soon"}, "v0.2.8")

    def test_gate_drops_list_tables_only(self) -> None:
        from unittest import mock
        c = {"label": "X", "step": [{"title": "a", "until": "0.3.0"}, {"title": "b", "since": "0.3.0"}, {"title": "c"}],
             "tags": ["t"], "works": {"apps": ["Y"]}}
        self.assertEqual([x["title"] for x in build.gate(c, "v0.2.8")["step"]], ["a", "c"])
        self.assertEqual([x["title"] for x in build.gate(c, "v0.3.0")["step"]], ["b", "c"])
        self.assertEqual(build.gate(c, None)["tags"], ["t"])

    def test_gate_html(self) -> None:
        text = "A<!-- since 0.3.0 -->new<!-- /since --><!-- until 0.3.0 -->old<!-- /until -->Z"
        self.assertEqual(build.gate_html(text, "v0.2.8"), "AoldZ")
        self.assertEqual(build.gate_html(text, None), "AoldZ")
        self.assertEqual(build.gate_html(text, "v0.3.1"), "AnewZ")

    def test_the_release_read_and_its_fallback(self) -> None:
        from unittest import mock
        with mock.patch.dict(build.os.environ, {"PAPERBOAT_RELEASE": "v9.9.9"}):
            self.assertEqual(build.platform_release(), "v9.9.9")
        with mock.patch.dict(build.os.environ, {"PAPERBOAT_RELEASE": ""}):
            self.assertIsNone(build.platform_release())
        env = {k: v for k, v in build.os.environ.items() if k != "PAPERBOAT_RELEASE"}
        with mock.patch.dict(build.os.environ, env, clear=True), \
                mock.patch.object(build.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertIsNone(build.platform_release())

    def test_an_apps_own_release(self) -> None:
        """`since = "julix 0.1.8"` waits for Julix's own release, read beside paperboat's; a bare version is still
        paperboat's, and a release that isn't known shows the text from before."""
        since, until = {"since": "julix 0.1.8"}, {"until": "julix v0.1.8"}
        for julix, new in ((None, False), ("v0.1.7", False), ("v0.1.8-rc.1", False), ("v0.1.8", True), ("v0.2.0", True)):
            releases = {"paperboat": "v9.9.9", "julix": julix}
            self.assertEqual(build.released(since, releases), new, julix)
            self.assertEqual(build.released(until, releases), not new, julix)
        self.assertFalse(build.released(since, "v9.9.9"))                       # paperboat's tag alone: not Julix's
        self.assertFalse(build.released(since, {"paperboat": "v9.9.9"}))
        self.assertTrue(build.released({"since": "0.2.9"}, {"paperboat": "v0.2.9", "julix": None}))
        for bad in ("julix soon", "Julix 0.1.8", "julix 0.1.8 x"):
            with self.assertRaises(ValueError):
                build.released({"since": bad}, {})
        text = "A<!-- since julix 0.1.8 -->new<!-- /since --><!-- until julix 0.1.8 -->old<!-- /until -->Z"
        self.assertEqual(build.gate_html(text, {"julix": "v0.1.7"}), "AoldZ")
        self.assertEqual(build.gate_html(text, {"julix": "v0.1.8"}), "AnewZ")
        self.assertIn("paperboat", build.gated_repos())   # no app gate is left since simplicial 0.3.0

    def test_an_apps_release_read_and_its_fallback(self) -> None:
        from unittest import mock
        with mock.patch.dict(build.os.environ, {"JULIX_RELEASE": "v0.1.8"}):
            self.assertEqual(build.latest_release("julix"), "v0.1.8")
        env = {k: v for k, v in build.os.environ.items() if not k.endswith("_RELEASE")}
        seen = []
        def offline(req, timeout):
            seen.append(req.full_url)
            raise OSError("offline")
        with mock.patch.dict(build.os.environ, env, clear=True), mock.patch.object(build.urllib.request, "urlopen", offline):
            self.assertIsNone(build.latest_release("malachite"))
        self.assertEqual(seen, ["https://api.github.com/repos/paperboatlab/malachite/releases/latest"])

    def test_download_package_and_station_instructions(self) -> None:
        page = build.download_page()
        self.assertIn("<h3>Make your own</h3>", page)
        self.assertIn("paperboat package make mytools", page)
        self.assertIn("Simplicial, from 0.4.1, refuses it", page)
        self.assertNotIn("or one an Articula older than 0.4.0 made on its FMU path, still builds", page)
        self.assertNotIn("one on Articula&#x27;s FMU path", page)

    def test_packages_text_needs_no_release(self) -> None:
        page = build.download_page()
        self.assertNotIn("<!-- since", page)
        self.assertIn("Then add packages", page)
        self.assertIn("launcher-packages-light.webp", page)
        self.assertIn("is running; try again when it is done", page)
        self.assertIn("paperboat runtime prune", page)
        self.assertIn("you have 0.3.0, older", page)
        self.assertIn("--dry-run", page)

    def test_download_targets_match_each_package(self) -> None:
        """Each button's pattern matches its own file of the release, and no other (paperboat v0.4.0's assets)."""
        import re
        page = build.download_page()
        files = ["paperboat-0.4.0-Darwin.pkg", "paperboat-cli-0.4.0-1.x86_64.rpm", "paperboat-cli_0.4.0-1_amd64.deb",
                 "paperboat-devel-0.4.0-1.x86_64.rpm", "paperboat-devel_0.4.0-1_amd64.deb",
                 "paperboat-launcher-0.4.0-1.x86_64.rpm", "paperboat-launcher-0.4.0-arm64.dmg",
                 "paperboat-launcher_0.4.0-1_amd64.deb", "SHA256SUMS"]
        pats = re.findall(r'\["(Launcher|CLI|Devel)", /(.+?)/\]', page)
        seen = []
        for label, pat in pats:
            hits = [f for f in files if re.search(pat, f)]
            if not hits:
                continue   # Windows: not packaged yet
            self.assertEqual(len(hits), 1, (label, pat, hits))
            kind = "launcher" if "launcher" in hits[0] else "devel" if "devel" in hits[0] else "cli"
            self.assertEqual(kind, label.lower(), hits[0])
            seen += hits
        self.assertEqual(sorted(seen), sorted(files[:-1]))

    def test_station_module_in_the_build_image(self) -> None:
        """A C++ station's module built in Paperboat's build image (paperboat#300, v0.4.0) and run in its station host
        (paperboat#301, v0.5.0, which Simplicial 0.3.0 needs): /download/ and Simplicial's pack say so plainly, with no
        host rebuild left. Articula's export builds it in its 0.2.0, on its page and in Malachite's connect steps."""
        page = build.download_page()
        self.assertIn("built in a container too", page)
        self.assertIn("paperboat module build ~/flows", page)
        self.assertIn("paperboat module toolkits ~/flows", page)
        self.assertIn("paperboat-station", page)
        self.assertNotIn("still needs CMake and a C++ compiler", page)

    def test_paperboat_050_and_simplicial_030(self) -> None:
        self.assertNotIn("simplicial", build.gated_repos())
        page = build.download_page()
        self.assertIn("paperboat package add julia https://github.com/paperboatlab/JulixPlot.jl@v0.2.0", page)
        self.assertNotIn("package install julixplot", page)
        self.assertIn("restarts on its own once nothing runs in it", page)
        self.assertIn("paperboat update --install", page)

    def test_paperboat_060(self) -> None:
        """Paperboat 0.6.0 (cb004df): Node.js for Malachite and Julix (app install warns, app open refuses, the rpm and
        deb recommend nodejs; node and brew found on macOS from the Finder), where each app came from (its GitHub
        release), app update installing again the add-ons an app hosts and doctor saying stale ones, with paperboat#537,
        an index entry's prebuilt plugin (optimization 0.2.3), an app's app.toml in an index and app check, #538's
        libraries; the retaken Launcher shots. No page carries a 0.6.0 gate any more, and the .pbr file type is said on
        /download/ (Paperboat 0.7.0) and on Simplicial's Explore page."""
        page = build.download_page()
        for text in ("Node.js 22.18 or newer", "the rpm and the deb recommend nodejs", "opening it refuses, naming the command",
                     "its GitHub release", "macOS 14+ · Apple silicon",
                     "paperboat app update simplicial", "paperboat package doctor says when one went in for another version",
                     "paperboat/issues/537", "paperboat package remove optimization", "prebuilt WebAssembly plugin",
                     "from its 0.2.3", "packages/&lt;app&gt;/&lt;version&gt;/app.toml", "check_index", "paperboat app check",
                     "mesa-libgbm and alsa-lib", "libgbm1", "paperboat/issues/538", "Malachite, Julix and Simplicial installed"):
            self.assertIn(text, page)
        for app in ("simplicial", "malachite"):
            self.assertNotIn('"0.6.0"', (build.PAGES / f"{app}.toml").read_text())
        self.assertIn("A results file (.pbr) opens in the app that wrote it", page)   # from 0.7.0, on /download/
        for shot in ("launcher-apps", "launcher-packages"):
            for theme in ("light", "dark"):
                self.assertTrue((build.PAGES / "download" / f"{shot}-{theme}.webp").exists())

# A stand-in for `malachite hub site` (build_hub): it reads the hub's settings from .paperboat/ only, as Malachite 0.14.0
# does (a hub with no .paperboat/hub.toml fails), writes a small export, records how it was called (with the guides
# file it was given) and which dot folders the hub held, and fails on a hub holding BROKEN, as --check does on an error.
FAKE_MALACHITE = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:2] == ["hub", "site"], args
hub, out = Path(args[2]), Path(args[3])
if not (hub / ".paperboat/hub.toml").is_file():
    sys.exit("error: " + str(hub) + " is not a hub: no .paperboat/hub.toml")
opt = lambda k: args[args.index(k) + 1] if k in args else None
out.mkdir(parents=True, exist_ok=True)
(out / "reader/fonts").mkdir(parents=True, exist_ok=True)
(out / "help").mkdir(exist_ok=True)
title = (hub / "index.md").read_text().splitlines()[0].lstrip("# ")
(out / "index.html").write_text(f'<html><body><h1>{title}</h1><a href="getting-started.html">Start</a> '
                                f'<a href="getting-started.html#run-it">Run it</a></body></html>')
(out / "getting-started.html").write_text('<html><body><h2 id="run-it">Run it</h2>'
                                          '<a href="https://paperboatlab.org/docs/paperboat/0.6.0/concepts/hubs.html">hubs</a></body></html>')
(out / "help/demo.panel.figure.html").write_text('<meta http-equiv="refresh" content="0; url=../getting-started.html#run-it">')
(out / "reader/contents.json").write_text(json.dumps({"schema": "malachite-reader-contents/1", "version": opt("--version")}))
(out / "reader/search.json").write_text(json.dumps({"schema": "malachite-reader-search/1", "pages": [
    {"page": "index", "title": title, "headings": ["Run it"], "text": "Hello from the hub", "url": "index.html"}]}))
(out / "args.json").write_text(json.dumps({"args": args, "guides": json.loads(Path(opt("--guides")).read_text()),
                                           "dot_folders": sorted(p.name for p in hub.iterdir() if p.name.startswith("."))}))
sys.exit(1 if (hub / "BROKEN").exists() else 0)
"""


class HubDocs(unittest.TestCase):
    """A guide (an app's docs, or the platform's), a Malachite hub (it has .paperboat/hub.toml, or .malachite/hub.toml in
    a tag from before Malachite 0.14.0): main and each release whose tag carries the hub exported by `malachite hub
    site` at /docs/<app>/<version>/; a release from before it isn't published."""

    def build(self, work: Path, out: Path, malachite: Path, *extra: str) -> None:
        old_argv, old_env = sys.argv, dict(__import__("os").environ)
        try:
            for fetch in (["--fetch"], []):
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused",
                            "--malachite", str(malachite), *fetch, *extra]
                self.assertEqual(build.main(), 0)
        finally:
            sys.argv = old_argv
            __import__("os").environ.clear(); __import__("os").environ.update(old_env)

    def test_the_platform_main_a_hub(self) -> None:
        """The platform's main as a hub: /docs/paperboat/next/ is its export, the Launcher's help pages lead into it,
        and /paperboat/ (its old docs, which every Launcher's Help falls back to) and /docs/launcher/ lead to it."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            ids = lambda app, *i: json.dumps({"schema": "paperboat-help-ids/1", "app": app, "ids": [{"id": x} for x in i]})
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
            init_repo(work / "platform", {"apps.toml": "", "docs/.paperboat/hub.toml": 'name = "Paperboat docs"\n',
                                          "docs/index.md": "# Paperboat\n",
                                          "docs/export/launcher/help-ids.json": ids("launcher", "demo.panel.figure"),
                                          "docs/export/paperboat/help-ids.json": ids("paperboat")}, branch="main")
            self.build(work, out, malachite)
            org = build.SITE_ORG_URL
            called = json.loads((out / "docs/paperboat/next/args.json").read_text())
            self.assertIn("--unreleased", called["args"])
            self.assertIn(f'url={org}docs/paperboat/next/getting-started.html#run-it',
                          (out / "docs/launcher/next/help/demo.panel.figure.html").read_text())
            for index in ("docs/paperboat", "paperboat", "docs/launcher"):
                self.assertIn(f'url={org}docs/paperboat/next/getting-started.html"', (out / index / "index.html").read_text())
            self.assertEqual(sorted(p.name for p in (out / "paperboat").iterdir()), ["index.html"])   # nothing else there

    def test_next_and_the_releases_carrying_the_hub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out, remote = tmp / "work", tmp / "out", tmp / "remotes/demo"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            # v0.4.0 from before the hub (rst); then the docs become a hub, released in v0.5.0
            init_repo(remote, {"docs/index.rst": "Demo\n====\n\nOld.\n", **{f"docs/{k}": v for k, v in export("demo").items()}},
                      branch="main")
            git(remote, "tag", "v0.4.0")
            git(remote, "rm", "-q", "-r", "docs")
            init_repo(remote, {"docs/.paperboat/hub.toml": 'name = "Demo docs"\n', "docs/index.md": "# Demo hub\n",
                               **{f"docs/{k}": v for k, v in export("demo").items()}}, branch="main")
            git(remote, "tag", "v0.5.0")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "demo"\nlabel = "Demo"\nrepo = "{remote}"\n',
                                          "docs/index.rst": "Paperboat\n=========\n\nThe platform.\n"}, branch="main")
            self.build(work, out, malachite)
            org = build.SITE_ORG_URL

            # next: the hub's export, told its version, the guides, the site's versions and its merged search
            called = json.loads((out / "docs/demo/next/args.json").read_text())
            args = called["args"]
            self.assertTrue(args[2].endswith("/docs"), args)
            self.assertEqual(args[3], str(out / "docs/demo/next"))
            for flag in (["--check"], ["--version", "next"], ["--unreleased"], ["--site", f"{org}versions.json"],
                         ["--search", f"{org}_hub/search.json"]):
                self.assertIn(" ".join(flag), " ".join(args))
            self.assertEqual(called["guides"]["demo"], f"{org}docs/demo/next/")
            self.assertEqual(called["guides"]["paperboat"], f"{org}docs/paperboat/")   # the platform's: no hub yet
            self.assertTrue((out / "docs/demo/next/help/demo.panel.figure.html").exists())   # F1's address, the export's
            # the release carrying the hub: exported, told it is a release build; /docs/demo/ leads to it
            called = json.loads((out / "docs/demo/0.5.0/args.json").read_text())
            self.assertNotIn("--unreleased", called["args"])
            self.assertEqual(called["guides"]["demo"], f"{org}docs/demo/0.5.0/")
            self.assertIn(f"url={org}docs/demo/0.5.0/getting-started.html", (out / "docs/demo/index.html").read_text())
            self.assertIn(f"url={org}docs/demo/0.5.0/getting-started.html", (out / "apps/demo/index.html").read_text())
            # the release from before the hub: not published, anywhere
            self.assertFalse((out / "docs/demo/0.4.0").exists())
            self.assertEqual(sorted(p.name for p in (out / "apps/demo").iterdir()), ["index.html"])
            self.assertFalse((out / "paperboat").exists())
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d["status"]) for d in entry["docs"]], [("next", "ok"), ("0.5.0", "ok")])
            self.assertEqual(entry["version"], "0.5.0")
            # versions.json: the reader's guides and versions beside the site's own keys
            versions = json.loads((out / "versions.json").read_text())
            self.assertEqual(versions["schema"], "malachite-reader-versions/1")
            self.assertIn("sites", versions)
            demo = next(g for g in versions["guides"] if g["id"] == "demo")
            self.assertEqual(demo["name"], "Demo")
            self.assertEqual(demo["versions"], [{"id": "next", "unreleased": True, "url": f"{org}docs/demo/next/"},
                                                {"id": "0.5.0", "url": f"{org}docs/demo/0.5.0/", "note": "newest"}])
            self.assertNotIn("paperboat", [g["id"] for g in versions["guides"]])
            # _hub/search.json: the reader's merged search with each page's guide and version, and the top bar's items
            search = json.loads((out / "_hub/search.json").read_text())
            self.assertEqual(search["schema"], "malachite-reader-search/1")
            self.assertEqual({(p["guide"], p["version"], p["url"]) for p in search["pages"]},
                             {("demo", "next", f"{org}docs/demo/next/index.html"), ("demo", "0.5.0", f"{org}docs/demo/0.5.0/index.html")})
            self.assertTrue(any(i["site"] == "Demo · next" and i["title"] == "Demo hub" for i in search["items"]))
            # its links into another guide warn; its own resolve
            broken = build.check_links(out, org)
            self.assertEqual([b for b in broken if b[0].startswith("docs/demo/") and not b[2].endswith(build.HUB_XREF_NOTE)], [])
            self.assertEqual(build.links_report(out, org), 0)

            # a hub the check fails: the version fails, and the last good build stays
            prev = tmp / "previous"
            import shutil
            shutil.copytree(out, prev)
            (remote / "docs/BROKEN").write_text("")
            git(remote, "add", ".")
            git(remote, "commit", "-q", "-m", "broken")
            shutil.rmtree(work / "demo")   # a fresh clone: its main is the remote's
            self.build(work, out, malachite, "--previous", str(prev))
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual(entry["docs"][0]["status"], "stale")
            self.assertTrue((out / "docs/demo/next/index.html").exists())
            self.assertEqual((out / "docs/demo/next/index.html").read_text().count("<aside"), 1)   # the kept export, once

    def test_every_page_under_docs_carries_the_notice(self) -> None:
        """The whole build: the index, each export's pages and redirects and the guide's own redirect have the notice
        (docs-notice.html) once; the homepage, 404 and the old addresses outside /docs/ don't; no data file says it."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
            init_repo(work / "platform", {"apps.toml": "", "docs/.paperboat/hub.toml": 'name = "Paperboat docs"\n',
                                          "docs/index.md": "# Paperboat\n"}, branch="main")
            self.build(work, out, malachite)
            words = DocsNotice.SENTENCE
            inside = sorted(p.relative_to(out).as_posix() for p in (out / "docs").rglob("*.html"))
            for rel in ("docs/index.html", "docs/paperboat/next/index.html", "docs/paperboat/index.html"):
                self.assertIn(rel, inside)
            for rel in inside:
                self.assertEqual((out / rel).read_text().count(words), 1, rel)
            for rel in ("index.html", "404.html", "paperboat/index.html", "download/index.html"):
                self.assertNotIn(words, (out / rel).read_text(), rel)
            for found in out.rglob("*.json"):
                self.assertNotIn("not yet finished", found.read_text(), found.name)

    def test_a_tag_keeping_the_old_settings_folder(self) -> None:
        """A tag from before Malachite 0.14.0 keeps docs/.malachite/: its export is told docs/.paperboat/, renamed in the
        extracted copy of that version, and the repository keeps its folder. A .malachite/ with no hub.toml is no hub."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out, remote = tmp / "work", tmp / "out", tmp / "remotes/demo"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            hub = lambda folder, title: {f"docs/{folder}/hub.toml": 'name = "Demo docs"\n', f"docs/{folder}/reader.toml": 'title = "Demo docs"\n',
                                         "docs/index.md": f"# {title}\n", **{f"docs/{k}": v for k, v in export("demo").items()}}
            # v0.3.0: a .malachite/ with no hub.toml; v0.4.0 and v0.5.0: hubs in the old folder; v0.6.0 and main: in the new one
            init_repo(remote, {"docs/.malachite/reader.toml": 'title = "Demo docs"\n', "docs/index.md": "# Demo hub\n"}, branch="main")
            git(remote, "tag", "v0.3.0")
            for tag in ("v0.4.0", "v0.5.0"):
                git(remote, "rm", "-q", "-r", "docs")
                init_repo(remote, hub(".malachite", f"Demo {tag}"), branch="main")
                git(remote, "tag", tag)
            git(remote, "rm", "-q", "-r", "docs")
            init_repo(remote, hub(".paperboat", "Demo v0.6.0"), branch="main")
            git(remote, "tag", "v0.6.0")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "demo"\nlabel = "Demo"\nrepo = "{remote}"\n',
                                          "docs/index.rst": "Paperboat\n=========\n\nThe platform.\n"}, branch="main")
            self.build(work, out, malachite)

            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d["status"]) for d in entry["docs"]],
                             [("next", "ok"), ("0.6.0", "ok"), ("0.5.0", "ok"), ("0.4.0", "ok")])   # 0.3.0: no hub
            self.assertEqual(entry["version"], "0.6.0")
            for name in ("next", "0.6.0", "0.5.0", "0.4.0"):   # each export was told .paperboat/ and nothing else
                self.assertEqual(json.loads((out / "docs/demo" / name / "args.json").read_text())["dot_folders"], [".paperboat"], name)
            self.assertFalse((out / "docs/demo/0.3.0").exists())
            # the repository keeps what it had: the old tags their .malachite/, main its .paperboat/
            self.assertEqual(git(work / "demo", "ls-tree", "-r", "--name-only", "v0.5.0", "docs/.malachite"),
                             "docs/.malachite/hub.toml\ndocs/.malachite/reader.toml")
            self.assertEqual(git(work / "demo", "ls-tree", "--name-only", "v0.5.0", "docs/.paperboat"), "")
            self.assertEqual(git(work / "demo", "ls-tree", "-r", "--name-only", "v0.6.0", "docs/.paperboat"),
                             "docs/.paperboat/hub.toml\ndocs/.paperboat/reader.toml")
            self.assertEqual(git(work / "demo", "status", "--porcelain"), "")
            # the helper alone: renames once, leaves a folder already there, and is_hub wants the hub.toml
            docs = tmp / "docs"
            (docs / ".malachite").mkdir(parents=True)
            self.assertFalse(build.is_hub(docs))
            (docs / ".malachite/hub.toml").write_text("")
            self.assertTrue(build.is_hub(docs))
            build.rename_old_hub_folder(docs)
            self.assertEqual(sorted(p.name for p in docs.iterdir()), [".paperboat"])
            build.rename_old_hub_folder(docs)
            self.assertTrue(build.is_hub(docs))

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_the_newest_releases_of_a_guide_only(self) -> None:
        """A guide keeps its KEPT_RELEASES newest releases, and the one its release branch stands for; an address of
        an older one leads to the same help topic or page of the newest."""
        self.assertEqual(build.KEPT_RELEASES, 5)
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out, remote = tmp / "work", tmp / "out", tmp / "remotes/demo"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            init_repo(remote, {"docs/.paperboat/hub.toml": 'name = "Demo docs"\n', "docs/index.md": "# Demo hub\n"}, branch="main")
            for minor in range(1, 12):   # v0.1.0 to v0.11.0: by version, not by name
                git(remote, "tag", f"v0.{minor}.0")
            git(remote, "branch", "release")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "demo"\nlabel = "Demo"\nrepo = "{remote}"\n'}, branch="main")
            self.build(work, out, malachite)
            kept = ["next", "0.11.0", "0.10.0", "0.9.0", "0.8.0", "0.7.0"]
            self.assertCountEqual([p.name for p in (out / "docs/demo").iterdir() if p.is_dir()], kept)
            versions = json.loads((out / "versions.json").read_text())
            self.assertEqual([v["id"] for g in versions["guides"] for v in g["versions"]], kept)
            self.assertEqual({p["version"] for p in json.loads((out / "_hub/search.json").read_text())["pages"]}, {"next", "0.11.0"})
            # what the browser is sent to, with the pages that are really there
            old, new = "/docs/demo/0.6.0/", "/docs/demo/0.11.0/"
            leads = {old + "help/demo.panel.figure.html": new + "help/demo.panel.figure.html",
                     old + "getting-started.html": new + "getting-started.html", old + "gone.html": "/docs/demo/", old: "/docs/demo/"}
            have = [f"/{p.relative_to(out)}" for p in out.rglob("*.html")]
            self.assertEqual(not_found_leads((out / "404.html").read_text(), have, list(leads)), leads)

            # a release branch still at an older release: that one stays, in its place
            repo = tmp / "behind"
            init_repo(repo, {"docs/index.md": "# Demo\n"}, branch="main")
            git(repo, "tag", "v0.1.0")
            git(repo, "branch", "release")
            for minor in range(2, 8):
                git(repo, "commit", "-q", "--allow-empty", "-m", str(minor))
                git(repo, "tag", f"v0.{minor}.0")
            self.assertEqual([v["version"] for v in build.discover_versions(repo, max_tags=build.KEPT_RELEASES)],
                             ["v0.7.0", "v0.6.0", "v0.5.0", "v0.4.0", "v0.3.0", "v0.1.0", "dev"])

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_a_page_a_release_lacks_opens_in_the_newest_release(self) -> None:
        """A page that a published older release lacks: in the newest release, and in next only when that hasn't it
        either; the same for a help address, for a moved page and for the page under its old address."""
        sites = [{"site": "paperboat", "kind": "platform", "version": "0.12.0",
                  "docs": [{"version": v, "status": "ok"} for v in ("next", "0.12.0", "0.11.2")]}]
        newest, nxt, old = (f"/docs/paperboat/{v}/" for v in ("0.12.0", "next", "0.11.2"))
        have = [newest + p for p in ("guides/run/simulate.html", "help/a.html", "guides/run/lost.html", "user/commands.html",
                                   "reference/launcher.html")]
        have += [nxt + p for p in ("guides/run/simulate.html", "help/a.html", "help/b.html", "guides/run/new.html",
                                   "reference/commands.html", "user/launcher.html")]
        cases = {
            "guides/run/simulate.html#results": newest + "guides/run/simulate.html#results",
            "help/a.html": newest + "help/a.html",
            "help/b.html": nxt + "help/b.html",   # only next has it
            "guides/run/new.html": nxt + "guides/run/new.html",
            "guides/run/gone.html": "",   # no version has it
            "user/launcher.html": newest + "reference/launcher.html",   # moved: the newest release's new page
            "reference/commands.html": nxt + "reference/commands.html",   # next's own address before an old one
        }
        page = build.not_found_page(sites)
        leads = {old + a: b for a, b in cases.items()}
        self.assertEqual(not_found_leads(page, have, list(leads)), leads)
        # a page next has lost is still in the release, and a new address is found under the release's old one
        leads = {nxt + "guides/run/lost.html": newest + "guides/run/lost.html"}
        self.assertEqual(not_found_leads(page, have, list(leads)), leads)
        leads = {old + "reference/commands.html": newest + "user/commands.html"}
        self.assertEqual(not_found_leads(page, [p for p in have if p != nxt + "reference/commands.html"], list(leads)), leads)

    def test_the_link_check_says_where_a_missing_page_leads(self) -> None:
        """--check-links on a link to a page a release lacks: a notice naming the newest release when that has it, else
        next; an error when 404.html would open a page without the heading, and for a page that next has lost."""
        org = "https://paperboatlab.org/"
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            def write(rel: str, text: str = "") -> None:
                (site / rel).parent.mkdir(parents=True, exist_ok=True)
                (site / rel).write_text(text)
            write("sites.json", json.dumps([{"site": "paperboat", "version": "0.12.0",
                                             "docs": [{"url": f"docs/paperboat/{v}/"} for v in ("next", "0.12.0", "0.11.2")]}]))
            write("docs/paperboat/0.12.0/both.html")
            write("docs/paperboat/next/both.html", '<h2 id="later">Later</h2>')
            write("docs/paperboat/0.12.0/kept.html")
            write("docs/paperboat/next/new.html")
            write("docs/paperboat/0.12.0/user/commands.html")   # moved to reference/commands, in no version yet
            said = lambda: {link: why for page, link, why in build.check_links(site, org)}
            links = {"both.html": build.NEWEST_NOTE, "kept.html": build.NEWEST_NOTE, "new.html": build.NEXT_NOTE,
                     "reference/commands.html": build.OLD_NOTE, "both.html#later": "no such page"}
            write("docs/paperboat/0.11.2/a.html", "".join(f'<a href="{link}">x</a>' for link in links))
            self.assertEqual(said(), links)
            write("docs/paperboat/0.11.2/a.html")
            write("docs/paperboat/next/a.html", '<a href="kept.html">x</a><a href="reference/commands.html">y</a>')
            self.assertEqual(said(), {"kept.html": "no such page", "reference/commands.html": "no such page"})
            self.assertEqual(build.links_report(site, org), 1)

    def test_the_malachite_release_or_one_given(self) -> None:
        self.assertRegex(build.MALACHITE, r"^v\d+\.\d+\.\d+$")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            self.assertIsNone(build.malachite_bin(work))   # not fetched
            exe = work / "malachite-release" / build.MALACHITE / f"malachite-{build.MALACHITE[1:]}/bin/malachite"
            exe.parent.mkdir(parents=True)
            exe.write_text("")
            self.assertEqual(build.malachite_bin(work), exe)
            self.assertEqual(build.malachite_bin(work, work / "checkout"), (work / "checkout/bin/malachite").resolve())
            self.assertEqual(build.malachite_bin(work, exe), exe.resolve())


class DocsNotice(unittest.TestCase):
    """docs-notice.html (docs_notice): the "not yet finished" notice on every HTML page under /docs/, once, from one
    file; nothing outside /docs/ carries it, and the docs' search never sees its words."""

    SENTENCE = "We are working on the documentation, this is not yet finished. The official documentation will be in 1.0.0."
    FULL = '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>A</title>\n</head>\n<body class="x">\n<h1>A</h1>\n</body>\n</html>\n'
    BARE = '<meta http-equiv="refresh" content="0; url=../hubs.html">'
    PAGES = {"docs/index.html": FULL, "docs/demo/0.5.0/hubs.html": FULL, "docs/demo/0.5.0/help/a.html": BARE,
             "index.html": FULL, "apps/demo/index.html": FULL, "toolkits/control/index.html": FULL, "404.html": FULL}

    def site(self, root: Path) -> None:
        for rel, text in self.PAGES.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)

    def test_every_page_under_docs_has_it_once_and_none_outside(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.site(root)
            self.assertEqual(build.docs_notice(root / "docs"), 3)
            first = {rel: (root / rel).read_text() for rel in self.PAGES}
            self.assertEqual(build.docs_notice(root / "docs"), 3)   # a page reused from the last deploy has it: not twice
            for rel, text in first.items():
                self.assertEqual((root / rel).read_text(), text, rel)
                inside = rel.startswith("docs/")
                self.assertEqual(text.count("<aside"), int(inside), rel)
                self.assertEqual(text.count(self.SENTENCE), int(inside), rel)
                if not inside:
                    self.assertEqual(text, self.PAGES[rel], rel)   # untouched
            page = first["docs/demo/0.5.0/hubs.html"]   # the style in the head, the note first in the body, the page after it
            self.assertLess(page.index("<style>"), page.index("</head>"))
            self.assertRegex(page, r'<body class="x">\n<!--docs-notice--><aside class="pb-docs-notice"')
            self.assertLess(page.index("<aside"), page.index("<h1>A</h1>"))
            self.assertTrue(first["docs/demo/0.5.0/help/a.html"].startswith("<!--docs-notice--><style>"))   # no head or body: at its start

    def test_the_file_is_the_only_place_to_take_it_off(self) -> None:
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.site(root)
            build.docs_notice(root / "docs")
            self.assertEqual((root / "docs/index.html").read_text().count("<aside"), 1)
            with mock.patch.object(build, "DOCS_NOTICE", root / "gone.html"):
                self.assertEqual(build.docs_notice(root / "docs"), 3)   # a reused page's notice goes too
            for rel, text in self.PAGES.items():
                self.assertEqual((root / rel).read_text(), text, rel)

    def test_the_words_and_the_look(self) -> None:
        head, body = build.docs_notice_parts()
        aside = re.search(r"<aside\b[^>]*>(.*?)</aside>", body, re.S)
        self.assertEqual(aside[1], self.SENTENCE)   # the owner's words as given: no link, icon, emoji or markup
        self.assertIn('role="note"', body)
        self.assertIn('aria-label="Documentation status"', body)
        self.assertNotIn("<aside", head)
        style = re.search(r"<style>(.*?)</style>", head, re.S)[1]
        self.assertNotRegex(style, r"#[0-9a-fA-F]{3,8}\b")   # the tokens, no new colour
        self.assertNotRegex(style, r"rgb|hsl|font-weight|position:\s*(fixed|sticky)")   # quiet, and it scrolls away
        for token in ("--surface-sunken", "--text-muted", "--line", "--size-sm", "--font-sans"):
            self.assertIn(f"var({token})", style)
        self.assertRegex(style, r"@media print \{ \.pb-docs-notice \{ display: none; \} \}")   # not printed
        self.assertNotIn("<button", body)   # no close button


def not_found_leads(page: str, have: list[str], paths: list[str], agent: str = "") -> dict[str, str]:
    """Where 404.html's script (`page`), run in Node.js, sends each of the addresses `paths` ("" when it stays) on a
    site with the pages `have`, in a browser that calls itself `agent`."""
    script = page.split("<script>")[1].split("</script>")[0]
    harness = (f"const have = new Set({json.dumps(have)}); const out = {{}};\n"
               f"for (const path of {json.dumps(paths)}) {{\n"
               "  let went = '';\n"
               "  const [pathname, hash] = path.split('#');\n"
               "  const location = { pathname, hash: hash ? '#' + hash : '', replace: (to) => { went = to; } };\n"
               "  const fetch = async (u) => ({ ok: have.has(u) });\n"
               f"  await new Function('location', 'fetch', 'navigator', {json.dumps(script)} + ';return new Promise((r) => setTimeout(r, 0));')(location, fetch, {{ userAgent: {json.dumps(agent)} }});\n"
               "  out[path] = went;\n}\nconsole.log(JSON.stringify(out));\n")
    res = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True)
    if res.returncode:
        raise AssertionError(res.stderr)
    return json.loads(res.stdout)


class NotFound(unittest.TestCase):
    """/404.html (not_found_page): the addresses installed apps open from before the guides were hubs lead to the newest
    docs of that guide, the same help id or page when it has it, else the guide's start."""

    SITES = [{"site": "apps/julix", "kind": "app", "version": "0.5.2",
              "docs": [{"version": "next", "status": "ok"}, {"version": "0.5.2", "status": "ok"}, {"version": "0.5.1", "status": "failed"}]},
             {"site": "paperboat", "kind": "platform", "version": "next", "docs": [{"version": "next", "status": "ok"}]},
             {"site": "toolkits/base", "kind": "toolkit", "version": "v0.6.0",
              "versions": [{"version": v, "status": "failed" if v == "v0.5.0" else "ok"} for v in ("v0.6.0", "v0.5.1", "v0.5.0", "dev")]}]

    def test_the_guides_and_their_versions(self) -> None:
        page = build.not_found_page(self.SITES)
        self.assertIn('const GUIDES = {"julix": ["0.5.2", "next"], "paperboat": ["next"]};', page)
        self.assertIn('const TOOLKITS = {"base": ["v0.6.0", "v0.5.1", "dev"]};', page)
        self.assertIn('<a href="/docs/">All docs</a>', page)

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_where_a_moved_page_leads(self) -> None:
        """The new guides: a page under its old address opens at its new one, in next, in a release that has it and from
        a release that is gone; a release from before the move sends a new address to next."""
        have = ["/docs/julix/1.0.0/guides/write/new-script.html", "/docs/julix/1.0.0/guides/run/stop-or-restart.html",
                "/docs/julix/next/guides/write/new-script.html", "/docs/julix/1.0.0/guides/run/index.html",
                "/docs/julix/0.10.1/guides/new-script.html", "/docs/paperboat/next/guides/install/index.html",
                "/docs/paperboat/next/guides/install/update.html", "/docs/paperboat/next/guides/organise/screenshot.html",
                "/docs/paperboat/0.15.1/user/install.html"]
        sites = [{"site": "apps/julix", "kind": "app", "version": "1.0.0",
                  "docs": [{"version": v, "status": "ok"} for v in ("next", "1.0.0", "0.10.1")]},
                 {"site": "paperboat", "kind": "platform", "version": "0.15.1",
                  "docs": [{"version": v, "status": "ok"} for v in ("next", "0.15.1")]}]
        cases = {
            "/docs/paperboat/next/user/install.html": "/docs/paperboat/next/guides/install/index.html",   # by system: below
            "/docs/paperboat/next/user/install.html#updating": "/docs/paperboat/next/guides/install/update.html",   # its own line
            "/docs/paperboat/next/user/install.html#install": "/docs/paperboat/next/guides/install/index.html#install",
            "/docs/paperboat/next/user/install.html#new": "/docs/paperboat/next/guides/install/index.html#new",   # none: kept
            "/docs/julix/1.0.0/guides/new-script.html#variations": "/docs/julix/1.0.0/guides/write/new-script.html#variations",
            "/docs/julix/1.0.0/guides/new-script": "/docs/julix/1.0.0/guides/write/new-script.html",
            "/docs/julix/0.9.0/guides/new-script.html": "/docs/julix/1.0.0/guides/write/new-script.html",   # a release that is gone
            "/apps/julix/guides/new-script.html": "/docs/julix/1.0.0/guides/write/new-script.html",
            "/docs/julix/1.0.0/guides/index.html#run": "/docs/julix/1.0.0/guides/run/index.html",
            "/docs/paperboat/0.15.1/guides/organise/screenshot.html": "/docs/paperboat/next/guides/organise/screenshot.html",
            "/docs/paperboat/0.15.1/guides/install/": "/docs/paperboat/next/guides/install/index.html",
            "/docs/paperboat/0.9.0/user/install.html": "/docs/paperboat/0.15.1/user/install.html",   # still there: not moved yet
            "/docs/julix/next/guides/run-code.html": "",   # its new page isn't there either
        }
        self.assertEqual(not_found_leads(build.not_found_page(sites), have, list(cases)), cases)

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_a_new_address_leads_to_a_guides_old_page(self) -> None:
        """The guides are rewritten one at a time: a link to the new address of a page that a guide has only under its
        old one opens the old page, from the site's own pages, from another guide and from the reader's own messages."""
        sites = lambda *versions: [{"site": "paperboat", "kind": "platform", "version": versions[-1],
                                    "docs": [{"version": v, "status": "ok"} for v in versions]}]
        old = ["user/install", "user/messages-launcher", "user/launcher", "user/commands", "user/screenshots"]
        new = ["guides/install/index", "guides/install/linux", "reference/messages/launcher", "reference/launcher", "reference/commands"]
        have = lambda version, pages: [f"/docs/paperboat/{version}/{page}.html" for page in pages]
        cases = {
            "guides/install/index.html": "user/install.html",   # the homepage's and the download page's links
            "guides/install/linux.html": "user/install.html",   # one of three for the same old page
            "guides/install/": "user/install.html",
            "reference/launcher.html": "user/launcher.html",
            "reference/messages/launcher.html": "user/messages-launcher.html",   # in every guide's messages
            "reference/messages/launcher.html#launcher.msg.x": "user/messages-launcher.html#launcher.msg.x",   # the page's line: kept
            "guides/install/index.html#install": "user/install.html#install",   # the heading's own line
            "reference/screenshots.html#the-commands": "user/screenshots.html#the-commands",
        }
        fresh = ["guides/hubs/share.html", "guides/hubs/share.html#invite"]   # only the new guide will have it: the start
        first = next(iter(tomllib.loads(build.MOVED_PAGES.read_text())["paperboat"])).partition("#")[0]
        old.append(first)   # today's guide has every old page
        for version in ("next", "0.16.0"):
            leads = {f"/docs/paperboat/{version}/{a}": b and f"/docs/paperboat/{version}/{b}" for a, b in cases.items()}
            leads |= {f"/docs/paperboat/{version}/{a}": "/docs/paperboat/" for a in fresh}
            page = build.not_found_page(sites("next", "0.16.0"))
            self.assertEqual(not_found_leads(page, have("next", old) + have("0.16.0", old), list(leads)), leads)
        # the rewritten guide in main and not in a release yet: next's new page before the release's old one
        both = have("next", new) + have("0.16.0", old)
        self.assertEqual(not_found_leads(page, both, ["/docs/paperboat/0.16.0/reference/launcher.html", "/docs/paperboat/next/user/launcher.html"]),
                         {"/docs/paperboat/0.16.0/reference/launcher.html": "/docs/paperboat/next/reference/launcher.html",
                          "/docs/paperboat/next/user/launcher.html": "/docs/paperboat/next/reference/launcher.html"})
        gone = ["/docs/paperboat/next/guides/hubs/share.html", "/docs/paperboat/0.16.0/nope.html"]   # now a page that is missing
        self.assertEqual(not_found_leads(page, both, gone), dict.fromkeys(gone, ""))

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_an_old_install_address_leads_by_the_readers_system(self) -> None:
        """The page to install Paperboat for a Mac, for Linux and for any other system, in next, from a release that is
        gone and from /paperboat/; an address with a heading leads to the same page on every system."""
        agents = {
            "macos": ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"],
            "linux": ["Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
                      "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"],
            "index": ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
                      "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36",
                      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"]}
        old = [f"/docs/paperboat/{v}/user/install.html" for v in ("next", "1.0.0", "0.9.0")] + ["/paperboat/user/install.html"]
        sites = [{"site": "paperboat", "kind": "platform", "version": "1.0.0",
                  "docs": [{"version": v, "status": "ok"} for v in ("next", "1.0.0")]}]
        page = build.not_found_page(sites)
        have = [f"/docs/paperboat/{v}/guides/install/{p}.html" for v in ("next", "1.0.0") for p in ("macos", "linux", "index", "update")]
        for name, browsers in agents.items():
            for agent in browsers:
                leads = {a: f"/docs/paperboat/{'next' if '/next/' in a else '1.0.0'}/guides/install/{name}.html" for a in old}
                leads |= {f"{old[0]}#updating": "/docs/paperboat/next/guides/install/update.html",
                          f"{old[0]}#install": "/docs/paperboat/next/guides/install/index.html#install"}
                self.assertEqual(not_found_leads(page, have, list(leads), agent), leads, agent)

    def test_the_list_of_moved_pages(self) -> None:
        """One step from old to new, no page under both, no .html; --check-links finds a new address that isn't there."""
        moved = tomllib.loads(build.MOVED_PAGES.read_text())
        self.assertEqual(sorted(moved), ["articula", "julix", "malachite", "paperboat", "simplicial"])
        for guide, pages in moved.items():
            old = {a.partition("#")[0] for a in pages}
            for a, b in ((a, b) for a, to in pages.items() for b in build.moved_to(to)):
                self.assertIn(a.partition("#")[0], pages, a)   # a heading's page has a line of its own
                self.assertNotIn(b.partition("#")[0], old, a)
                self.assertFalse(a.startswith("/") or b.startswith("/") or ".html" in a + b, a)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            guide = out / "docs/julix/next"
            for old in {a.partition("#")[0] for a in moved["julix"]}:
                (guide / old).parent.mkdir(parents=True, exist_ok=True)
                (guide / f"{old}.html").write_text("<html></html>")
            self.assertEqual(build.links_report(out, build.SITE_ORG_URL), 0)   # today's guide: nothing has moved
            (guide / "guides/new-script.html").unlink()
            (guide / "guides/index.html").unlink()
            (guide / "getting-started.html").write_text("<html></html>")
            broken = [b[1:] for b in build.check_moved(out)]
            self.assertIn(("julix: guides/write/new-script", "no such page"), broken)
            self.assertIn(("julix: getting-started#contents", "no #contents on that page"), broken)
            self.assertEqual(build.links_report(out, build.SITE_ORG_URL), 1)

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_where_each_address_leads(self) -> None:
        have = ["/docs/julix/0.5.2/help/julix.panel.figure.html", "/docs/launcher/next/help/launcher.page.apps.html",
                "/docs/julix/0.5.2/getting-started.html", "/toolkits/base/v0.6.0/blocks/constant.html",
                "/toolkits/base/v0.6.0/blocks/index.html", "/toolkits/gone-dev/v0.6.0/blocks/constant.html"]
        cases = {
            "/docs/julix/0.4.0/help/julix.panel.figure.html": "/docs/julix/0.5.2/help/julix.panel.figure.html",   # F1 of 0.4.0
            "/docs/julix/0.4.0/help/julix.panel.gone.html": "/docs/julix/",   # an id the newest docs haven't
            "/docs/julix/0.4.0/": "/docs/julix/",   # Help › Docs of 0.4.0
            "/docs/julix/0.5.1/": "/docs/julix/",   # a version that failed to build
            "/docs/julix/next/nope.html": "",   # a missing page of a published version stays missing
            "/apps/julix/": "/docs/julix/",
            "/apps/julix/v0.4.0/getting-started.html": "/docs/julix/0.5.2/getting-started.html",
            "/paperboat/": "/docs/paperboat/",   # every Launcher's Help without its version's docs
            "/paperboat/v0.8.0/user/install.html": "/docs/paperboat/",
            "/docs/launcher/0.8.0/help/launcher.page.apps.html": "/docs/launcher/next/help/launcher.page.apps.html",
            "/docs/paperboat/0.8.0/help/paperboat.msg.gone.html": "/docs/paperboat/",
            "/toolkits/nope/": "",
            "/toolkits/nope/v0.1.0/blocks/constant.html": "",
            "/toolkits/base/v0.4.1/blocks/constant.html": "/toolkits/base/v0.6.0/blocks/constant.html",   # a release that is gone
            "/toolkits/base/v0.5.0/blocks/constant.html": "/toolkits/base/v0.6.0/blocks/constant.html",   # one that failed to build
            "/toolkits/base/v0.4.1/blocks/": "/toolkits/base/v0.6.0/blocks/index.html",
            "/toolkits/base/v0.4.1/blocks/gone.html": "/toolkits/base/",
            "/toolkits/base/v0.4.1/": "/toolkits/base/",
            "/toolkits/base/v0.4.1": "/toolkits/base/",
            "/toolkits/gone-dev/dev/blocks/constant.html": "/toolkits/gone-dev/v0.6.0/blocks/constant.html",   # main has none any more
            "/toolkits/gone-dev/dev/": "/toolkits/gone-dev/",
            "/toolkits/base/v0.5.1/blocks/gone.html": "",   # a missing page of a published version stays missing
            "/toolkits/base/dev/blocks/gone.html": "",
            "/toolkits/base/blocks/gone.html": "",
        }
        sites = [*self.SITES, {"site": "toolkits/gone-dev", "kind": "toolkit", "version": "v0.6.0",
                               "versions": [{"version": "v0.6.0", "status": "ok"}, {"version": "dev"}]}]
        self.assertEqual(not_found_leads(build.not_found_page(sites), have, list(cases)), cases)


    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_a_built_in_toolkits_addresses_lead_to_the_guide(self) -> None:
        """/toolkits/<name>/, with a version, dev or none, of a toolkit built into Simplicial: the block's page in the
        guide's newest release, else in next; a block it listed from another toolkit; else its list of blocks."""
        new, nxt = "/docs/simplicial/1.0.0/reference/blocks/", "/docs/simplicial/next/reference/blocks/"
        have = [nxt + p for p in ("math/index.html", "math/gain.html", "math/new.html", "continuous/pid.html")]
        cases = {
            "/toolkits/math/v0.14.1/blocks/gain.html#parameters": "math/gain.html#parameters",
            "/toolkits/math/dev/blocks/gain.html": "math/gain.html",
            "/toolkits/math/blocks/gain.html": "math/gain.html",
            "/toolkits/math/blocks/gain": "math/gain.html",
            "/toolkits/math/v0.4.1/blocks/pid.html": "continuous/pid.html",   # a block that math's docs listed too
            "/toolkits/math/v0.4.1/blocks/gone.html": "math/index.html",
            "/toolkits/math/v0.4.1/blocks/": "math/index.html",
            "/toolkits/math/dev/blocks/index.html": "math/index.html",
            "/toolkits/math/v0.4.1/genindex.html#G": "math/index.html",
            "/toolkits/math/v0.4.1": "math/index.html",
            "/toolkits/math/dev/": "math/index.html",
            "/toolkits/math/": "math/index.html",
            "/toolkits/math": "math/index.html",
        }
        site = lambda version: [{"site": "apps/simplicial", "kind": "app", "version": version,
                                 "docs": [{"version": v, "status": "ok"} for v in dict.fromkeys(("next", version))]}]
        older = build.not_found_page(site("0.14.1"))   # its guide has no block pages yet
        self.assertEqual(not_found_leads(older, have, list(cases)), {a: nxt + b for a, b in cases.items()})
        newest = build.not_found_page(site("1.0.0"))
        both = have + [p.replace(nxt, new) for p in have if "new" not in p]
        self.assertEqual(not_found_leads(newest, both, list(cases)), {a: new + b for a, b in cases.items()})
        self.assertEqual(not_found_leads(newest, both, ["/toolkits/math/dev/blocks/new.html", "/toolkits/nope/", "/toolkits/"]),
                         {"/toolkits/math/dev/blocks/new.html": nxt + "math/new.html", "/toolkits/nope/": "", "/toolkits/": ""})
        # a block with no page of its own any more: the page that has it now, in a guide that hasn't the block's own
        one = ["base/index.html", "math/index.html", "base/constant.html"]
        gone = [f"/toolkits/{t}/{v}blocks/{b}.html" for v in ("", "dev/", "v0.14.1/")
                for t, b in (("base", "text"), ("base", "boolean"), ("math", "matrix_constant"), ("math", "constant"))]
        self.assertEqual(not_found_leads(older, [nxt + p for p in one], gone), dict.fromkeys(gone, nxt + "base/constant.html"))
        self.assertEqual(not_found_leads(newest, [v + p for v in (new, nxt) for p in one], gone), dict.fromkeys(gone, new + "base/constant.html"))
        own = [v + p for v in (new, nxt) for p in [*one, "base/text.html", "base/boolean.html", "math/matrix_constant.html", "math/constant.html"]]
        self.assertEqual(not_found_leads(newest, own, gone), {a: new + f"{a.split('/')[2]}/{a.split('/')[-1]}" for a in gone})
        self.assertEqual(not_found_leads(build.not_found_page([]), both, ["/toolkits/math/"]), {"/toolkits/math/": ""})


class DocsIndex(unittest.TestCase):
    """/docs/ (hub.html): the card of the built-in toolkits' blocks, and the search over the guides and the toolkits."""

    SITES = [{"site": "apps/simplicial", "kind": "app", "title": "Simplicial", "repo": "r", "version": "0.14.1", "status": "ok",
              "docs": [{"version": "next", "channel": "next", "status": "ok", "url": "docs/simplicial/next/", "search": "next.json"},
                       {"version": "0.14.1", "channel": "release", "status": "ok", "url": "docs/simplicial/0.14.1/", "search": "rel.json"}]},
             {"site": "toolkits/control", "kind": "toolkit", "title": "control", "repo": "r", "version": "v0.3.0", "status": "ok",
              "help": "control.json", "versions": [{"version": "v0.3.0", "channel": "release", "status": "ok", "url": "toolkits/control/v0.3.0/",
                                                    "help": "control-0.3.0.json"}]}]

    def test_the_built_in_blocks_card(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertNotIn("Built-in blocks", build.hub(self.SITES, "today", out))   # a guide from before the block pages
            for version in ("next", "0.14.1"):   # next has them first, then the newest release too
                blocks = out / f"docs/simplicial/{version}/reference/blocks"
                for name in ("math", "base"):
                    (blocks / name).mkdir(parents=True)
                    (blocks / name / "index.html").write_text("")
                (blocks / "index.html").write_text("")
                page = build.hub(self.SITES, "today", out)
                self.assertIn(f'href="docs/simplicial/{version}/reference/blocks/index.html"', page)
                self.assertEqual(re.findall(rf'class="vpill" href="docs/simplicial/{re.escape(version)}/reference/blocks/([a-z]+)/index.html"', page),
                                 ["base", "math"])
            self.assertIn('href="toolkits/control/"', page)

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_the_search_reads_the_guides_too(self) -> None:
        script = build.hub(self.SITES, "today", Path("nowhere")).split("<script>")[-1].split("</script>")[0]
        script = script[script.index("let sitesCache"):script.index("const q = ")]
        page = lambda name: {"page": name, "title": name.title(), "headings": ["Ports"], "text": "Text", "url": f"{name}.html"}
        item = {"id": "blocks/pid", "title": "PID", "page": "PID", "url": "https://paperboatlab.org/toolkits/control/blocks/pid.html",
                "summary": "", "html": "<p>x</p>"}
        files = {"sites.json": self.SITES, "next.json": {"pages": [page("index"), page("gain")]}, "rel.json": {"pages": [page("index")]},
                 "control.json": {"items": [item]}, "control-0.3.0.json": {"items": [item]}}
        res = subprocess.run(["node", "--input-type=module", "-e", f"const files = {json.dumps(files)};\n"
                              "const fetch = async (u) => ({ json: async () => structuredClone(files[u]) });\n" + script +
                              "const out = {}; for (const f of ['default', 'release', 'dev', 'all']) out[f] = (await loadChannel(f)).map((i) => `${i.site}: ${i.url}`);\n"
                              "console.log(JSON.stringify(out));"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        rel, nxt = "Simplicial · 0.14.1: docs/simplicial/0.14.1/index.html", "Simplicial · next: docs/simplicial/next/"
        control = f"control · v0.3.0: {item['url']}"
        self.assertEqual(got, {"default": [rel, nxt + "gain.html", control],   # a page the newest release hasn't: next's
                               "release": [rel, control], "dev": [nxt + "index.html", nxt + "gain.html", control],
                               "all": [nxt + "index.html", nxt + "gain.html", rel, control]})


class BlockColours(unittest.TestCase):
    def test_domain_colours_are_the_kits_tokens(self) -> None:
        """A block's domain ink is the kit's --dom-* token (paperboat-ui#165), which docs/_static/tokens.css sets in
        light and dark; an undefined site-only name would draw every domain in plain ink."""
        sys.path.insert(0, str(Path(__file__).parent / "docs/site"))
        import block_graphic

        tokens = (Path(__file__).parent / "docs/_static/tokens.css").read_text()
        for table in (block_graphic.STROKE, block_graphic.FILL):
            for name, value in table.items():
                if "dom-" in value:
                    self.assertEqual(value, f"var(--dom-{name}, var(--pb-ink))")
                    self.assertGreaterEqual(tokens.count(f"--dom-{name}:"), 3, f"--dom-{name} in light, dark and System dark")
        self.assertIn("electrical", block_graphic.STROKE)


if __name__ == "__main__":
    unittest.main()
