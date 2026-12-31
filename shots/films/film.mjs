// film.mjs [<film>...] [--theme light|dark] [--out <folder>] [--compose]: each film from a fresh copy of its project and
// a fresh app, once per theme. `montage` is put together from what the four apps' takes left in $FILM_FRAMES;
// --compose only draws the films again from there. Run through film.sh.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import * as h from "../lib.mjs";
import { Film } from "./record.mjs";

const HERE = path.join(h.HERE, "films");
const FRAMES = process.env.FILM_FRAMES ?? "/var/tmp/site-films";
// an ffmpeg with x264, which not every system's has (README.md); it has to lie outside /home
const FFMPEG = process.env.FILM_FFMPEG ?? [path.join(FRAMES, "ffmpeg"), "ffmpeg"].find((f) => {
  try { return execFileSync(f, ["-hide_banner", "-encoders"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).includes("libx264 "); }
  catch { return false; }
});
const APPS = ["articula", "simplicial", "julix", "malachite"]; // as the montage shows them
const ALL = [...APPS, "collaboration", "montage"];

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i < 0 ? fallback : args.splice(i, 2)[1];
};
const flag = (name) => args.includes(name) && !!args.splice(args.indexOf(name), 1);
const themes = option("--theme", "light,dark").split(",");
const out = path.resolve(h.REPO, option("--out", "home/media"));
const composeOnly = flag("--compose");
const names = args.length ? args : ALL;

if (!FFMPEG) throw new Error("no ffmpeg with x264: see README.md");
const failed = [];
for (const name of names) {
  for (const theme of name === "collaboration" ? [""] : themes) {
    const started = Date.now();
    console.log(`${name} ${theme}`);
    try {
      if (name === "montage") compose(APPS.map((a) => dir(a, theme)), "montage", theme, [1536, 864], 11000);
      else {
        const scene = (await import(path.join(HERE, "scenes", `${name}.mjs`))).default;
        if (!composeOnly) await take(name, scene, theme);
        compose([dir(name, theme)], name, theme, scene.out, scene.max_kb);
      }
      console.log(`  ${Math.round((Date.now() - started) / 1000)} s`);
    } catch (e) {
      failed.push(`${name} ${theme}: ${e.message.slice(0, 800)}`);
      console.log(`  FAILED: ${e.stack.slice(0, 1500)}`);
    }
  }
}
try { h.paperboat("session", "stop", "--all"); h.paperboat("daemon", "stop"); } catch (e) { console.log(e.message); }
if (failed.length) { console.log("failed:\n" + failed.join("\n")); process.exit(1); }
process.exit(0);

function dir(name, theme) {
  return path.join(FRAMES, theme ? `${name}-${theme}` : name);
}

function compose(parts, name, theme, size, max_kb) {
  for (const p of parts) if (!fs.existsSync(path.join(p, "timeline.json"))) throw new Error(`no take in ${p}`);
  fs.mkdirSync(out, { recursive: true });
  const base = path.join(out, theme ? `${name}-${theme}` : name);
  const spec = path.join(FRAMES, `compose-${path.basename(base)}.json`);
  fs.writeFileSync(spec, JSON.stringify({ parts, size, max_kb, ffmpeg: FFMPEG, mp4: `${base}.mp4`, webp: `${base}.webp` }));
  process.stdout.write(execFileSync("python3", ["-I", path.join(HERE, "compose.py"), spec],
    { encoding: "utf8", timeout: 1_800_000 }));
}

async function take(name, scene, only) {
  const work = dir(name, only), theme = only || "light";
  fs.rmSync(work, { recursive: true, force: true });
  fs.mkdirSync(work, { recursive: true });
  let b = null, film = null, extra = null;
  const context = { h, theme, here: HERE };
  try {
    h.reset();
    context.folder = scene.project ? h.place(scene.project, scene.folder) : null;
    if (scene.setup) extra = await scene.setup(context);
    // a scene without an app of its own has made its address in setup
    if (scene.app) context.url = h.openApp(scene.app, context.folder);
    b = await h.browser();
    // the times the window shows read mid-morning, whenever the film is made
    const off = 10 - new Date().getUTCHours();
    const c = await b.newContext({ viewport: { width: scene.page[0], height: scene.page[1] }, deviceScaleFactor: 2,
      colorScheme: theme, reducedMotion: "no-preference", timezoneId: `Etc/GMT${off > 0 ? "-" : "+"}${Math.abs(off)}` });
    const page = await c.newPage();
    await Film.attach(page);
    await page.goto(scene.query ? new URL(scene.query(context.folder), context.url).href : context.url);
    await page.evaluate(() => document.fonts.ready.then(() => {}));
    await h.sleep(2);
    film = new Film(page, { dir: work, size: scene.page, scale: 2, accent: scene.accent });
    await film.start();
    await film.rate(1);
    try {
      await scene.prepare?.(page, context, film);
      await film.rest();
      for (const what of await h.untidy(page)) console.log(`  untidy at the start: ${what}`);
      await scene.play(page, film, context);
      for (const what of await h.untidy(page)) console.log(`  untidy at the end: ${what}`);
    } catch (e) {
      await page.screenshot({ path: "/tmp/site-film-failed.png" }).catch(() => {});
      throw e;
    }
    film.write({ name, theme });
    console.log(`  taken: ${film.line.length} frames, ${film.shots} screenshots`);
  } finally {
    if (b) await b.close().catch(() => {});
    if (typeof extra === "function") await extra();
  }
}
