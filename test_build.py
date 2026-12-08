#!/usr/bin/env python3
"""Unit and integration tests for multi-version git-tracked docs building."""

import html
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import build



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

            git(repo, "checkout", "-q", "-b", "release")
            (repo / "docs/index.rst").write_text("App\n===\n\nRelease branch.\n")
            git(repo, "commit", "-am", "release branch")
            vers_with_rel = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers_with_rel], ["release", "v0.2.0", "v0.1.0", "dev"])
            self.assertEqual(build.default_version(vers_with_rel)["version"], "release")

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

    def test_optional_toolkits_come_from_the_platform_registry(self) -> None:
        # simplicial#132: one registry, the platform's; Simplicial's own toolkits.toml is not read
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            meshop = tmp / "remotes/meshop"
            init_repo(meshop, {"engine/toolkit/meshop/docs/index.rst": "Meshop\n======\n"}, branch="dev")
            work = tmp / "work"
            init_repo(work / "simplicial", {"toolkits.toml": '[[toolkits]]\nname = "stale"\nrepo = "nowhere"\n'}, branch="dev")
            init_repo(work / "platform", {"toolkits.toml": (
                '[[toolkits]]\nname = "base"\nkind = "base"\nrepo = "x"\n'
                f'[[toolkits]]\nname = "meshop"\nkind = "optional"\nrepo = "{meshop}"\ndescription = "Meshes"\nneeds = ["optimization"]\n')},
                branch="main")
            toolkits = {s["site"]: s for s in build.sites(work) if s["kind"] == "toolkit"}
            self.assertEqual(list(toolkits), ["toolkits/meshop"])
            self.assertEqual(toolkits["toolkits/meshop"]["requires"], ["optimization"])
            self.assertEqual(toolkits["toolkits/meshop"]["description"], "Meshes")

    def test_prerelease_fallback_when_no_stable_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "pre"
            init_repo(repo, {"README.md": "hi"}, branch="dev")
            git(repo, "tag", "v0.1.0-alpha.1")
            git(repo, "tag", "v0.1.0-alpha.2")
            vers = build.discover_versions(repo)
            self.assertEqual([v["version"] for v in vers], ["v0.1.0-alpha.2", "dev"])
            self.assertEqual(build.default_version(vers)["version"], "v0.1.0-alpha.2")

    @unittest.skipUnless(subprocess.run([sys.executable, "-c", "import sphinx, shibuya"]).returncode == 0, "needs sphinx and shibuya")
    def test_end_to_end_multi_version_build_and_cache_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work = tmp / "work"
            out = tmp / "out"
            prev = tmp / "prev"

            # Create a local app repo with v0.1.0, release branch, and dev branch.
            app_remote = tmp / "remotes/demo-app"
            init_repo(app_remote, {"docs/index.rst": "Demo\n====\n\nVersion 0.1.0.\n"}, branch="dev")
            git(app_remote, "tag", "v0.1.0")
            git(app_remote, "checkout", "-q", "-b", "release")
            (app_remote / "docs/index.rst").write_text("Demo\n====\n\nRelease channel.\n")
            git(app_remote, "commit", "-am", "release channel")
            git(app_remote, "checkout", "-q", "dev")
            (app_remote / "docs/index.rst").write_text("Demo\n====\n\nDev channel.\n")
            git(app_remote, "commit", "-am", "dev channel")

            # A minimal Simplicial (the engine repo): no optional toolkits, no built-in toolkit docs.
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            # The platform's registry: every app in it is grouped as an app.
            init_repo(
                work / "platform",
                {"apps.toml": "".join(
                    f'[[apps]]\nname = "{n}"\nrepo = "{app_remote}"\ndescription = "Demo app"\n' for n in ("demo-app", "julix")),
                 "docs/index.rst": "Paperboat\n=========\n\nThe platform manuals.\n"},
                branch="main",
            )
            # The real builder and theme, copied so the theme change below leaves this repository alone.
            import shutil
            shutil.copytree(build.DOCS, tmp / "docs")
            self.addCleanup(setattr, build, "DOCS", build.DOCS)
            build.DOCS = tmp / "docs"

            # Run build.py via main()
            import sys
            old_argv = sys.argv
            try:
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                rc = build.main()
                self.assertEqual(rc, 0)
            finally:
                sys.argv = old_argv

            # Verify default site, versioned sites, Shibuya switcher, sites.json, and versions.json.
            self.assertTrue((out / "apps/demo-app/index.html").exists())
            self.assertTrue((out / "apps/demo-app/release/index.html").exists())
            self.assertTrue((out / "apps/demo-app/v0.1.0/index.html").exists())
            self.assertTrue((out / "apps/demo-app/dev/index.html").exists())

            default_html = (out / "apps/demo-app/index.html").read_text()
            self.assertIn("Release channel.", default_html)
            self.assertIn("nav-versions", default_html)
            self.assertIn(build.SITE_ORG_URL + "docs/", default_html)  # "All docs" leads to the hub
            self.assertIn("v0.1.0", default_html)

            dev_html = (out / "apps/demo-app/dev/index.html").read_text()
            self.assertIn("Dev channel.", dev_html)

            sites_json = json.loads((out / "sites.json").read_text())
            demo_entry = next(s for s in sites_json if s["site"] == "apps/demo-app")
            self.assertEqual(demo_entry["version"], "release")
            self.assertEqual(demo_entry["channel"], "release")
            self.assertEqual(demo_entry["help"], "apps/demo-app/help.json")
            self.assertEqual([v["version"] for v in demo_entry["versions"]], ["release", "v0.1.0", "dev"])
            # Every version is built with the current builder, and records its theme for the tag cache.
            self.assertEqual({v["theme"] for v in demo_entry["versions"]}, {build.theme_stamp(build.DOCS / "site/build.py")})

            self.assertTrue((out / "apps/julix/index.html").exists())
            self.assertEqual(next(s for s in sites_json if s["site"] == "apps/julix")["kind"], "app")
            self.assertIn("paperboat app open", (out / "docs/index.html").read_text())
            # A registered app with a page gets it at /<app>/, linking its manual's Getting started.
            self.assertIn('href="/apps/julix/getting_started.html"', (out / "julix/index.html").read_text())
            self.assertTrue((out / "julix/tile.png").exists())
            self.assertIn("An engineering environment", (out / "index.html").read_text())

            # The platform's own docs/ is a site of its own, at /paperboat/.
            self.assertIn("The platform manuals.", (out / "paperboat/index.html").read_text())
            self.assertEqual(next(s for s in sites_json if s["site"] == "paperboat")["kind"], "platform")
            self.assertIn("<h2>Platform</h2>", (out / "docs/index.html").read_text())

            versions_json = json.loads((out / "versions.json").read_text())
            self.assertEqual(len(versions_json["sites"]), 3)

            # Verify --reuse-tags copies immutable tag v0.1.0 from --previous.
            shutil.copytree(out, prev)
            marker = prev / "apps/demo-app/v0.1.0/.cached-marker"
            marker.write_text("reused")
            try:
                sys.argv = [
                    "build.py", "--work", str(work), "--out", str(out),
                    "--engine", "unused", "--previous", str(prev), "--reuse-tags",
                ]
                rc = build.main()
                self.assertEqual(rc, 0)
            finally:
                sys.argv = old_argv
            self.assertTrue((out / "apps/demo-app/v0.1.0/.cached-marker").exists())

            # A theme change invalidates the cached tag builds once.
            (build.DOCS / "_static/brand.css").write_text("/* changed */")
            try:
                sys.argv = [
                    "build.py", "--work", str(work), "--out", str(out),
                    "--engine", "unused", "--previous", str(prev), "--reuse-tags",
                ]
                self.assertEqual(build.main(), 0)
            finally:
                sys.argv = old_argv
            self.assertFalse((out / "apps/demo-app/v0.1.0/.cached-marker").exists())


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


class OpensOnGettingStarted(unittest.TestCase):
    def test_an_apps_docs_open_on_getting_started(self) -> None:
        """An app's index.html is a redirect to its Getting started, and the lockup and Previous never lead back
        to the index; any other site keeps its index."""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "docs"
            src.mkdir()
            (src / "index.rst").write_text("Demo\n====\n\n.. toctree::\n   :hidden:\n\n   getting_started\n   more\n")
            (src / "getting_started.rst").write_text("Getting started\n===============\n\nFirst.\n")
            (src / "more.rst").write_text("More\n====\n\nSecond.\n")
            for name, redirects in (("apps/demo", True), ("toolkits/demo", False)):
                out = Path(tmp) / name
                rc = subprocess.run([sys.executable, str(build.DOCS / "site/build.py"), str(src), str(out), "--name", name],
                                    capture_output=True, text=True)
                self.assertEqual(rc.returncode, 0, rc.stderr)
                index = (out / "index.html").read_text()
                self.assertEqual('<meta http-equiv="refresh" content="0; url=getting_started.html">' in index, redirects, name)
                if redirects:
                    start = (out / "getting_started.html").read_text()
                    self.assertNotIn("navigation-prev", start)
                    self.assertIn('href="getting_started.html"', (out / "more.html").read_text())   # the lockup
                    self.assertIn("more.html", start)   # the sidebar, from the hidden toctree


class AppPages(unittest.TestCase):
    def test_every_page_renders_and_links_its_manual(self) -> None:
        for content in sorted(build.PAGES.glob("*.toml")):
            app = content.stem
            page = build.app_page(app)
            self.assertNotIn("{{", page, app)
            self.assertIn(f'data-app="{app}"', page)
            self.assertIn(f'href="/apps/{app}/getting_started.html"', page)
            self.assertNotIn(f'href="/apps/{app}/"', page, app)   # the Docs links open Getting started, not a contents page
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
        for app in ("julix", "malachite"):
            page = build.app_page(app)
            self.assertIn("one preview tab", page, app)
            self.assertIn("Settings › Editor › Preview tabs", page, app)
            self.assertEqual(page, build.app_page(app, {app: None}), app)
        self.assertIn("a debug stop", build.app_page("julix"))
        self.assertIn("a node of the graph", build.app_page("malachite"))
        articula = build.app_page("articula")
        self.assertIn("one preview tab", articula)
        self.assertNotIn("backlink", articula)
        self.assertNotIn("twelve", articula)                                    # Articula sets no cap

    def test_undo_history_in_each_apps_release(self) -> None:
        """Undo history is in Julix's 0.2.0 (julix#121), Malachite's 0.2.1 (malachite#208/#209) and Articula's 0.2.0
        (articula#218/#220), each with only what it does: Articula's Files undo has no new or Duplicate steps and no
        100-file question."""
        for app, title in (("julix", "Undo in scripts and in Files"), ("malachite", "Undo in notes and in Files")):
            self.assertIn(f"<h3>{title}</h3>", build.app_page(app), app)
        julix = build.app_page("julix")
        self.assertIn("Duplicate and Move to trash are steps", julix)
        malachite = build.app_page("malachite")
        self.assertIn("its key at the head of Files", malachite)
        self.assertNotIn("Duplicate", malachite.split("Undo in notes and in Files", 1)[1].split("</p>", 1)[0])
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
        for title in ("A hub says what it needs", "Make a package from the hub's files", "New note from a template"):
            self.assertIn(f"<h3>{html.escape(title)}</h3>", build.app_page("malachite"))
        self.assertIn("<h3>Make a package from your scripts</h3>", build.app_page("julix"))
        self.assertIn("<h3>Make a package from your subsystems</h3>", build.app_page("simplicial"))   # simplicial 0.3.0
        articula = build.app_page("articula").split("Make a package from your models", 1)[1]
        articula = articula.split("</p>", 1)[0]
        self.assertIn("Add files", articula)
        self.assertIn("installed from elsewhere", articula)
        self.assertNotIn("needs", build.app_page("julix").split("Make a package from your scripts", 1)[1]
                         .split("</p>", 1)[0])
        self.assertIn("A subsystem file says what it needs", build.app_page("simplicial"))
        self.assertIn("Blank note and From a template…", build.app_page("malachite"))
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

    def test_articula_040(self) -> None:
        """Articula 0.4.0: no FMU path (articula#291), export --from-pst keeping the old package and never writing over
        one it kept (articula#295), the bar's icons only (articula#288); every page that named the FMU path says an
        older Articula made it. Simplicial refusing an FMU .pst is not released: no page says it does."""
        page = build.app_page("articula")
        self.assertIn("v0.4.0", page)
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

    def test_malachite_021(self) -> None:
        """Malachite 0.2.1: focus mode on Ctrl Shift F, the run keys, and no malachite gate left."""
        page = build.app_page("malachite")
        self.assertIn("Focus mode (Ctrl Shift F", page)
        self.assertIn("Ctrl Shift Enter (Note › Run all cells)", page)
        self.assertIn("v0.2.1", page)
        self.assertNotIn("malachite", build.gated_repos())

    def test_julix_030(self) -> None:
        """Julix 0.3.0: focus mode on Ctrl Shift F, Ctrl Shift Enter runs the script; scripts write into the opened
        folder, examples read-only (julix#158); the Figure panel's Save as SVG or PNG (julix#162), which replaced Export…;
        a narrow window (julix#164, #165); JulixPlot added from its repository at v0.2.0 with the runtime named
        (paperboat#432), never by name from the index (paperboat-index#5), and no julix gate left."""
        page = build.app_page("julix")
        self.assertIn("Focus mode (Ctrl Shift F", page)
        self.assertIn("F5 or Ctrl Shift Enter runs the whole script", page)
        self.assertIn("v0.3.0", page)
        self.assertIn("An example opened in place stays read-only", page)
        self.assertIn("Save key, at the right of its header", page)
        self.assertNotIn("Export…", page)
        self.assertIn("The script keeps at least 320 px", page)
        self.assertIn("paperboat package add julia https://github.com/paperboatlab/JulixPlot.jl@v0.2.0", page)
        self.assertNotIn("package install julixplot", page)
        for shot in ("save", "narrow"):
            self.assertIn(f"{shot}-light.webp", page)
        self.assertNotIn("julix", build.gated_repos())

    def test_packages_text_needs_no_release(self) -> None:
        """P5 to P7 are out (paperboat v0.3.1): the packages text shows with no release known, and the text it
        replaced (a folder's --project, the until-0.2.9 Toolkits) is gone."""
        for app in ("articula", "julix", "malachite", "simplicial"):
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
        for app, title in (("articula", "Export to the other apps"), ("malachite", "Make it a station")):
            page = build.app_page(app)
            self.assertEqual(page.count(title), 1, app)
            self.assertIn("podman or docker", page.split(title, 1)[1].split("</p>", 1)[0], app)
        export = build.app_page("articula").split("Export to the other apps", 1)[1].split("</p>", 1)[0]
        self.assertIn("writes no .pst", export)
        self.assertNotIn("without a module", export)

    def test_paperboat_050_and_simplicial_030(self) -> None:
        """Paperboat 0.5.0 and Simplicial 0.3.0: the minimum Paperboat, an upgrade restarting an idle daemon, package
        add at a tag (runtime first), and no simplicial gate left."""
        page = build.app_page("simplicial")
        self.assertIn("v0.3.0", page)
        self.assertIn("needs Paperboat 0.5.0 or newer", page)
        self.assertIn("station ABI 2", page)
        self.assertIn("Ctrl Shift F", page)
        self.assertNotIn("simplicial", build.gated_repos())
        page = build.download_page()
        self.assertIn("paperboat package add julia https://github.com/paperboatlab/JulixPlot.jl@v0.2.0", page)
        self.assertNotIn("package install julixplot", page)
        self.assertIn("restarts on its own once nothing runs in it", page)
        self.assertIn("paperboat update --install", page)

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
