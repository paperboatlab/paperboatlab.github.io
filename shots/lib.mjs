// What every scene needs: a fresh copy of its project in the test copy's HOME, the released app started on it, a headless
// browser, and the picture or frames written out. Runs only in a test copy (see README.md), never on your own Paperboat.
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

export const HERE = path.dirname(new URL(import.meta.url).pathname);
export const REPO = path.dirname(HERE);
const ENV = process.env.PBD_ENV;
if (!ENV || !process.env.PBD_NAME || os.homedir() !== "/home/mei")
  throw new Error("run me with take.sh, in a shell that sourced a test copy's env.sh");
export const PROJECTS = process.env.SITE_PROJECTS ?? path.join(ENV, "..", "site-pages", "projects");
export const HOME = os.homedir();
const require = createRequire(path.join(ENV, "shots", "package.json"));
export const { chromium } = require("playwright-core");

export const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));

export function sh(cmd, args = [], opt = {}) {
  const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 900_000, cwd: HOME, ...opt });
  if (r.status !== 0) throw new Error(`${cmd} ${args.join(" ")}: ${r.stderr || r.stdout || r.error?.message}`);
  return r.stdout;
}
export const paperboat = (...args) => sh("paperboat", args);

/** ~/<name>, made afresh from the project `from`. Only a folder made here before is replaced. */
export function place(from, name = path.basename(from)) {
  const record = path.join(process.env.PBD, "site-copies.json");
  const made = fs.existsSync(record) ? JSON.parse(fs.readFileSync(record, "utf8")) : [];
  const to = path.join(HOME, name);
  if (fs.existsSync(to)) {
    if (!made.includes(name)) throw new Error(`${to} exists and was not made here`);
    spawnSync("podman", ["unshare", "true"]);
    fs.rmSync(to, { recursive: true, force: true });
  }
  fs.writeFileSync(record, JSON.stringify([...new Set([...made, name])]));
  fs.cpSync(path.resolve(PROJECTS, from), to, { recursive: true, preserveTimestamps: true });
  const hub = path.join(to, ".paperboat", "hub.toml");
  if (fs.existsSync(hub)) {
    // its history is kept apart from the folder, under the hub's id: a fresh copy starts without the last one's
    const id = fs.readFileSync(hub, "utf8").match(/^id = "([\w-]+)"/m)[1];
    fs.rmSync(path.join(process.env.PAPERBOAT_HOME, "hubs", id), { recursive: true, force: true });
    paperboat("hub", "add", to);
  }
  return to;
}

/** The hub as it is now, kept as a version made on `day` (the app's own history, with git told the date). */
export function version(folder, day) {
  const bin = fs.mkdtempSync("/tmp/site-git-");
  const git = sh("sh", ["-c", "command -v git"]).trim();
  fs.writeFileSync(path.join(bin, "git"), `#!/bin/sh\nGIT_AUTHOR_DATE="${day}" GIT_COMMITTER_DATE="${day}" exec ${git} "$@"\n`, { mode: 0o755 });
  const server = path.join(process.env.PAPERBOAT_HOME, "apps", "malachite", "server");
  sh("node", ["--input-type=module", "-e", `
    const { Hub } = await import("${server}/hub.ts"); const { History } = await import("${server}/history.ts");
    new History(new Hub(process.cwd())).save();`], { cwd: folder, env: { ...process.env, PATH: `${bin}:${process.env.PATH}` } });
  fs.rmSync(bin, { recursive: true, force: true });
}

/** A clean start: no session, a fresh daemon, no hub known, nothing recent, the usual settings. */
export function reset() {
  paperboat("session", "stop", "--all");
  paperboat("daemon", "stop");
  for (const f of ["recent.json", "hubs.toml"]) fs.rmSync(path.join(process.env.PAPERBOAT_HOME, f), { force: true });
  usualSettings();
  paperboat("runtime", "ps");
}

// what somebody chose in the copy (a smaller note text, say) goes; what Paperboat itself wrote down stays
function usualSettings() {
  const file = path.join(process.env.PAPERBOAT_HOME, "settings.json");
  if (!fs.existsSync(file)) return;
  const all = JSON.parse(fs.readFileSync(file, "utf8"));
  const kept = Object.entries(all).filter(([k]) => k === "rev" || k === "version" || k.startsWith("moved."));
  fs.writeFileSync(file, JSON.stringify(Object.fromEntries(kept), null, 2) + "\n", { mode: 0o600 });
}

export function openApp(app, folder) {
  const out = paperboat("app", "open", app, ...(folder ? [folder] : []), "--start", "--no-open");
  const url = out.match(/http:\/\/127\.0\.0\.1:\d+\/\S*/)?.[0];
  if (!url) throw new Error(`paperboat app open ${app} gave no address: ${out}`);
  return url;
}

const freePort = () => new Promise((res) => {
  const s = net.createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => res(port)); });
});

/** A Simplicial station of a folder, run on its port until stop() is called. Its module is built already. */
export async function station(folder, port) {
  const taken = () => new Promise((res) => {
    const s = net.connect(port, "127.0.0.1", () => { s.destroy(); res(true); }).on("error", () => res(false));
  });
  // station ports are the computer's: another copy's station would answer in this one's place
  if (await taken()) throw new Error(`something already listens on port ${port}`);
  const log = [];
  const child = spawn("simplicial", ["run", folder, "--port", String(port), "--no-build"], { detached: true, cwd: HOME });
  for (const s of [child.stdout, child.stderr]) s.on("data", (d) => log.push(String(d)));
  const stop = async () => {
    try { process.kill(-child.pid, "SIGTERM"); } catch { /* gone */ }
    await sleep(2);
    try { process.kill(-child.pid, "SIGKILL"); } catch { /* gone */ }
  };
  for (let i = 0; i < 400 && child.exitCode === null; i++) {
    if (await taken()) return stop;
    await sleep(0.3);
  }
  await stop();
  throw new Error(`the station of ${folder} did not start: ${log.join("").slice(-600)}`);
}

/** The Launcher, in a virtual display, as a window driven over DevTools. */
export async function launcher() {
  const exe = process.env.SHOTS_LAUNCHER_BIN;
  fs.rmSync(path.join(process.env.PAPERBOAT_HOME, "launcher"), { recursive: true, force: true });
  const port = await freePort();
  const env = { ...process.env, XDG_RUNTIME_DIR: process.env.PAPERBOAT_RUNTIME_DIR, XDG_SESSION_TYPE: "x11",
    DBUS_SESSION_BUS_ADDRESS: "unix:path=/dev/null", WAYLAND_DISPLAY: "shots-no-screen" };
  delete env.DISPLAY;
  const child = spawn("xvfb-run", ["-a", "-s", "-screen 0 3200x2200x24", "nice", exe, "--no-sandbox", "--ozone-platform=x11",
    "--force-device-scale-factor=2", `--remote-debugging-port=${port}`], { detached: true, stdio: "ignore", env, cwd: HOME });
  const kill = async () => {
    try { process.kill(-child.pid, "SIGTERM"); } catch { /* gone */ }
    await sleep(1);
    try { process.kill(-child.pid, "SIGKILL"); } catch { /* gone */ }
  };
  const url = `http://127.0.0.1:${port}`, until = Date.now() + 60_000;
  for (;;) {
    const pages = await fetch(`${url}/json/list`).then((r) => r.json(), () => []);
    if (pages.some((x) => x.type === "page")) break;
    if (Date.now() > until) { await kill(); throw new Error("the Launcher did not open its window"); }
    await sleep(0.3);
  }
  const browser = await chromium.connectOverCDP(url);
  const page = browser.contexts()[0].pages()[0];
  return { page, stop: async () => { await browser.close().catch(() => {}); await kill(); } };
}

export async function browser() {
  return chromium.launch({ executablePath: process.env.SHOTS_CHROME,
    args: ["--no-sandbox", "--hide-scrollbars", "--force-color-profile=srgb", "--font-render-hinting=none",
      "--auto-accept-this-tab-capture"] });   // the apps' own Screenshot and annotate asks for this tab
}

// no blinking caret, no toast, no unread dot: a picture at rest
const QUIET = "*{caret-color:transparent!important}.cm-cursorLayer{animation:none!important}.toasts{display:none!important}";
export const quiet = (page, css = "") => page.evaluate((css) => {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(css);
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
}, QUIET + css);

// the bell without its unread dot, cleared as a reader would: by looking at the list
export const plainBell = (page) => page.evaluate(async () => {
  // opened and shut at once, the list counts as seen and the bell loses its dot
  const bell = document.querySelector('button[aria-label*="unseen"][aria-label^="Notifications"]');
  if (!bell) return;
  bell.click();
  await new Promise((ok) => setTimeout(ok, 100));
  bell.click();
  await new Promise((ok) => setTimeout(ok, 200));
});

/** The mouse pointer of a moving picture: a headless browser draws none. */
export async function pointer(page, x, y, down = false) {
  await page.evaluate(([x, y, down]) => {
    let p = document.getElementById("site-pointer");
    if (!p) {
      p = document.createElement("div");
      p.id = "site-pointer";
      p.style.cssText = "position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;width:22px;height:28px";
      p.innerHTML = '<svg width="22" height="28" viewBox="0 0 22 28"><path d="M2 2v20l5-4.6 3.4 7.8 3.6-1.6-3.4-7.6h7z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
      document.documentElement.append(p);
    }
    p.style.transform = `translate(${x - 2}px, ${y - 2}px)`;
    p.hidden = x < 0;
  }, [x, y, down]);
}

/** What a tidy window must not show: named, so it is seen before the picture is kept. */
export const untidy = (page) => page.evaluate(() => {
  const seen = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none"; };
  const out = [];
  for (const e of document.querySelectorAll(".toast, [role=alert]")) if (seen(e)) out.push(`toast/alert: ${e.textContent.slice(0, 120)}`);
  for (const e of document.querySelectorAll("button, a")) if (seen(e) && /^Update( |$)/.test(e.textContent.trim())) out.push(`update offered: ${e.textContent.trim()}`);
  for (const e of document.querySelectorAll(".banner, [class*=banner]")) if (seen(e)) out.push(`banner: ${e.textContent.slice(0, 120)}`);
  for (const e of document.querySelectorAll("[class*=badge]")) if (seen(e) && e.textContent.trim()) out.push(`badge: ${e.className} ${e.textContent.trim()}`);
  const a = document.querySelector(":focus-visible");
  if (a && a !== document.body) out.push(`focus ring: ${a.tagName} ${a.className} ${a.getAttribute("aria-label") ?? ""}`);
  return out;
});

export function encode(frames, out, size) {
  const spec = path.join(path.dirname(frames[0].file), "frames.json");
  fs.writeFileSync(spec, JSON.stringify({ frames, out, size }));
  process.stdout.write(execFileSync("python3", ["-I", path.join(HERE, "encode.py"), spec], { encoding: "utf8" }));
}
