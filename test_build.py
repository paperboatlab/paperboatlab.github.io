#!/usr/bin/env python3
"""Unit and integration tests for multi-version git-tracked docs building."""

import html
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

    @SPHINX
    def test_end_to_end_multi_version_build_and_cache_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work = tmp / "work"
            out = tmp / "out"
            prev = tmp / "prev"

            # Create a local app repo with v0.1.0, v0.2.0, a release branch from v0.2.0, and dev.
            app_remote = tmp / "remotes/demo-app"
            init_repo(app_remote, {"docs/index.rst": "Demo\n====\n\nVersion 0.1.0.\n"}, branch="dev")
            git(app_remote, "tag", "v0.1.0")
            (app_remote / "docs/index.rst").write_text("Demo\n====\n\nVersion 0.2.0.\n")
            git(app_remote, "commit", "-qam", "v0.2.0")
            git(app_remote, "tag", "v0.2.0")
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
            self.assertFalse((out / "apps/demo-app/release").exists())   # the release branch is v0.2.0
            self.assertIn("Release channel.", (out / "apps/demo-app/v0.2.0/index.html").read_text())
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
            self.assertEqual(demo_entry["version"], "v0.2.0")
            self.assertEqual(demo_entry["channel"], "release")
            self.assertEqual(demo_entry["help"], "apps/demo-app/help.json")
            self.assertEqual([v["version"] for v in demo_entry["versions"]], ["v0.2.0", "v0.1.0", "dev"])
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


@SPHINX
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

# ── The docs design: pb-reference, help-id, the checks, /docs/<app>/ (docs/site/pbref.py, pbcheck.py; build.py) ──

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


def design_docs(app: str = "demo", interface: str = "") -> dict[str, str]:
    """An app's docs written to the design: Getting started, the Interface reference with a help id, the generated
    reference pages."""
    pages = {"shortcuts": "keys", "commands": "commands", "settings": "settings", "messages": "messages"}
    files = {
        "index.rst": "Demo\n====\n\n.. toctree::\n   :hidden:\n\n   getting-started\n   reference/interface\n"
                     + "".join(f"   reference/{p}\n" for p in pages),
        "getting-started.rst": "Getting started\n===============\n\nPress :kbd:`F5`. See :doc:`reference/interface`.\n",
        "reference/interface.rst": interface or "Interface\n=========\n\nThe window.\n\nFigure\n------\n\n.. help-id:: "
                                   f"{app}.panel.figure\n\nThe figure.\n",
        **{f"reference/{p}.rst": f"{p.title()}\n{'=' * len(p)}\n\n.. pb-reference:: {k}\n" for p, k in pages.items()},
        **export(app),
    }
    return files


def build_docs(files: dict[str, str], out: Path, *args: str, name: str = "apps/demo") -> subprocess.CompletedProcess:
    src = out.parent / (out.name + "-src")
    for rel, content in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(content)
    return subprocess.run([sys.executable, str(build.DOCS / "site/build.py"), str(src), str(out), "--name", name,
                           "--title", "Demo", *args], capture_output=True, text=True)


@SPHINX
class DocsDesign(unittest.TestCase):
    def test_pb_reference_renders_the_apps_own_entries_and_names_the_shared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_docs(design_docs(), out)
            self.assertEqual(res.returncode, 0, res.stderr)
            keys = (out / "reference/shortcuts.html").read_text()
            self.assertIn("<strong>Kernel › Run the script</strong>", keys)
            self.assertIn('<kbd class="kbd docutils literal notranslate">F5</kbd>', keys)
            self.assertNotIn("<strong>File › Save</strong>", keys)          # the kit's: on the platform's page
            self.assertIn("The keys every Paperboat app shares", keys)
            self.assertIn("On a Mac, Ctrl is Cmd", keys)
            commands = (out / "reference/commands.html").read_text()
            self.assertIn("a script is open", commands)
            self.assertIn(">Enter</kbd>", commands)                          # its second key
            settings = (out / "reference/settings.html").read_text()
            self.assertIn("demo.wrap", settings)
            self.assertNotIn("<code class=\"docutils literal notranslate\"><span class=\"pre\">theme</span>", settings)
            messages = (out / "reference/messages.html").read_text()
            # one section per message, its title as the app shows it, with its help id's anchor
            self.assertRegex(messages, r'<section id="couldn-t-save-name"[^>]*>|id="demo-msg-save-failed"')
            self.assertIn("Couldn’t save {name}", messages)
            self.assertIn("<strong>What to do:</strong> Save again.", messages)
            self.assertEqual(messages.count("<h2>Starting"), 2)                # the same title twice is two sections
            self.assertNotIn("{what} copied</h2>", messages)                 # the kit's
            self.assertIn("{what} copied", messages)                         # …named in the shared line
            # an address in a message's text is an example, shown as code, never a link (one to a page that isn't
            # there failed the site's link check: malachite's docs.urls message)
            self.assertIn('<code class="docutils literal notranslate"><span class="pre">https://example.org/docs/0.4/</span></code>', messages)
            self.assertIn('<span class="pre">https://example.org/help</span></code>).', messages)
            self.assertNotIn('href="https://example.org', messages)

    def test_the_shared_line_links_the_platforms_page_when_there_is_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            import os
            env_before = os.environ.get("PB_PLATFORM_REF")
            os.environ["PB_PLATFORM_REF"] = json.dumps({"keys": "https://example.org/paperboat/reference/shortcuts.html"})
            try:
                res = build_docs(design_docs(), out)
            finally:
                os.environ.pop("PB_PLATFORM_REF") if env_before is None else os.environ.update(PB_PLATFORM_REF=env_before)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn('href="https://example.org/paperboat/reference/shortcuts.html"', (out / "reference/shortcuts.html").read_text())
            self.assertNotIn("example.org", (out / "reference/commands.html").read_text())   # no page: no link

    def test_help_ids_lead_to_their_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_docs(design_docs(), out)
            self.assertEqual(res.returncode, 0, res.stderr)
            figure = (out / "help/demo.panel.figure.html").read_text()
            self.assertIn('url=../reference/interface.html#demo-panel-figure', figure)
            self.assertIn('id="demo-panel-figure"', (out / "reference/interface.html").read_text())
            self.assertIn("#demo-msg-save-failed", (out / "help/demo.msg.save-failed.html").read_text())
            self.assertIn('id="demo-msg-preparing"', (out / "reference/messages.html").read_text())
            # a kit message has no section here: allowed, said, and led to the Messages page meanwhile
            self.assertIn("kit.msg.* help ids have no section", res.stderr)
            self.assertIn("url=../reference/messages.html\"", (out / "help/kit.msg.copied.html").read_text())
            help_json = json.loads((out / "help.json").read_text())
            self.assertTrue(help_json["help_ids"]["demo.panel.figure"].endswith("reference/interface.html#demo-panel-figure"))

    def test_kit_messages_go_to_a_messages_page_at_the_top_too(self) -> None:
        """An app whose Messages page is messages.rst, not reference/messages.rst (Simplicial 0.4.1's): a kit message's
        help id still leads there, so its Learn more doesn't miss."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            files = design_docs()
            files["messages.rst"] = files.pop("reference/messages.rst")
            files["index.rst"] = files["index.rst"].replace("reference/messages", "messages")
            res = build_docs(files, out)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn('url=../messages.html"', (out / "help/kit.msg.copied.html").read_text())

    def test_an_id_without_a_section_fails_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for loose in ((), ("--loose",)):   # with or without warnings as errors: the app's CI fails too
                out = Path(tmp) / f"out{len(loose)}"
                res = build_docs(design_docs(interface="Interface\n=========\n\nThe window, with one id.\n\nFiles\n-----\n\n"
                                             ".. help-id:: demo.msg.started\n\nNot the figure.\n\nAgain\n-----\n\n.. help-id:: demo.msg.started\n\nTwice.\n"), out, *loose)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("help id demo.panel.figure (panel: Figure) has no section", res.stderr)

    def test_an_unknown_id_or_one_out_of_place_fails_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = build_docs(design_docs(interface="Interface\n=========\n\nFigure\n------\n\n.. help-id:: demo.panel.figure\n\n"
                                         "Plots\n-----\n\n.. help-id:: demo.panel.plots\n\nNo such panel.\n"), Path(tmp) / "a")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("help-id demo.panel.plots is not in export/help-ids.json", res.stderr)
            res = build_docs(design_docs(interface="Interface\n=========\n\nFigure\n------\n\nText first.\n\n"
                                         ".. help-id:: demo.panel.figure\n"), Path(tmp) / "b")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("help-id goes right after a section's title", res.stderr)

    def test_the_platforms_two_exports(self) -> None:
        """The platform exports one folder per program (export/paperboat/, the CLI; export/launcher/, the Launcher):
        pb-reference takes it with :export:, and :shared: own gives the kit's messages, the platform's own, their
        sections. Its help ids are one set, marked over time: an id with no section is a warning, not a failure."""
        def ex(app, msgs, extra=()):
            head = {"app": app, "version": "0.6.0"}
            return {f"export/{app}/messages.json": json.dumps({"schema": "paperboat-messages/1", **head, "messages": msgs}),
                    f"export/{app}/help-ids.json": json.dumps({"schema": "paperboat-help-ids/1", **head, "ids": [
                        *({"id": m["id"], "kind": "message", "title": m["title"]} for m in msgs), *extra]})}
        cli = [{"id": "paperboat.msg.app-needs-tool", "level": "error", "from": "server", "title": "{app} needs {tool}",
                "meaning": "Missing.", "fix": "Install it."}]
        launcher = [{"id": "launcher.msg.up-to-date", "level": "done", "from": "page", "title": "Up to date",
                     "meaning": "Nothing newer.", "fix": "Nothing."},
                    {"id": "kit.msg.copied", "level": "done", "from": "kit", "title": "{what} copied", "meaning": "Copied.", "fix": "Nothing."}]
        files = {"index.rst": "Paperboat\n=========\n\nThe platform.\n\n.. toctree::\n\n   user/launcher\n   user/messages-cli\n   user/messages-launcher\n",
                 "user/launcher.rst": "Launcher\n========\n\nApps\n----\n\n.. help-id:: launcher.page.apps\n\nThe apps.\n",
                 "user/messages-cli.rst": "CLI messages\n============\n\n.. pb-reference:: messages\n   :export: paperboat\n",
                 "user/messages-launcher.rst": "Launcher messages\n=================\n\n.. pb-reference:: messages\n   :export: launcher\n   :shared: own\n",
                 **ex("paperboat", cli), **ex("launcher", launcher, ({"id": "launcher.page.apps", "kind": "page", "title": "Apps"},
                                                                     {"id": "launcher.dialog.about", "kind": "dialog", "title": "About"}))}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_docs(files, out, name="paperboat")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("1 help ids have no section yet (launcher.dialog.about)", res.stderr)
            self.assertIn('id="paperboat-msg-app-needs-tool"', (out / "user/messages-cli.html").read_text())
            launcher_page = (out / "user/messages-launcher.html").read_text()
            self.assertIn('id="kit-msg-copied"', launcher_page)                 # the kit's message: the platform's own
            self.assertNotIn("every Paperboat app shows the same way", launcher_page)
            self.assertIn("#kit-msg-copied", (out / "help/kit.msg.copied.html").read_text())
            self.assertIn("url=../user/launcher.html#launcher-page-apps", (out / "help/launcher.page.apps.html").read_text())
            self.assertFalse((out / "help/launcher.dialog.about.html").exists())   # build.py's help_redirects writes it
            # an app's docs are strict: the same id missing fails them
            res = build_docs(files, Path(tmp) / "app")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("help id launcher.dialog.about (dialog: About) has no section", res.stderr)
            # an export that isn't there is said, as the kind's
            files["user/messages-cli.rst"] = files["user/messages-cli.rst"].replace(":export: paperboat", ":export: tui")
            res = build_docs(files, Path(tmp) / "none", name="paperboat")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("no export/tui/messages.json beside the docs", res.stderr)

    def test_docs_from_before_the_design_build_as_before(self) -> None:
        """An export without a help-id anywhere: the old docs of an app that already exports (Julix's main before
        its rewrite) build, without the checks."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_docs({"index.rst": "Demo\n====\n\nPress Ctrl+K ▸ Run.\n", **export()}, out)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse((out / "help").exists())
            self.assertFalse(build.on_design(Path(tmp) / "out-src"))
            self.assertTrue(build.on_design(Path(tmp) / "out-src") is False)

    def test_the_notation_is_linted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            files = design_docs()
            files["getting-started.rst"] = "Getting started\n===============\n\nPress :kbd:`Ctrl+K`, then **View ▸ Focus mode**.\n"
            res = build_docs(files, Path(tmp) / "out")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("getting-started.rst:4: a key written with +", res.stderr)
            self.assertIn("getting-started.rst:4: a menu path with ▸", res.stderr)

    def test_screenshots_are_present_in_pairs_and_shown(self) -> None:
        shot = lambda name, cls: f".. image:: /_static/shots/{name}\n   :class: {cls}\n   :alt: The figure\n\n"
        with tempfile.TemporaryDirectory() as tmp:
            for case, (shown, present, expect) in {
                "pair": (("demo-start-window-light.webp", "demo-start-window-dark.webp"), ("demo-start-window-light.webp", "demo-start-window-dark.webp"), None),
                "no dark": (("demo-start-window-light.webp",), ("demo-start-window-light.webp", "demo-start-window-dark.webp"), "shown without demo-start-window-dark.webp"),
                "orphan": (("demo-start-window-light.webp", "demo-start-window-dark.webp"), ("demo-start-window-light.webp", "demo-start-window-dark.webp", "demo-start-old-light.webp"), "demo-start-old-light.webp is shown on no page"),
                "missing": (("demo-start-window-light.webp", "demo-start-window-dark.webp"), ("demo-start-window-light.webp",), "demo-start-window-dark.webp"),
            }.items():
                files = design_docs()
                files["getting-started.rst"] += "\n" + "".join(shot(n, "only-dark" if "dark" in n else "only-light") for n in shown)
                out = Path(tmp) / case.replace(" ", "-")
                src = out.parent / (out.name + "-src") / "_static/shots"
                src.mkdir(parents=True)
                for n in present:
                    (src / n).write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
                res = build_docs(files, out)
                if expect is None:
                    self.assertEqual(res.returncode, 0, res.stderr)
                    page = (out / "getting-started.html").read_text()
                    self.assertRegex(page, r'<img alt="The figure" class="only-light" src="_images/demo-start-window-light.webp"')
                    self.assertRegex(page, r'<img alt="The figure" class="only-dark" src="_images/demo-start-window-dark.webp"')
                    # the theme shows the mode's one only: Shibuya's mode on <html>, else the system's
                    css = (out / "_static/brand.css").read_text()
                    self.assertIn("html.light .only-dark, html.dark .only-light { display: none !important; }", css)
                    self.assertIn("@media (prefers-color-scheme: dark) { html:not(.light):not(.dark) .only-light", css)
                else:
                    self.assertNotEqual(res.returncode, 0, case)
                    self.assertIn(expect, res.stderr, case)

    def test_an_unreleased_build_says_so_on_every_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_docs(design_docs(), out, "--version", "next", "--unreleased", "https://example.org/apps/demo/")
            self.assertEqual(res.returncode, 0, res.stderr)
            for page in ("getting-started.html", "reference/messages.html"):
                text = (out / page).read_text()
                self.assertIn("<b>Unreleased.</b>", text)
                self.assertIn('href="https://example.org/apps/demo/"', text)
            self.assertIn("url=getting-started.html", (out / "index.html").read_text())   # the design's slug opens it
            res = build_docs(design_docs(), Path(tmp) / "released", "--version", "0.4.0")
            self.assertNotIn("Unreleased.", (Path(tmp) / "released/getting-started.html").read_text())

    def test_the_top_bar_names_the_docs_that_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            import os
            os.environ["PB_DOCS_NAV"] = json.dumps([{"key": "paperboat", "title": "Paperboat", "url": "https://example.org/paperboat/"},
                                                    {"key": "demo", "title": "Demo", "url": "https://example.org/apps/demo/"}])
            try:
                res = build_docs(design_docs(), out)
            finally:
                os.environ.pop("PB_DOCS_NAV")
            self.assertEqual(res.returncode, 0, res.stderr)
            text = (out / "reference/interface.html").read_text()
            self.assertIn('<nav class="sy-head-links pb-docs-nav" aria-label="Docs">', text)
            self.assertIn('href="https://example.org/paperboat/">Paperboat</a>', text)
            src = Path(tmp) / "out-src"
            sites = [{"site": "paperboat", "title": "Paperboat", "versions": [{"src": src, "channel": "dev"}]},
                     {"site": "apps/julix", "title": "Julix", "versions": [{"src": src, "channel": "dev"}]},
                     {"site": "apps/malachite", "title": "Malachite", "versions": [{"src": None, "channel": "dev"}]}]
            nav = build.docs_nav(sites, "https://example.org/")
            self.assertEqual([n["title"] for n in nav], ["Paperboat", "Julix"])   # no docs, no Develop: left out
            self.assertEqual(nav[1]["url"], "https://example.org/apps/julix/getting-started.html")

    def test_pb_links_between_sections(self) -> None:
        """:pb: links to /docs/<section>/<version>/; a target this build hasn't is listed, and never fails it (-W)."""
        with tempfile.TemporaryDirectory() as tmp:
            files = design_docs("julix")
            files["getting-started.rst"] = ("Getting started\n===============\n\nSee :pb:`the trash <paperboat/reference/interface#trash>`, "
                                            ":pb:`julix/reference/interface#julix-panel-figure`, :pb:`the figure <julix/reference/interface#figure>`, "
                                            ":pb:`julix/reference/interface#nowhere` and :pb:`julix/guides/missing`.\n")
            for version, folder in (("next", "next"), ("v0.4.0", "0.4.0"), ("dev", "next")):
                out = Path(tmp) / version
                res = build_docs(files, out, "--version", version, name="apps/julix")
                self.assertEqual(res.returncode, 0, res.stderr)
                text = (out / "getting-started.html").read_text()
                self.assertIn(f'href="https://paperboatlab.org/docs/paperboat/{folder}/reference/interface.html#trash">the trash</a>', text)
            self.assertIn('href="reference/interface.html#julix-panel-figure"', text)   # this section's: relative
            self.assertIn('href="reference/interface.html#figure">the figure</a>', text)
            self.assertIn("3 :pb: link(s) to targets not in this build", res.stderr)
            self.assertIn("paperboat/reference/interface#trash (another section's: not in this build)", res.stderr)
            self.assertIn("julix/reference/interface#nowhere (no #nowhere on that page)", res.stderr)
            self.assertIn("julix/guides/missing (no such page)", res.stderr)
            self.assertNotIn("#figure (no", res.stderr)
            # with no text of its own: the target's titles when the build has it, the path in words otherwise
            files["getting-started.rst"] = ("Getting started\n===============\n\n:pb:`julix/reference/interface#figure`, "
                                            ":pb:`julix/reference/interface`, :pb:`julix/reference/interface#interface`, "
                                            ":pb:`paperboat/reference/interface#the-bar`, :pb:`malachite/guides/keep-a-hub-in-the-cloud`, "
                                            ":pb:`julix/guides/run-a-script#the-console`.\n")
            res = build_docs(files, Path(tmp) / "auto", name="apps/julix")
            self.assertEqual(res.returncode, 0, res.stderr)
            text = (Path(tmp) / "auto/getting-started.html").read_text()
            self.assertIn('href="reference/interface.html#figure">Interface, Figure</a>', text)
            self.assertIn('href="reference/interface.html">Interface</a>', text)
            self.assertIn('href="reference/interface.html#interface">Interface</a>', text)
            self.assertIn('reference/interface.html#the-bar">Paperboat: Interface, The bar</a>', text)
            self.assertIn('keep-a-hub-in-the-cloud.html">Malachite: Keep a hub in the cloud</a>', text)
            self.assertIn('run-a-script.html#the-console">Julix: Run a script, The console</a>', text)
            self.assertNotIn(">julix/", text)
            self.assertNotIn(">paperboat/", text)
            files["getting-started.rst"] = "Getting started\n===============\n\n:pb:`nowhere/page`\n"
            self.assertNotEqual(build_docs(files, Path(tmp) / "bad", name="apps/julix").returncode, 0)   # not a section: an error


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
            # a :pb: link to a page still to be written only warns
            (site / "docs/demo/next/c.html").write_text('<a class="pb-xref reference external" href="https://paperboatlab.org/docs/paperboat/next/x.html">x</a>')
            self.assertIn(("docs/demo/next/c.html", "https://paperboatlab.org/docs/paperboat/next/x.html", "no such page" + build.XREF_NOTE),
                          build.check_links(site, "https://paperboatlab.org/"))
            # a broken link on a design page fails; one on a page from before the design only warns
            self.assertEqual(build.links_report(site, "https://paperboatlab.org/"), 1)
            (site / "docs/demo/next/a.html").write_text('<h2 id="here">Here</h2>')
            self.assertEqual(build.links_report(site, "https://paperboatlab.org/"), 0)


@SPHINX
class DesignDocsPaths(unittest.TestCase):
    def test_next_and_releases_on_the_design_beside_todays_docs(self) -> None:
        """An app whose main is on the design gets /docs/<app>/next/ (unreleased), and a release tag on the design
        /docs/<app>/<version>/; its /apps/<app>/ pages stay, and stay the default until a release is on the design."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            remote = tmp / "remotes/demo"
            init_repo(remote, {"docs/index.rst": "Demo\n====\n\n.. toctree::\n   :hidden:\n\n   getting_started\n",
                               "docs/getting_started.rst": "Getting started\n===============\n\nOld.\n"}, branch="main")
            git(remote, "tag", "v0.3.0")
            git(remote, "rm", "-q", "-r", "docs")
            for rel, content in design_docs("demo").items():
                (remote / "docs" / rel).parent.mkdir(parents=True, exist_ok=True)
                (remote / "docs" / rel).write_text(content)
            git(remote, "add", ".")
            git(remote, "commit", "-q", "-m", "docs on the design")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "demo"\nrepo = "{remote}"\n',
                                          "docs/index.rst": "Paperboat\n=========\n\nThe platform.\n",
                                          "docs/user/shortcuts.rst": ":orphan:\n\nShortcuts\n=========\n\nEvery app's.\n"}, branch="main")
            import shutil
            old_argv, old_env = sys.argv, dict(__import__("os").environ)
            try:
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                self.assertEqual(build.main(), 0)
            finally:
                sys.argv = old_argv
                __import__("os").environ.clear(); __import__("os").environ.update(old_env)
            # today's docs: the release, the default
            self.assertIn("Old.", (out / "apps/demo/getting_started.html").read_text())
            # main, on the design: /docs/demo/next/, unreleased, linking today's docs; its help ids there
            nxt = (out / "docs/demo/next/getting-started.html").read_text()
            self.assertIn("<b>Unreleased.</b>", nxt)
            self.assertIn(f'href="{build.SITE_ORG_URL}apps/demo/getting_started.html"', nxt)
            self.assertTrue((out / "docs/demo/next/help/demo.panel.figure.html").exists())
            self.assertIn('"version": "next"', (out / "docs/demo/next/help.json").read_text()[:400])
            # the shared keys link the platform's Shortcuts page (its user manual's, before the design's reference)
            self.assertIn(f'href="{build.SITE_ORG_URL}paperboat/user/shortcuts.html"', (out / "docs/demo/next/reference/shortcuts.html").read_text())
            # /docs/demo/ leads to today's docs until a release is on the design
            self.assertIn(f"url={build.SITE_ORG_URL}apps/demo/getting_started.html", (out / "docs/demo/index.html").read_text())
            # the v0.3.0 tag is from before the design: /apps/demo/v0.3.0/ only
            self.assertTrue((out / "apps/demo/v0.3.0/index.html").exists())
            self.assertFalse((out / "docs/demo/0.3.0").exists())
            # both pickers offer next
            self.assertIn(f'href="{build.SITE_ORG_URL}docs/demo/next/"', (out / "apps/demo/getting_started.html").read_text())
            self.assertIn(f'href="{build.SITE_ORG_URL}apps/demo/v0.3.0/"', nxt)
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d["status"]) for d in entry["docs"]], [("next", "ok")])
            search = json.loads((out / "_hub/search.json").read_text())
            self.assertTrue(any(i["site"] == "demo · next" and i["title"] == "Figure" for i in search["items"]))
            self.assertEqual(build.links_report(out, build.SITE_ORG_URL), 0)

            # A release on the design: /docs/demo/0.4.0/, and /docs/demo/ leads to it
            git(remote, "tag", "v0.4.0")
            try:
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused", "--fetch"]
                build.main()
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                self.assertEqual(build.main(), 0)
            finally:
                sys.argv = old_argv
                __import__("os").environ.clear(); __import__("os").environ.update(old_env)
            self.assertNotIn("Unreleased.", (out / "docs/demo/0.4.0/getting-started.html").read_text())
            self.assertTrue((out / "docs/demo/0.4.0/help/demo.panel.figure.html").exists())
            self.assertIn(f"url={build.SITE_ORG_URL}docs/demo/0.4.0/getting-started.html", (out / "docs/demo/index.html").read_text())
            self.assertEqual(build.release_name("v0.4.0"), "0.4.0")

            # A docs fix after the release, on a release branch from v0.4.0: /docs/demo/0.4.0/ and /apps/demo/ show it,
            # and each picker lists 0.4.0 once
            git(remote, "checkout", "-q", "-b", "release", "v0.4.0")
            page = remote / "docs/getting-started.rst"
            page.write_text(page.read_text() + "\nFixed after the release.\n")
            git(remote, "commit", "-qam", "docs fix")
            git(remote, "checkout", "-q", "main")
            try:
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused", "--fetch"]
                build.main()
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                self.assertEqual(build.main(), 0)
            finally:
                sys.argv = old_argv
                __import__("os").environ.clear(); __import__("os").environ.update(old_env)
            self.assertIn("Fixed after the release.", (out / "docs/demo/0.4.0/getting-started.html").read_text())
            self.assertIn("Fixed after the release.", (out / "apps/demo/v0.4.0/getting-started.html").read_text())
            self.assertIn("Fixed after the release.", (out / "apps/demo/getting-started.html").read_text())
            self.assertFalse((out / "apps/demo/release").exists())
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual(entry["version"], "v0.4.0")
            self.assertEqual([v["version"] for v in entry["versions"]], ["v0.4.0", "v0.3.0", "dev"])
            self.assertEqual([d["version"] for d in entry["docs"]], ["next", "0.4.0"])
            picker = (out / "docs/demo/0.4.0/getting-started.html").read_text()
            self.assertEqual(picker.count(f'href="{build.SITE_ORG_URL}docs/demo/0.4.0/"'), 1)
            self.assertNotIn("/release/", picker)

    def test_help_ids_without_the_design_still_reach_the_docs(self) -> None:
        """A release whose docs export help ids but mark no section (the app's F1 opens /docs/<app>/<version>/help/<id>.html)
        is published at /docs/<app>/<version>/ from its usual build, each help id leading to the best page for it, and
        /docs/<app>/ leads to it; once its sections are marked, the design's build takes over."""
        ids = {"schema": "paperboat-help-ids/1", "app": "demo", "version": "0.4.1", "ids": [
            {"id": "demo.panel.flow", "kind": "panel", "title": "Flow"},
            {"id": "demo.dialog.run-settings", "kind": "dialog", "title": "Run settings…"},
            {"id": "demo.msg.station-refused", "kind": "message", "title": "The station was refused"},
            {"id": "kit.msg.copied", "kind": "message", "title": "{what} copied"}]}
        docs = {"docs/index.rst": "Demo\n====\n\n.. toctree::\n   :hidden:\n\n   getting_started\n   user_manual\n",
                "docs/getting_started.rst": "Getting started\n===============\n\nStart here.\n",
                "docs/user_manual.rst": "User Manual\n===========\n\nThe window.\n\nFlow\n----\n\nWire blocks.\n",
                "docs/export/help-ids.json": json.dumps(ids)}
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            remote = tmp / "remotes/demo"
            init_repo(remote, docs, branch="main")
            git(remote, "tag", "v0.4.1")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            init_repo(work / "platform", {"apps.toml": f'[[apps]]\nname = "demo"\nrepo = "{remote}"\n',
                                          "docs/index.rst": "Paperboat\n=========\n\nThe platform.\n"}, branch="main")
            old_argv, old_env = sys.argv, dict(__import__("os").environ)

            def run_build() -> None:
                try:
                    sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused", "--fetch"]
                    build.main()
                    sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                    self.assertEqual(build.main(), 0)
                finally:
                    sys.argv = old_argv
                    __import__("os").environ.clear(); __import__("os").environ.update(old_env)

            run_build()
            rel = out / "docs/demo/0.4.1"
            self.assertIn("Wire blocks.", (rel / "user_manual.html").read_text())
            self.assertNotIn("Unreleased.", (rel / "user_manual.html").read_text())
            self.assertIn("<b>Unreleased.</b>", (out / "docs/demo/next/user_manual.html").read_text())
            redirect = lambda i, d=rel: re.search(r'url=([^"]+)"', (d / "help" / f"{i}.html").read_text()).group(1)
            self.assertEqual(redirect("demo.panel.flow"), "../user_manual.html#flow")             # its section
            self.assertEqual(redirect("demo.dialog.run-settings"), "../user_manual.html")          # the user manual
            self.assertEqual(redirect("demo.msg.station-refused"), "../getting_started.html")      # the start page
            self.assertEqual(redirect("kit.msg.copied"), "../getting_started.html")                # never the toctree
            help_ids = json.loads((rel / "help.json").read_text())["help_ids"]
            self.assertEqual(help_ids["demo.panel.flow"], f"{build.SITE_ORG_URL}docs/demo/0.4.1/user_manual.html#flow")
            self.assertIn(f"url={build.SITE_ORG_URL}docs/demo/0.4.1/getting_started.html", (out / "docs/demo/index.html").read_text())
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d.get("design")) for d in entry["docs"]], [("next", False), ("0.4.1", False)])
            # a broken link on these pages only warns, as on /apps/demo/
            (rel / "broken.html").write_text('<a href="nowhere.html">x</a>')
            self.assertEqual(build.links_report(out, build.SITE_ORG_URL), 0)

            # main marks its sections: the design's build takes over /docs/demo/next/, strict
            page = remote / "docs/user_manual.rst"
            page.write_text(page.read_text().replace("Flow\n----\n", "Flow\n----\n\n.. help-id:: demo.panel.flow\n"))
            for i in ("demo.dialog.run-settings", "demo.msg.station-refused"):
                page.write_text(page.read_text() + f"\n{i}\n{'-' * len(i)}\n\n.. help-id:: {i}\n\nText.\n")
            git(remote, "commit", "-qam", "help ids marked")
            __import__("shutil").rmtree(work / "demo")   # a fresh clone, as CI's: a clone's own main stays where it was
            run_build()
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d.get("design")) for d in entry["docs"]], [("next", None), ("0.4.1", False)])
            self.assertIn("#demo-panel-flow", (out / "docs/demo/next/help/demo.panel.flow.html").read_text())



    def test_the_platforms_docs_and_the_launchers_help(self) -> None:
        """Paperboat 0.6.0's CLI opens /docs/paperboat/0.6.0/help/<id>.html and its Launcher
        /docs/launcher/0.6.0/help/<id>.html: the platform's docs are built there too (its release branch, and its main
        as next) from the version that exports help ids, beside /paperboat/; an older version stays in the picker at
        /paperboat/<tag>/. The Launcher has no docs of its own: each of its ids leads to the Paperboat docs' section,
        and an id no section names yet to the best page."""
        ids = lambda app, entries: json.dumps({"schema": "paperboat-help-ids/1", "app": app, "version": "0.6.0", "ids": entries})
        docs = {"docs/index.rst": "Paperboat\n=========\n\nThe platform, its manuals.\n\n.. toctree::\n\n   user/index\n",
                "docs/user/index.rst": "User manual\n===========\n\nFor everyone.\n\n.. toctree::\n\n   launcher\n",
                "docs/user/launcher.rst": "Launcher\n========\n\nApps\n----\n\n.. help-id:: launcher.page.apps\n\nThe apps.\n",
                "docs/export/paperboat/help-ids.json": ids("paperboat", [{"id": "paperboat.msg.hosted-stale", "kind": "message", "title": "stale"}]),
                "docs/export/launcher/help-ids.json": ids("launcher", [{"id": "launcher.page.apps", "kind": "page", "title": "Apps"},
                                                                     {"id": "launcher.dialog.about", "kind": "dialog", "title": "About"}])}
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            remote = tmp / "remotes/paperboat"
            init_repo(remote, {"apps.toml": "", "docs/index.rst": "Paperboat\n=========\n\nThe platform.\n"}, branch="main")
            git(remote, "tag", "v0.5.0")
            for rel, content in docs.items():
                (remote / rel).parent.mkdir(parents=True, exist_ok=True)
                (remote / rel).write_text(content)
            git(remote, "add", "-A"); git(remote, "commit", "-qm", "0.6.0"); git(remote, "tag", "v0.6.0")
            git(remote, "branch", "release", "v0.6.0")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
            git(tmp, "clone", "-q", str(remote), str(work / "platform"))
            old_argv, old_env = sys.argv, dict(__import__("os").environ)
            try:
                sys.argv = ["build.py", "--work", str(work), "--out", str(out), "--engine", "unused"]
                self.assertEqual(build.main(), 0)
            finally:
                sys.argv = old_argv
                __import__("os").environ.clear(); __import__("os").environ.update(old_env)
            org = build.SITE_ORG_URL
            self.assertIn(f"url={org}docs/paperboat/0.6.0/", (out / "docs/paperboat/index.html").read_text())
            self.assertTrue((out / "docs/paperboat/next/user/launcher.html").exists())
            self.assertFalse((out / "docs/paperboat/0.5.0").exists())
            page = (out / "docs/paperboat/0.6.0/user/launcher.html").read_text()
            self.assertIn(f'href="{org}paperboat/v0.5.0/"', page)                   # 0.5.0 in the picker, as it was
            self.assertTrue((out / "paperboat/user/launcher.html").exists())        # /paperboat/ stays
            to = lambda f: re.search(r'url=([^"]+)"', f.read_text()).group(1)
            self.assertEqual(to(out / "docs/paperboat/0.6.0/help/launcher.page.apps.html"), "../user/launcher.html#launcher-page-apps")
            self.assertEqual(to(out / "docs/paperboat/0.6.0/help/paperboat.msg.hosted-stale.html"), "../index.html")   # the best page
            self.assertEqual(to(out / "docs/paperboat/0.6.0/help/launcher.dialog.about.html"), "../user/index.html")    # the user manual
            self.assertEqual(to(out / "docs/launcher/0.6.0/help/launcher.page.apps.html"),
                             f"{org}docs/paperboat/0.6.0/user/launcher.html#launcher-page-apps")
            self.assertEqual(to(out / "docs/launcher/0.6.0/help/launcher.dialog.about.html"), f"{org}docs/paperboat/0.6.0/user/index.html")
            self.assertFalse((out / "docs/launcher/0.6.0/help/paperboat.msg.hosted-stale.html").exists())   # the CLI's
            self.assertIn(f"url={org}docs/paperboat/0.6.0/", (out / "docs/launcher/index.html").read_text())
            help_ids = json.loads((out / "docs/paperboat/0.6.0/help.json").read_text())["help_ids"]
            self.assertEqual(help_ids["launcher.page.apps"], f"{org}docs/paperboat/0.6.0/user/launcher.html#launcher-page-apps")
            self.assertEqual(help_ids["paperboat.msg.hosted-stale"], f"{org}docs/paperboat/0.6.0/index.html")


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
        self.assertIn('<a class="k qui" href="/apps/malachite/getting_started.html">Read the docs</a>', page)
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


@SPHINX
class HubDocs(unittest.TestCase):
    """An app whose docs/ is a Malachite hub (it has .malachite/): each such version exported by `malachite hub site`
    at /docs/<app>/<version>/, its released Sphinx versions built as before."""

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
        and /paperboat/dev/, no longer built by Sphinx, leads each page to it (apps' released docs link it)."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out = tmp / "work", tmp / "out"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            ids = lambda app, *i: json.dumps({"schema": "paperboat-help-ids/1", "app": app, "ids": [{"id": x} for x in i]})
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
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
            self.assertIn(f'url={org}docs/paperboat/next/getting-started.html"',
                          (out / "paperboat/dev/getting-started.html").read_text())
            self.assertIn(f'url={org}docs/paperboat/next/"', (out / "paperboat/dev/index.html").read_text())
            self.assertFalse((out / "paperboat/dev/help").exists())
            self.assertFalse((out / "paperboat/dev/reader").exists())

    def test_next_from_the_hub_releases_from_sphinx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            work, out, remote = tmp / "work", tmp / "out", tmp / "remotes/demo"
            malachite = tmp / "malachite"
            malachite.write_text(FAKE_MALACHITE)
            malachite.chmod(0o755)
            # v0.4.0 on the Sphinx design; then main's docs become a hub
            init_repo(remote, {f"docs/{k}": v for k, v in design_docs("demo").items()}, branch="main")
            git(remote, "tag", "v0.4.0")
            git(remote, "rm", "-q", "-r", "docs")
            init_repo(remote, {"docs/.malachite/hub.toml": 'name = "Demo docs"\n', "docs/index.md": "# Demo hub\n",
                               **{f"docs/{k}": v for k, v in export("demo").items()}}, branch="main")
            init_repo(work / "simplicial", {"toolkits.toml": ""}, branch="dev")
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
            self.assertEqual(called["guides"]["paperboat"], f"{org}paperboat/")   # the platform's docs, not on the design
            self.assertTrue((out / "docs/demo/next/help/demo.panel.figure.html").exists())   # F1's address, the export's
            # the release stays Sphinx, and /docs/demo/ leads to it; its picker offers next
            self.assertTrue((out / "docs/demo/0.4.0/help.json").exists())
            self.assertIn(f"url={org}docs/demo/0.4.0/getting-started.html", (out / "docs/demo/index.html").read_text())
            self.assertIn(f'href="{org}docs/demo/next/"', (out / "docs/demo/0.4.0/getting-started.html").read_text())
            # a hub version has no /apps/demo/<version>/ build
            self.assertFalse((out / "apps/demo/dev").exists())
            entry = next(s for s in json.loads((out / "sites.json").read_text()) if s["site"] == "apps/demo")
            self.assertEqual([(d["version"], d["status"], d.get("hub", False)) for d in entry["docs"]],
                             [("next", "ok", True), ("0.4.0", "ok", False)])
            # versions.json: the reader's guides and versions beside the site's own keys
            versions = json.loads((out / "versions.json").read_text())
            self.assertEqual(versions["schema"], "malachite-reader-versions/1")
            self.assertIn("sites", versions)
            demo = next(g for g in versions["guides"] if g["id"] == "demo")
            self.assertEqual(demo["name"], "Demo")
            self.assertEqual(demo["versions"], [{"id": "next", "unreleased": True, "url": f"{org}docs/demo/next/"},
                                                {"id": "0.4.0", "url": f"{org}docs/demo/0.4.0/", "note": "older site"}])
            # _hub/search.json: the top bar's items, and the reader's merged search with each page's guide and version
            search = json.loads((out / "_hub/search.json").read_text())
            self.assertEqual(search["schema"], "malachite-reader-search/1")
            hub_page = next(p for p in search["pages"] if p["guide"] == "demo" and p["version"] == "next")
            self.assertEqual(hub_page["url"], f"{org}docs/demo/next/index.html")
            self.assertTrue(any(p["guide"] == "demo" and p["version"] == "0.4.0" and p["title"] == "Interface"
                                and "Figure" in p["headings"] for p in search["pages"]))
            self.assertTrue(any(i["site"] == "Demo · next" and i["title"] == "Demo hub" for i in search["items"]))
            # its links into another guide warn as :pb: links do; its own resolve
            broken = build.check_links(out, org)
            self.assertEqual([b for b in broken if b[0].startswith("docs/demo/next/") and not b[2].endswith(build.HUB_XREF_NOTE)], [])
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


class Rst2Hub(unittest.TestCase):
    """docs/site/rst2hub.py: an app's Sphinx docs moved once into a Malachite hub (the app's docs/ from then on)."""

    @SPHINX
    def test_rst2hub_writes_the_docs_as_a_hub(self) -> None:
        extra = {
            "concepts/maths.rst": "Maths\n=====\n\nThe gain :math:`K^2`, as :pb:`hubs <paperboat/concepts/hubs>` say,"
                                  " and :pb:`back <demo/reference/interface#demo-panel-figure>`, or"
                                  " :pb:`the message <demo/reference/messages#demo-msg-save-failed>`.\n\n.. math::\n\n"
                                  "   y = K x\n\n.. warning:: Mind the gap.\n\n.. figure:: ../_static/shots/demo-x-light.webp\n"
                                  "   :class: only-light\n   :alt: A light one.\n\n.. figure:: ../_static/shots/demo-x-dark.webp\n"
                                  "   :class: only-dark\n   :alt: A dark one.\n\n.. code-block:: julia\n\n   x = 1\n\n"
                                  ".. list-table::\n   :header-rows: 1\n\n"
                                  "   * - A\n     - B\n   * - ``a|b``\n     - two\n\n       paragraphs\n\n"
                                  "- 0.1.7: not a list item\n",
            "_static/shots/demo-x-light.webp": "light", "_static/shots/demo-x-dark.webp": "dark",
        }
        files = design_docs()
        files["index.rst"] = files["index.rst"].replace("   reference/interface\n", "   reference/interface\n   concepts/maths\n")
        with tempfile.TemporaryDirectory() as tmp:
            src, hub = Path(tmp) / "docs", Path(tmp) / "hub"
            for rel, text in {**files, **extra}.items():
                (src / rel).parent.mkdir(parents=True, exist_ok=True)
                (src / rel).write_text(text)
            res = subprocess.run([sys.executable, str(build.DOCS / "site/rst2hub.py"), str(src), str(hub), "--app", "demo",
                                  "--title", "Demo docs"], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stderr, "")
            read = lambda p: (hub / p).read_text()
            # the root's toctree: a folder's pages bring in its index note, which lists them in order
            self.assertIn("```toctree\n[[getting-started]]\n[[reference/index]]\n[[concepts/index]]\n```", read("index.md"))
            self.assertIn("[[reference/interface]]\n[[reference/shortcuts]]", read("reference/index.md"))
            self.assertIn('title = "Demo docs"', read(".malachite/reader.toml"))
            # help ids in front matter, a section by its heading's id; the reference as blocks the reader draws
            self.assertTrue(read("reference/interface.md").startswith('---\nhelp: ["demo.panel.figure#figure"]\n---\n\n# Interface\n'))
            self.assertIn("```reference messages\n```", read("reference/messages.md"))
            self.assertIn("```reference keys\n```", read("reference/shortcuts.md"))
            # a link to a page is a Markdown link to its note, from this note's folder
            self.assertIn("Press `F5`. See [Interface](reference/interface.md).", read("getting-started.md"))
            maths = read("concepts/maths.md")
            self.assertTrue(maths.startswith("# Maths\n"), maths)   # the title is its heading: no front matter
            self.assertIn("$K^2$", maths)
            self.assertIn("$$\ny = K x\n$$", maths)
            # into another guide: pb:; into this one: the note, at the heading's id (a message's: its help id)
            self.assertIn("[hubs](pb:paperboat/concepts/hubs)", maths)
            self.assertIn("[back](../reference/interface.md#figure)", maths)
            self.assertIn("[the message](../reference/messages.md#demo.msg.save-failed)", maths)
            self.assertIn("> [!warning]\n> Mind the gap.", maths)
            self.assertIn("```julia\nx = 1\n```", maths)
            # a pair is one embed of the -light picture; both go into shots/
            self.assertIn("![A light one.](../shots/demo-x-light.webp)", maths)
            self.assertNotIn("dark", maths)
            self.assertTrue((hub / "shots/demo-x-light.webp").exists())
            self.assertTrue((hub / "shots/demo-x-dark.webp").exists())
            self.assertIn("| `a\\|b` | two · paragraphs |", maths)
            self.assertIn("- 0.1.7: not a list item", maths)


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
