// take.mjs [<app>/<picture>...] [--theme light|dark] [--out <folder>]: each picture from a fresh copy of its project and
// a fresh app, once per theme. Run through take.sh.
import fs from "node:fs";
import path from "node:path";
import * as h from "./lib.mjs";

const scenes = {};
for (const file of fs.readdirSync(path.join(h.HERE, "scenes")).filter((f) => f.endsWith(".mjs")).sort())
  Object.assign(scenes, (await import(path.join(h.HERE, "scenes", file))).default);

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i < 0 ? fallback : args.splice(i, 2)[1];
};
const themes = option("--theme", "light,dark").split(",");
const outRoot = path.resolve(h.REPO, option("--out", "pages"));
const names = args.length ? args : Object.keys(scenes);

const failed = [];
for (const name of names) {
  const scene = scenes[name];
  if (!scene) { failed.push(`${name}: no such picture`); continue; }
  for (const theme of themes) {
    const started = Date.now();
    console.log(`${name} ${theme}`);
    try {
      await take(name, scene, theme);
      console.log(`  ${Math.round((Date.now() - started) / 1000)} s`);
    } catch (e) {
      failed.push(`${name} ${theme}: ${e.message.slice(0, 600)}`);
      console.log(`  FAILED: ${e.message.slice(0, 600)}`);
    }
  }
}
try { h.paperboat("session", "stop", "--all"); h.paperboat("daemon", "stop"); } catch (e) { console.log(e.message); }
if (failed.length) { console.log("failed:\n" + failed.join("\n")); process.exit(1); }
process.exit(0);

async function take(name, scene, theme) {
  const size = scene.size ?? [1440, 900];
  const work = fs.mkdtempSync("/tmp/site-shot-");
  const frames = [];
  let target = null, close = null, extra = null;
  const context = {
    theme,
    h,
    /** One frame of the picture, `ms` long. A still picture has one, taken at the end when the scene took none. */
    async frame(ms = 0, page = target) {
      if (!frames.length) {
        await h.quiet(page, scene.css ?? "");
        await h.sleep(0.4);
        for (const what of await h.untidy(page)) console.log(`  untidy: ${what}`);
      }
      await h.plainBell(page);
      const file = path.join(work, `${String(frames.length).padStart(3, "0")}.png`);
      await page.screenshot({ path: file, caret: "hide", scale: "device", ...(scene.moving ? {} : { animations: "disabled" }) });
      frames.push({ file, ms });
    },
  };
  try {
    h.reset();
    const folder = scene.project ? h.place(scene.project, scene.folder) : null;
    context.folder = folder;
    if (scene.setup) extra = await scene.setup(context);
    if (scene.app === "launcher") {
      const l = await h.launcher();
      target = l.page;
      close = l.stop;
      const cdp = await target.context().newCDPSession(target);
      await cdp.send("Emulation.setDeviceMetricsOverride", { width: size[0], height: size[1], deviceScaleFactor: 2, mobile: false });
      await target.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    } else {
      // an app on the copy of the project, or what the scene serves itself (the exported site)
      let url;
      if (scene.serve) { const served = await scene.serve(context); url = served.url; extra = served.stop; }
      else url = h.openApp(scene.app, folder);
      const b = await h.browser();
      close = () => b.close();
      const c = await b.newContext({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: 2, colorScheme: theme,
        reducedMotion: scene.motion ? "no-preference" : "reduce" });
      target = await c.newPage();
      await target.goto(scene.query ? new URL(scene.query(folder), url).href : url);
      context.url = url;
    }
    await target.evaluate(() => document.fonts.ready.then(() => {}));
    await h.sleep(2);
    await h.plainBell(target);
    try {
      await scene.run(target, context);
    } catch (e) {
      // what the window showed when a step failed
      await target.screenshot({ path: "/tmp/site-shot-failed.png" }).catch(() => {});
      throw e;
    }
    if (!frames.length) {
      await target.mouse.move(size[0] - 2, size[1] - 2);
      await target.evaluate(() => document.activeElement?.blur?.());
      await h.sleep(0.6);
      await context.frame();
    }
    const out = path.join(outRoot, `${name}-${theme}.webp`);
    fs.mkdirSync(path.dirname(out), { recursive: true });
    h.encode(frames, out, size);
  } finally {
    if (close) await close().catch(() => {});
    if (typeof extra === "function") await extra();
    fs.rmSync(work, { recursive: true, force: true });
  }
}
