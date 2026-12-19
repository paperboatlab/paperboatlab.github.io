#!/usr/bin/env python3
"""Unit and integration tests of build.py: the guides' hub exports, the toolkits' docs across git-tracked versions."""

import html
import json
import re
import shutil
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

            # Simplicial with a built-in toolkit's docs at v0.1.0, v0.2.0, a release branch from v0.2.0, and dev.
            docs = "engine/toolkit/src/demo/docs/index.rst"
            page = lambda text: f"Demo\n====\n\n{text}\n\n.. toctree::\n\n   blocks/index\n"
            sim = work / "simplicial"
            init_repo(sim, {"toolkits.toml": "", docs: page("Version 0.1.0.")}, branch="dev")
            git(sim, "tag", "v0.1.0")
            (sim / docs).write_text(page("Version 0.2.0."))
            git(sim, "commit", "-qam", "v0.2.0")
            git(sim, "tag", "v0.2.0")
            git(sim, "checkout", "-q", "-b", "release")
            (sim / docs).write_text(page("Release channel."))
            git(sim, "commit", "-qam", "release channel")
            git(sim, "checkout", "-q", "dev")
            (sim / docs).write_text(page("Dev channel."))
            git(sim, "commit", "-qam", "dev channel")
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
            init_repo(app_remote, {"docs/.malachite/hub.toml": 'name = "Julix docs"\n', "docs/index.md": "# Julix\n"}, branch="main")
            git(app_remote, "tag", "v0.2.0")
            init_repo(work / "paperboat-index", {"index.toml": ""}, branch="main")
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
            self.assertEqual((out / "index.html").read_bytes(), (build.HERE / "landing.html").read_bytes())
            self.assertTrue((out / "home/media/montage-dark.mp4").is_file())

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


class Homepage(unittest.TestCase):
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

    def test_fold_buttons_have_resting_icons_and_animation_strips(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        self.assertIn('src="home/folds.js"', page)
        self.assertIn('class="activeApp fold"', page)
        apps = re.findall(r'<button[^>]+class="fold"[^>]*>\s*<img[^>]+src="home/icons/(\w+)\.webp"', page)
        self.assertCountEqual(apps, [*build.APPS, "chiselwork"])
        for app in apps:
            for suffix in (".webp", "-fold.webp"):
                image = build.HERE / "home/icons" / (app + suffix)
                self.assertEqual(image.read_bytes()[8:12], b"WEBP", image)

    @unittest.skipUnless(shutil.which("node"), "needs node to check montage labels")
    def test_icon_follows_the_frame_after_seeking_and_looping(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        starts = [float(t) for t in re.findall(r'data-start="([\d.]+)"', page)]
        script = (build.HERE / "home/home.js").read_text()
        timing = re.search(r"function sceneAt\(.*?\n}", script, re.S).group()
        checks = """
            const assert = require("node:assert/strict");
            const starts = JSON.parse(process.argv[1]);
            const duration = 2821 / 30;
            for (const lap of [1, 2, 9]) {
              const offset = lap * duration;
              assert.equal(sceneAt(offset - 0.26, starts, duration).active, 3);
              assert.equal(sceneAt(offset - 0.24, starts, duration).active, 0);
              for (const [i, start] of starts.entries()) {
                const scene = sceneAt(offset + start + 1, starts, duration);
                assert.equal(scene.active, i);
                assert.equal(scene.mix, 0);
              }
            }
            for (const i of [2, 0, 3, 1]) {
              const next = (i + 1) % starts.length;
              const end = starts[next] || duration;
              const first = sceneAt(starts[i], starts, duration);
              assert.equal(first.active, i);
              assert.equal(first.mix, 0);
              for (let frame = 0; frame < 15; frame++) {
                const at = end - 0.5 + frame / 30;
                const state = sceneAt(at, starts, duration);
                assert.equal(state.active, frame < 8 ? i : next);
                assert.ok(Math.abs(state.mix - frame / 15) < 1e-6);
                assert.ok(state.progress >= 0 && state.progress <= 1);
              }
            }
        """
        subprocess.run(["node", "-e", timing + checks, json.dumps(starts)], check=True)

    @unittest.skipUnless(shutil.which("ffprobe"), "needs ffprobe to check video timings")
    def test_montage_plays_each_complete_demo(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        chapters = re.findall(r'data-start="([\d.]+)"\s+data-name="(\w+)"', page)
        self.assertCountEqual([app.lower() for _, app in chapters], build.APPS)
        self.assertEqual(float(chapters[0][0]), 0)
        for theme in ("light", "dark"):
            def duration(app):
                path = build.HERE / "home/media" / f"{app.lower()}-{theme}.mp4"
                return float(subprocess.check_output([
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "csv=p=0", path,
                ]))

            ends = [float(t) for t, _ in chapters[1:]] + [duration("montage")]
            for (start, app), end in zip(chapters, ends):
                # The standalone loop fades back to itself. The montage uses a longer dissolve.
                self.assertAlmostEqual(end - float(start), duration(app), delta=0.5, msg=(app, theme))

    def test_faq_has_answers_and_next_steps(self) -> None:
        page = (build.HERE / "landing.html").read_text()
        faq = page.split('id="faq"', 1)[1].split("</section>", 1)[0]
        entries = re.findall(r"<details>(.*?)</details>", faq, re.S)
        self.assertTrue(entries)
        for entry in entries:
            self.assertRegex(entry, r"<summary>[^<]+\?</summary>")
            self.assertRegex(entry, r"<p>\s*\S")
        self.assertIn('href="/download/"', faq)
        self.assertIn("open-an-example.html", faq)

    def test_published_home_has_both_edits_and_posters(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            site = Path(temp)
            build.publish_home(site)
            page = (site / "index.html").read_text()
            for asset in re.findall(r'(?:src|href)="(home/[^"]+)"', page):
                self.assertTrue((site / asset).is_file(), asset)
            for font in re.findall(r'url\("([^"]+)"\)', (site / "home/home.css").read_text()):
                self.assertTrue((site / "home" / font).is_file(), font)
            films = re.findall(r"<video[^>]+>", page)
            self.assertCountEqual([re.search(r'data-film="(\w+)"', v)[1] for v in films],
                                  ["montage", *build.APPS])
            for video in films:
                for attr in ("muted", "autoplay", "loop", "playsinline"):
                    self.assertIn(attr, video)
                self.assertNotIn("controls", video)
            for film in ("montage", *build.APPS):
                for theme in ("light", "dark"):
                    for ext in ("mp4", "webp"):
                        asset = site / "home/media" / f"{film}-{theme}.{ext}"
                        self.assertGreater(asset.stat().st_size, 0, asset)
            for app in build.APPS:
                self.assertIn(f'href="/{app}/"', page)
                self.assertIn(f'href="/docs/{app}/"', page)


class AppPages(unittest.TestCase):
    def test_every_page_renders_and_links_its_manual(self) -> None:
        for content in sorted(build.PAGES.glob("*.toml")):
            app = content.stem
            page = build.app_page(app)
            self.assertNotIn("{{", page, app)
            self.assertIn(f'data-app="{app}"', page)
            self.assertIn(f'href="/docs/{app}/"', page)   # the Docs links open its guide (on its Getting started)
            self.assertNotIn('href="/apps/', page, app)
            self.assertTrue((build.PAGES / app / "tile.png").exists(), app)
            c = tomllib.loads(content.read_text())
            for f in c["feature"] + c.get("together", []) + [c.get("connect", {})]:   # each shot has its pictures
                if f.get("shot"):
                    for t in ("light", "dark"):
                        self.assertTrue((build.PAGES / app / f"{f['shot']}-{t}.webp").exists(), f"{app}: {f['shot']}-{t}.webp")
            if c.get("connect"):   # the map: the drawn graph inline, and every edge in words too
                self.assertIn('<figure class="map"><div class="graph"><svg', page, app)
                self.assertEqual(page.count('<li><span class="ends">'), len(c["connect"]["edge"]), app)
            if c.get("works"):   # the strip links to the map
                self.assertIn('href="/malachite/#together"', page, app)
            if c.get("screenshot"):
                self.assertTrue((build.PAGES / app / "light.webp").exists() and (build.PAGES / app / "dark.webp").exists(), app)

    @unittest.skipUnless((Path(build.HERE) / "work/platform/.git").exists(), "needs the platform checkout (CI: work/platform)")
    def test_download_page_renders(self) -> None:
        page = build.download_page()
        self.assertNotIn("{{", page)
        self.assertIn('aria-current="page">Download', page)
        self.assertIn("api.github.com/repos/paperboatlab/paperboat/releases", page)
        self.assertIn('href="/docs/paperboat/next/user/install.html"', page)
        self.assertIn('href="/docs/paperboat/0.9.0/user/install.html"', build.download_page(docs="/docs/paperboat/0.9.0/"))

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

    def test_preview_tabs_in_each_apps_release(self) -> None:
        """Preview tabs are in Julix's 0.2.0 (julix#120), Malachite's 0.2.1 (malachite#212) and Articula's 0.2.0
        (articula#219): each page shows them with no release known, with only what that app does."""
        julix = build.app_page("julix")   # Malachite's page is the owner's draft, with no card for them
        self.assertIn("one preview tab", julix)
        self.assertIn("Settings › Editor › Preview tabs", julix)
        self.assertEqual(julix, build.app_page("julix", {"julix": None}))
        self.assertIn("a debug stop", julix)
        articula = build.app_page("articula")
        self.assertIn("one preview tab", articula)
        self.assertNotIn("backlink", articula)
        self.assertNotIn("twelve", articula)                                    # Articula sets no cap

    def test_undo_history_in_each_apps_release(self) -> None:
        """Undo history is in Julix's 0.2.0 (julix#121), Malachite's 0.2.1 (malachite#208/#209) and Articula's 0.2.0
        (articula#218/#220), each with only what it does: Articula's Files undo has no new or Duplicate steps and no
        100-file question."""
        self.assertIn("<h3>Undo in scripts and in Files</h3>", build.app_page("julix"))
        julix = build.app_page("julix")
        self.assertIn("Duplicate and Move to trash are steps", julix)
        articula = build.app_page("articula").split("<h3>Undo in the text and in Files</h3>", 1)[1]
        articula = articula.split("</p>", 1)[0]
        self.assertNotIn("100 files", articula)
        self.assertNotIn("new ", articula)
        self.assertIn("starts afresh with each model", articula)                # the canvas (articula#214)

    def test_needs_and_make_a_package_before_and_after_each_apps_release(self) -> None:
        """P7 (paperboat#259): a file's needs and Make a package show from each app's next release, with only what that
        app does: Julix shows no needs of its own. Articula's and Julix's are in their 0.2.0, with Add files… and the
        name-taken warning (articula#227, julix#129)."""
        for title in ("A model says what it needs", "Make a package from your models"):
            self.assertIn(f"<h3>{title}</h3>", build.app_page("articula"))
        self.assertIn("<h3>Make a package from your scripts</h3>", build.app_page("julix"))
        self.assertIn("<h3>Make a package from your subsystems</h3>", build.app_page("simplicial"))   # simplicial 0.3.0
        articula = build.app_page("articula").split("Make a package from your models", 1)[1]
        articula = articula.split("</p>", 1)[0]
        self.assertIn("Add files", articula)
        self.assertIn("installed from elsewhere", articula)
        self.assertNotIn("needs", build.app_page("julix").split("Make a package from your scripts", 1)[1]
                         .split("</p>", 1)[0])
        self.assertIn("A subsystem file says what it needs", build.app_page("simplicial"))
        page = build.download_page()
        self.assertIn("<h3>Make your own</h3>", page)
        self.assertIn("paperboat package make mytools", page)

    def test_articula_030(self) -> None:
        """Articula 0.3.0: focus mode on Ctrl Shift F, a narrow window with the Variables sheet in the fit (articula#284,
        #285) over its own shot, and no articula gate left."""
        page = build.app_page("articula")
        self.assertIn("Focus mode (Ctrl Shift F", page)
        self.assertIn("The model keeps at least 420 px", page)
        self.assertIn("The Variables sheet is in the fit", page)
        self.assertIn("narrow-light.webp", page)
        self.assertNotIn("articula", build.gated_repos())

    def test_articula_051(self) -> None:
        """Articula 0.5.1 (0.5.0 was tagged, never published): turned and flipped parts with their wires, Screenshot and
        annotate, F1 on panels, the Modelica Standard Library offer; every screenshot taken, none waiting."""
        page = build.app_page("articula")
        for title in ("Turn and flip parts", "Screenshot and annotate", "Help where you are",
                      "The Modelica Standard Library, offered"):
            self.assertIn(f"<h3>{title}</h3>", page)
        for shot in ("turned", "resimulate", "3d", "export"):
            self.assertIn(f"{shot}-light.webp", page)
        self.assertNotIn("Screenshot to come", page)
        self.assertNotIn("v0.5.0", page.replace("v0.5.0 was tagged, never published", ""))

    def test_articula_040(self) -> None:
        """Articula 0.4.0: no FMU path (articula#291), export --from-pst keeping the old package and never writing over
        one it kept (articula#295), the bar's icons only (articula#288); every page that named the FMU path says an
        older Articula made it. Simplicial refusing an FMU .pst is not released: no page says it does."""
        page = build.app_page("articula")
        self.assertIn("v0.5.1", page)
        self.assertNotIn("v0.3.0", page)
        export = page.split("Export to the other apps", 1)[1].split("</p>", 1)[0]
        self.assertIn("there is no FMU path", export)
        self.assertIn("articula export --from-pst", export)
        for kept in ("Ends.old.pst", "Ends.old-2.pst", "--out writes"):
            self.assertIn(kept, export)
        self.assertNotIn("goes to an FMU", export)
        self.assertIn("icons only", page)
        self.assertNotIn("articula", build.gated_repos())
        self.assertNotIn("runs as an FMU", build.app_page("simplicial"))
        for page in (build.download_page(), build.app_page("simplicial")):
            self.assertNotIn("one on Articula&#x27;s FMU path", page)
            self.assertNotIn("one on Articula's FMU path", page)
            self.assertNotIn("Simplicial refuses", page)

    def test_malachite_product_page(self) -> None:
        """Malachite's page is the owner's product page (design hub, Product pages/Malachite.md): its promise, its
        sections in order as the showcased features, the bells and whistles named over the first of theirs, and what
        isn't shipped in Coming; no version, release or issue number in what a visitor reads. The earlier facts the
        owner's text doesn't replace stay as cards (0.5.1 to 0.6.2's docs). No malachite gate."""
        page = build.app_page("malachite")
        self.assertIn("<p>Everything is now in one place.</p>", page)
        titles = ["A hub for your research", "Standard syntax", "Equations", "Media", "Notes housekeeping",
                  "A graph of the whole hub", "Views of your notes", "Integration", "Scripts that run in a note",
                  "Traceability", "Indexing support", "Portability"]
        shows = page.split('<div class="feats">', 1)[0]
        self.assertEqual(re.findall(r'<div class="show"><div class="txt">(?:<p class="part">[^<]*</p>)?<h3>([^<]*)</h3>', shows), titles)
        self.assertIn('<p class="part">All the bells and whistles of a Markdown editor</p><h3>Equations</h3>', page)
        coming = page.split('<h2 id="coming">Coming</h2>', 1)[1].split("</section>", 1)[0]
        for text in ("A result in a note: with the .pbr file standard", "Cloud hub.", "LaTeX conversion.", "Self-hosted server."):
            self.assertIn(text, coming)
        visible = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", page, flags=re.S)
        self.assertIsNone(re.search(r"\bv?\d+\.\d+\.\d+\b", re.sub(r"<[^>]+>", " ", visible)))   # no version
        self.assertIsNone(re.search(r"[a-z-]+#\d+", visible))   # no issue number
        self.assertNotIn("Paperboat 0.6.0", page)
        for dated in ("no longer", "an older Malachite", "without jitter", "now reads", "still makes", "its settings and its history",
                      "exactly the showcase"):   # the page says what is, not what changed
            self.assertNotIn(dated, page)
        self.assertIn("such as its settings, is in one hidden .malachite folder", page)
        for text in ("a node you drag follows the pointer.", "Unified or Split view", "3 rapid edits",
                     "pick Image, Video or Audio from the / menu"):
            self.assertIn(text, page)
        for gone in ("Compared with other tools", "What it runs", "What you do with it", "Get started", "With the other apps",
                     "Where it stands", "Link your files together", "Undo in notes", "Make it a station", "Reveal in Files"):
            self.assertNotIn(gone, page)   # the page holds the owner's draft and nothing else
        self.assertNotIn('class="feat"', page)   # no cards
        self.assertEqual(page.count('<div class="shot">'), len(titles) + 1)   # and the hero
        self.assertIn('<a class="k qui" href="/docs/malachite/">Read the docs</a>', page)
        self.assertIn("<i>Markdown</i>", page)
        c = tomllib.loads((build.PAGES / "malachite.toml").read_text())
        for key in ("runs", "status", "compare", "step", "together", "connect"):
            self.assertNotIn(key, c)
        self.assertNotIn("Screenshot to come", page)
        self.assertNotIn("malachite", build.gated_repos())
        for shot in ("hub", "syntax", "equations", "media", "housekeeping", "graph", "views", "apps-in-a-note", "cells",
                     "restore", "toctree", "export-site"):
            self.assertIn(f"{shot}-light.webp", page)
            self.assertIn(f"{shot}-dark.webp", page)
        for shot in ("syntax", "cells", "restore"):   # animated: frames of the real window
            for theme in ("light", "dark"):
                self.assertIn(b"ANIM", (build.PAGES / "malachite" / f"{shot}-{theme}.webp").read_bytes()[:64])
        # chain-light/dark.webp and connect.svg stay in the folder for the pendulum example's move to the Paperboat page
        self.assertEqual(sorted(p.name for p in (build.PAGES / "malachite").glob("*.webp")),
                         sorted([f"{n}-{t}.webp" for n in ("hub", "syntax", "equations", "media", "housekeeping", "graph",
                                                         "views", "apps-in-a-note", "cells", "restore", "toctree",
                                                         "export-site", "chain") for t in ("light", "dark")]
                                + ["dark.webp", "light.webp"]))

    def test_coming_list_is_any_pages(self) -> None:
        """[[coming]] is generic: a page without it has no Coming section, and an entry is gated like any table."""
        self.assertNotIn('id="coming"', build.app_page("julix"))
        from unittest import mock
        c = {"label": "X", "line": "x", "tags": [], "runs": "", "step": [], "feature": [{"title": "t", "text": "x"}],
             "coming": [{"text": "Soon.", "until": "0.9.0"}, {"text": "Later."}]}
        with mock.patch.object(build.tomllib, "loads", return_value=c):
            self.assertIn("<li>Soon.</li><li>Later.</li>", build.app_page("julix", {"paperboat": "v0.8.0"}))
            self.assertNotIn("Soon.", build.app_page("julix", {"paperboat": "v0.9.0"}))

    def test_simplicial_050(self) -> None:
        """Simplicial 0.5.0, over 0.4.1 (0.4.0 was tagged, never published): every run's results file (.pbr, run
        --results) and the canvas selection drawn from the kit, with no simplicial gate and the 0.4.1 text kept:
        Screenshot and annotate (Alt S), F1, the bar's icons
        only down to 560 px, faster runs, a station that runs an FMU refused with articula export --from-pst (#401),
        and no simplicial gate. Faces from the build image (simplicial#413) need paperboat#452, which paperboat 0.6.0 has:
        that text shows plainly, over the toolkit-station shot taken at 0.6.0, and the installed-toolkit text is gone."""
        page = build.app_page("simplicial")
        self.assertIn("v0.5.0", page)
        self.assertNotIn("v0.4.1", page)
        self.assertNotIn("v0.3.0", page)
        self.assertIn("read only the folder you have open", page)
        self.assertIn("Every run keeps its results", page)
        self.assertIn("paperboat run &lt;flow&gt;.psf --results run.pbr", page)
        self.assertIn("Ctrl-drag on the canvas selects blocks", page)
        self.assertNotIn("Screenshot to come", page)
        self.assertIn("Screenshot and annotate… (Alt S)", page)
        self.assertIn("F1 opens the docs", page)
        self.assertIn("down to 560 px", page)
        self.assertIn("articula export --from-pst &lt;file&gt;.pst", page)
        self.assertNotIn("FMU path, whose FMU is native code", page)
        self.assertNotIn("simplicial", build.gated_repos())
        for t in (build.app_page("simplicial", {"paperboat": t}) for t in ("v0.5.0", "v0.6.0", None)):
            self.assertIn("from the build image (Paperboat 0.6.0 or newer), also when they arrive", t)
            self.assertNotIn("once the toolkit is installed", t)
            self.assertNotIn("Load again and Install…", t)
            self.assertEqual(t.count("<h3>Toolkit stations</h3>"), 1)
        for shot in ("setup", "run", "flow", "toolkit", "annotate", "solver", "articula", "julix"):
            self.assertIn(f"{shot}-light.webp", page)
            for theme in ("light", "dark"):
                self.assertTrue((build.PAGES / "simplicial" / f"{shot}-{theme}.webp").exists())
        download = build.download_page()
        self.assertIn("Simplicial, from 0.4.1, refuses it", download)
        self.assertNotIn("or one an Articula older than 0.4.0 made on its FMU path, still builds", download)

    def test_julix_030(self) -> None:
        """Julix 0.3.0: focus mode on Ctrl Shift F, Ctrl Shift Enter runs the script; scripts write into the opened
        folder, examples read-only (julix#158); the Figure panel's Save as SVG or PNG (julix#162), which replaced Export…;
        a narrow window (julix#164, #165); JulixPlot added from its repository at v0.2.0 with the runtime named
        (paperboat#432), never by name from the index (paperboat-index#5), and no julix gate left."""
        page = build.app_page("julix")
        self.assertIn("Focus mode (Ctrl Shift F", page)
        self.assertIn("F5 or Ctrl Shift Enter runs the whole script", page)
        self.assertIn("v0.4.1", page)
        self.assertIn("An example opened in place stays read-only", page)
        self.assertIn("Save key, at the right of its header", page)
        self.assertNotIn("Export…", page)
        self.assertIn("The script keeps at least 320 px", page)
        self.assertIn("paperboat package add julia https://github.com/paperboatlab/JulixPlot.jl@v0.2.0", page)
        self.assertNotIn("package install julixplot", page)
        for shot in ("save", "narrow"):
            self.assertIn(f"{shot}-light.webp", page)
        self.assertNotIn("julix", build.gated_repos())

    def test_julix_041(self) -> None:
        """Julix 0.4.1 (0.4.0 was tagged, never published): Screenshot and annotate (julix#183), F1 opening the docs
        (julix#171), Reveal in Files and Open in browser (julix#220), the debugger and the hub shown, plainly, no julix
        gate, no screenshot left to come."""
        page = build.app_page("julix")
        for text in ("Alt S (View › Screenshot and annotate…)", "F1 on a panel or a dialog", "Reveal in Files",
                     "Open in browser", "Julix says when its server is gone", "Where it stands: v0.4.1"):
            self.assertIn(text, page)
        for shot in ("annotate", "debug", "hub"):
            for theme in ("light", "dark"):
                self.assertTrue((build.PAGES / "julix" / f"{shot}-{theme}.webp").exists())
        self.assertNotIn("Screenshot to come", page)
        self.assertNotIn("julix", build.gated_repos())

    def test_packages_text_needs_no_release(self) -> None:
        """P5 to P7 are out (paperboat v0.3.1): the packages text shows with no release known, and the text it
        replaced (a folder's --project, the until-0.2.9 Toolkits) is gone."""
        for app in ("articula", "julix", "simplicial"):
            self.assertIn("Packages page", build.app_page(app), app)
        self.assertNotIn("--project", build.app_page("articula"))
        self.assertEqual(build.app_page("simplicial").count("<h3>Toolkits</h3>"), 1)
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
        page = build.app_page("simplicial")
        for title in ("A C++ station&#x27;s module, built in a container", "C++ stations run from their module",
                      "Toolkit stations", "Narrow windows and focus mode"):
            self.assertIn(f"<h3>{title}</h3>", page)
        self.assertNotIn("Rebuild a station&#x27;s module once", page)
        self.assertNotIn("build_station_module.sh", page)
        self.assertNotIn("For now a C++ station is compiled", page)
        title = "Export to the other apps"
        page = build.app_page("articula")
        self.assertEqual(page.count(f"<h3>{title}</h3>"), 1)
        self.assertIn("podman or docker", page.split(title, 1)[1].split("</p>", 1)[0])
        export = build.app_page("articula").split("Export to the other apps", 1)[1].split("</p>", 1)[0]
        self.assertIn("writes no .pst", export)
        self.assertNotIn("without a module", export)

    def test_paperboat_050_and_simplicial_030(self) -> None:
        """Paperboat 0.5.0 and Simplicial 0.3.0: the minimum Paperboat, an upgrade restarting an idle daemon, package
        add at a tag (runtime first), and no simplicial gate left."""
        page = build.app_page("simplicial")
        self.assertIn("needs Paperboat 0.5.0 or newer", page)
        self.assertIn("station ABI 2", page)
        self.assertIn("Ctrl Shift F", page)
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
        /download/ (Paperboat 0.7.0) and on Simplicial's page, which has it from 0.5.0; Malachite's names it only in its Coming
        list, as a .pbr in a note isn't shipped."""
        page = build.download_page()
        for text in ("Node.js 22.18 or newer", "the rpm and the deb recommend nodejs", "opening it refuses, naming the command",
                     "also when the Launcher is opened from the Finder or the Dock", "its GitHub release",
                     "paperboat app update simplicial", "paperboat package doctor says when one went in for another version",
                     "paperboat/issues/537", "paperboat package remove optimization", "prebuilt WebAssembly plugin",
                     "from its 0.2.3", "packages/&lt;app&gt;/&lt;version&gt;/app.toml", "check_index", "paperboat app check",
                     "mesa-libgbm and alsa-lib", "libgbm1", "paperboat/issues/538", "Paperboat 0.7.0: each card says where"):
            self.assertIn(text, page)
        for app in ("simplicial", "malachite"):
            self.assertNotIn('"0.6.0"', (build.PAGES / f"{app}.toml").read_text())
        self.assertIn("A results file (.pbr) opens in the app that wrote it", page)   # from 0.7.0, on /download/
        for f in build.PAGES.glob("*.toml"):
            if f.name not in ("simplicial.toml", "malachite.toml"):
                self.assertNotIn(".pbr", f.read_text(), f.name)
        mal = tomllib.loads((build.PAGES / "malachite.toml").read_text())   # a .pbr in a note: Malachite's Coming only
        self.assertNotIn(".pbr", json.dumps({k: v for k, v in mal.items() if k != "coming"}))
        self.assertIn(".pbr", json.dumps(mal["coming"]))
        for shot in ("launcher-apps", "launcher-packages"):
            for theme in ("light", "dark"):
                self.assertTrue((build.PAGES / "download" / f"{shot}-{theme}.webp").exists())

# A stand-in for `malachite hub site` (build_hub): it writes a small export, records how it was called (with the
# guides file it was given), and fails on a hub holding BROKEN, as --check does on an error.
FAKE_MALACHITE = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:2] == ["hub", "site"], args
hub, out = Path(args[2]), Path(args[3])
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
(out / "args.json").write_text(json.dumps({"args": args, "guides": json.loads(Path(opt("--guides")).read_text())}))
sys.exit(1 if (hub / "BROKEN").exists() else 0)
"""


class HubDocs(unittest.TestCase):
    """A guide (an app's docs, or the platform's), a Malachite hub (it has .malachite/): main and each release whose
    tag carries the hub exported by `malachite hub site` at /docs/<app>/<version>/; a release from before it isn't
    published."""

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
            init_repo(work / "platform", {"apps.toml": "", "docs/.malachite/hub.toml": 'name = "Paperboat docs"\n',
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
            init_repo(remote, {"docs/.malachite/hub.toml": 'name = "Demo docs"\n', "docs/index.md": "# Demo hub\n",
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


class NotFound(unittest.TestCase):
    """/404.html (not_found_page): the addresses installed apps open from before the guides were hubs lead to the newest
    docs of that guide, the same help id or page when it has it, else the guide's start."""

    SITES = [{"site": "apps/julix", "kind": "app", "version": "0.5.2",
              "docs": [{"version": "next", "status": "ok"}, {"version": "0.5.2", "status": "ok"}, {"version": "0.5.1", "status": "failed"}]},
             {"site": "paperboat", "kind": "platform", "version": "next", "docs": [{"version": "next", "status": "ok"}]},
             {"site": "toolkits/base", "kind": "toolkit", "version": "v0.6.0"}]

    def test_the_guides_and_their_versions(self) -> None:
        page = build.not_found_page(self.SITES)
        self.assertIn('const GUIDES = {"julix": ["0.5.2", "next"], "paperboat": ["next"]};', page)
        self.assertIn('<a href="/docs/">All docs</a>', page)

    @unittest.skipUnless(__import__("shutil").which("node"), "needs node")
    def test_where_each_address_leads(self) -> None:
        script = build.not_found_page(self.SITES).split("<script>")[1].split("</script>")[0]
        have = ["/docs/julix/0.5.2/help/julix.panel.figure.html", "/docs/launcher/next/help/launcher.page.apps.html",
                "/docs/julix/0.5.2/getting-started.html"]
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
        }
        harness = (f"const have = new Set({json.dumps(have)}); const out = {{}};\n"
                   f"for (const path of {json.dumps(list(cases))}) {{\n"
                   "  let went = '';\n"
                   "  const location = { pathname: path, hash: '', replace: (to) => { went = to; } };\n"
                   "  const fetch = async (u) => ({ ok: have.has(u) });\n"
                   f"  await new Function('location', 'fetch', {json.dumps(script)} + ';return new Promise((r) => setTimeout(r, 0));')(location, fetch);\n"
                   "  out[path] = went;\n}\nconsole.log(JSON.stringify(out));\n")
        res = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), cases)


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
