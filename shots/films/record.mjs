// The camera of the recordings: one frame at a time, so none is dropped however busy the computer is. Between two frames
// the page's animations are moved on by exactly 1/30 s; waiting for the app happens between frames and takes no time in
// the film. The pointer, the close-ups and the loop are drawn afterwards (compose.py), from what is written down here.
import fs from "node:fs";
import path from "node:path";

export const FPS = 30;
const ease = (t) => t * t * t * (t * (6 * t - 15) + 10);
const frames = (sec) => Math.max(1, Math.round(sec * FPS));

// put into every page before its own scripts: the clock of its animations, what it is still doing, a tidy bell
const IN_PAGE = `(() => {
  window.__film = {
    changed: performance.now(), asked: new Set(),
    step() {
      for (const a of document.getAnimations()) {
        const end = a.effect?.getComputedTiming().endTime;
        a.__t = (a.__t ?? Number(a.currentTime) ?? 0) + 1000 / ${FPS};
        if (Number.isFinite(end) && a.__t >= end) { try { a.finish(); } catch { a.currentTime = end; } }
        else a.currentTime = a.__t;
      }
      return new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => ok())));
    },
  };
  const fetched = window.fetch;
  window.fetch = async (...args) => {
    const what = String(args[0]?.url ?? args[0]);
    window.__film.asked.add(what);
    try { return await fetched(...args); }
    finally { window.__film.asked.delete(what); window.__film.changed = performance.now(); }
  };
  const start = () => {
    new MutationObserver(() => { window.__film.changed = performance.now(); })
      .observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
    const sheet = new CSSStyleSheet();
    // no notification, and a caret that doesn't blink
    sheet.replaceSync(".toasts{display:none!important}.cm-cursorLayer{animation:none!important}");
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    // the bell without its unread dot
    let plain = null;
    new MutationObserver(() => {
      const icon = document.querySelector('button[aria-label^="Notifications"] svg');
      if (!icon) return;
      const unseen = /unseen/.test(icon.closest("button").getAttribute("aria-label"));
      if (!unseen) plain = icon.innerHTML;
      else if (plain && icon.innerHTML !== plain) icon.innerHTML = plain;
    }).observe(document.documentElement, { subtree: true, childList: true, attributes: true });
  };
  if (document.documentElement) start(); else addEventListener("DOMContentLoaded", start);
})();`;

export class Film {
  /** `dir` takes the screenshots and the timeline; `size` is the page's, `scale` its pixels per CSS pixel. */
  constructor(page, { dir, size, scale, accent }) {
    Object.assign(this, { page, dir, size, scale, accent });
    this.cam = [0, 0, ...size];
    this.pointer = null;
    this.ghost = null;
    this.down = false;
    this.line = []; // one entry per frame of the film
    this.shots = 0;
    this.last = null;
    this.stale = true;
  }

  static async attach(page) {
    await page.addInitScript(IN_PAGE);
  }

  async start() {
    this.cdp = await this.page.context().newCDPSession(this.page);
    await this.cdp.send("Animation.enable");
    await this.rate(0);
  }

  rate(playbackRate) {
    return this.cdp.send("Animation.setPlaybackRate", { playbackRate });
  }

  /** A screenshot at the page's own pixels (the clip's scale gives them; without it they are CSS pixels). */
  async grab() {
    const [width, height] = this.size;
    const { data } = await this.cdp.send("Page.captureScreenshot",
      { format: "png", optimizeForSpeed: true, clip: { x: 0, y: 0, width, height, scale: this.scale } });
    return Buffer.from(data, "base64");
  }

  /** The page as it is now, as a new screenshot. */
  async shoot() {
    const png = await this.grab();
    if (!this.last || !png.equals(this.lastData)) {
      this.last = `${String(this.shots++).padStart(5, "0")}.png`;
      this.lastData = png;
      fs.writeFileSync(path.join(this.dir, this.last), png);
    }
    this.stale = false;
  }

  push(n = 1) {
    for (let i = 0; i < n; i++)
      this.line.push({ png: this.last, cam: this.cam.map((v) => +v.toFixed(2)),
        pointer: this.pointer && this.pointer.map((v) => +v.toFixed(2)), ghost: this.ghost });
  }

  /** One frame with whatever has happened since the last one. */
  async frame() {
    await this.page.evaluate(() => window.__film.step());
    await this.shoot();
    this.push();
  }

  /** The window at rest for `sec`: one screenshot that stays. */
  async hold(sec) {
    if (this.stale) await this.shoot();
    this.push(frames(sec));
  }

  /** `sec` of the window moving by itself. */
  async play(sec) {
    for (let i = frames(sec); i > 0; i--) await this.frame();
  }

  /** Waits, outside the film, until the app has nothing left to do: no request, and two equal pictures without a change
   *  to the page between them. A page that keeps rewriting itself without showing it (Simplicial does) is at rest once
   *  its picture has stayed the same for a while. */
  async rest({ quiet = 700, max = 120 } = {}) {
    await this.rate(1);
    const until = Date.now() + max * 1000;
    let before = null, same = 0;
    for (;;) {
      await this.page.waitForTimeout(250);
      const state = await this.page.evaluate(() => ({ asked: [...window.__film.asked],
        unchanged: performance.now() - window.__film.changed }));
      const now = state.asked.length ? null : await this.grab();
      same = now && before?.equals(now) ? same + 1 : 0;
      if (same && state.unchanged > quiet || same >= 6) break;
      before = now;
      if (Date.now() > until) throw new Error(`the app did not come to rest; still asking: ${state.asked.join(" ")}`);
    }
    await this.rate(0);
    this.stale = true;
  }

  async point(to, dx = 0.5, dy = 0.5) {
    if (Array.isArray(to)) return to;
    await to.waitFor({ state: "visible" });
    const b = await to.boundingBox();
    return [b.x + b.width * dx, b.y + b.height * dy];
  }

  /** The pointer to a place, a locator or a point, on a slight curve; the camera can go to `cam` on the way. With `unheard` the page isn't
   *  told of the pointer on the way, so it opens nothing under a pointer that only passes. */
  async move(to, { dx, dy, sec, cam, bend = 0.06, unheard = false } = {}) {
    const [x, y] = await this.point(to, dx, dy);
    const [x0, y0] = this.pointer ?? [x, y];
    const far = Math.hypot(x - x0, y - y0);
    const n = frames(sec ?? Math.min(0.85, 0.35 + far / 2000));
    const cam0 = this.cam;
    for (let i = 1; i <= n; i++) {
      const t = ease(i / n), arc = Math.sin(Math.PI * t) * bend;
      this.pointer = [x0 + (x - x0) * t - (y - y0) * arc, y0 + (y - y0) * t + (x - x0) * arc];
      if (cam) this.cam = cam0.map((v, k) => v + (cam[k] - v) * ease(i / n));
      if (!unheard) await this.page.mouse.move(...this.pointer);
      await this.frame();
    }
  }

  /** The camera to a part of the page (`[x, y, width, height]`, the film's own shape), or back to the whole window. */
  async zoom(cam, sec = 0.8) {
    const to = cam ?? [0, 0, ...this.size], from = this.cam;
    const n = frames(sec);
    for (let i = 1; i <= n; i++) {
      this.cam = from.map((v, k) => v + (to[k] - v) * ease(i / n));
      await this.frame();
    }
  }

  async press(clickCount = 1) {
    this.down = true;
    await this.page.mouse.down({ clickCount });
    await this.play(2 / FPS);
  }

  async release(sec = 3 / FPS, clickCount = 1) {
    this.down = false;
    await this.page.mouse.up({ clickCount });
    this.ghost = null;
    await this.play(sec);
  }

  async click(sec) {
    await this.press();
    await this.release(sec);
  }

  async dblclick() {
    await this.click();
    await this.press(2);
    await this.release(undefined, 2);
  }

  async type(text, each = 0.13) {
    for (const key of text) {
      await this.page.keyboard.type(key);
      await this.frame();
      this.push(frames(each) - 1);
    }
  }

  /** What the pointer drags, as a browser shows it: a picture of the element that travels with it. */
  async carry(locator) {
    const box = await locator.boundingBox();
    const name = "ghost.png";
    await locator.screenshot({ path: path.join(this.dir, name), animations: "disabled" });
    return () => {
      this.ghost = { png: name, width: box.width, at: [box.x - this.pointer[0], box.y - this.pointer[1]] };
    };
  }

  write(meta) {
    fs.writeFileSync(path.join(this.dir, "timeline.json"),
      JSON.stringify({ fps: FPS, scale: this.scale, size: this.size, accent: this.accent, ...meta, frames: this.line }));
  }
}
