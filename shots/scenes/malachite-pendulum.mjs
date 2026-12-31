// Malachite on the Pendulum lab.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { HOME, paperboat, pointer, sleep, version } from "../lib.mjs";

const DAY = "2026-12-13T21:56:00";

/** A note of the hub, opened from the files. */
export async function note(page, file, folder = "notes") {
  if (folder) await page.getByText(folder, { exact: true }).first().click();
  await page.getByText(file, { exact: true }).first().click();
  await page.locator(".edit.blocks").waitFor({ timeout: 300_000 });
  await sleep(4);
}

/** Scrolls the note until the part stands `gap` px under the top of the page. */
export const scrollTo = (page, selector, gap = 16, nth = 0) => page.evaluate(([selector, gap, nth]) => {
  const s = document.querySelector(".edit.blocks"), e = s.querySelectorAll(selector)[nth];
  s.scrollTop += e.getBoundingClientRect().y - s.getBoundingClientRect().y - gap;
}, [selector, gap, nth]);

// every scene starts from the hub with one version, of the day its last note was written
const scene = (run, more = {}) => ({ app: "malachite", project: "pendulum-lab", run,
  setup: (t) => version(t.folder, DAY), ...more });

const scenes = {
  // the hub exported as a site, read in a browser
  "malachite/export-site": {
    app: "malachite", project: "pendulum-lab",
    async serve() {
      const site = path.join(HOME, "site");
      fs.rmSync(site, { recursive: true, force: true });
      paperboat("hub", "site", "Pendulum lab", site);
      const port = 32196;
      const server = spawn("python3", ["-I", "-m", "http.server", String(port), "--bind", "127.0.0.1", "--directory", site], { stdio: "ignore" });
      await sleep(1.5);
      return { url: `http://127.0.0.1:${port}/`, stop: () => { server.kill(); fs.rmSync(site, { recursive: true, force: true }); } };
    },
    async run(page) {
      await page.getByRole("link", { name: "Bench notes" }).first().click();
      await page.getByText("The cart pendulum's equations").first().click();
      await sleep(4);
    },
  },

  // the diagram of the apparatus, and the recording of the test beside it
  "malachite/media": scene(async (page) => {
    await note(page, "first-balance.md");
    await scrollTo(page, ".pm-embed", 16);
    await sleep(2);
  }),

  "malachite/views": scene(async (page) => {
    await page.keyboard.press("Alt+2");
    await page.getByText("in progress").first().waitFor();
    await sleep(3);
  }),

  "malachite/toctree": scene(async (page) => {
    await note(page, "index.md");
    await page.getByText("index.md", { exact: true }).nth(1).click();
    await sleep(4);
  }),

  // the script that works out the gains, run in the note, over the flow that uses them
  "malachite/apps-in-a-note": scene(async (page) => {
    await note(page, "balance.md", null);
    await scrollTo(page, "h1", 24);
    await sleep(3);
  }),

  "malachite/housekeeping": scene(async (page) => {
    await note(page, "balance.md", null);
    await page.getByText("notes", { exact: true }).first().click();
    await page.getByText("equations.md", { exact: true }).click({ button: "right" });
    await page.getByRole("menuitem", { name: /^Rename/ }).click();
    await page.locator(".dialog").waitFor();
    await page.keyboard.press("Control+a");
    await page.keyboard.type("notes/equations-of-motion");
    await page.getByText(/Rewrites \d+ links/).waitFor();
    await sleep(1);
  }),
};
export default scenes;

// ------------------------------------------------------------------------------------------- the moving pictures

const centre = async (locator) => {
  const b = await locator.boundingBox();
  return [b.x + b.width / 2, b.y + b.height / 2];
};

/** The drawn pointer goes to a part in a few frames, and the real one with it. */
export async function moveTo(page, t, from, to, steps = 6, ms = 60) {
  for (let i = 1; i <= steps; i++) {
    const x = i / steps, e = x * x * (3 - 2 * x);
    const at = [from[0] + (to[0] - from[0]) * e, from[1] + (to[1] - from[1]) * e];
    await pointer(page, ...at);
    await t.frame(ms);
  }
  await page.mouse.move(...to);
}

const without = (folder, ...parts) => fs.rmSync(path.join(folder, ".paperboat", "out", ...parts), { recursive: true, force: true });

Object.assign(scenes, {
  // headings, a list with checkboxes, a link in double brackets and a flow shown with an exclamation mark
  "malachite/syntax": {
    app: "malachite", project: "pendulum-lab", moving: true,
    setup: (t) => {
      fs.writeFileSync(path.join(t.folder, "notes", "push-2.md"),
        "---\ncreated: 2026-12-13T21:36:00Z\nauthor: Mei\nkind: note\nstatus: open\n---\n\n# A second push\n");
      // named in the contents list like the other notes, so that Files marks it as no odd one out
      const index = path.join(t.folder, "notes", "index.md");
      fs.writeFileSync(index, fs.readFileSync(index, "utf8").replace("[[three-apps]]\n", "[[three-apps]]\n[[push-2]]\n"));
      version(t.folder, DAY);
    },
    async run(page, t) {
      await note(page, "push-2.md");
      await page.locator(".edit.blocks h1").click();
      await page.keyboard.press("End");
      await page.keyboard.press("Enter");
      await sleep(1);
      const type = async (text, ms = 300, wait = 0.3) => {
        await page.keyboard.type(text, { delay: 15 });
        await sleep(wait);
        await t.frame(ms);
      };
      await t.frame(800);
      await type("The same 0.5 N push, with K from ", 300);
      await type("[[lqr", 600, 1.5);
      await page.keyboard.press("Enter");
      await sleep(0.5);
      await type(".", 300);
      await page.keyboard.press("Enter");
      await type("## Before the run", 500);
      await page.keyboard.press("Enter");
      await type("- [ ] Load K into the flow", 400);
      await page.keyboard.press("Enter");
      await type("Log the motor current", 400);
      await page.keyboard.press("Enter");
      await page.keyboard.press("Enter");
      await type("![[balance", 600, 1.5);
      await page.keyboard.press("Enter");
      await sleep(3);
      await t.frame(500);
      // up a little, so that the flow shown in the note is whole
      const [from, to] = await page.evaluate(() => {
        const s = document.querySelector(".edit.blocks"), h = s.querySelector("h1");
        return [s.scrollTop, Math.min(s.scrollHeight - s.clientHeight, s.scrollTop + h.getBoundingClientRect().y - s.getBoundingClientRect().y - 24)];
      });
      for (let i = 1; i <= 5; i++) {
        const x = i / 5;
        await page.evaluate((y) => { document.querySelector(".edit.blocks").scrollTop = y; }, from + (to - from) * x * x * (3 - 2 * x));
        await sleep(0.05);
        await t.frame(i < 5 ? 70 : 2000);
      }
    },
  },

  // a snippet run in the note, its plot kept below; then the linked script
  "malachite/cells": {
    app: "malachite", project: "pendulum-lab", moving: true,
    // both cells are run once beforehand, so that the times in the picture are those of a session that is warm; what that
    // run left behind goes again
    setup: async (t) => {
      without(t.folder, "notes_open-loop-run_md");
      // the hub's version first: opening it would save one dated today
      version(t.folder, DAY);
      const b = await t.h.browser();
      try {
        const page = await b.newPage({ viewport: { width: 1440, height: 900 } });
        await page.goto(t.h.openApp("malachite", t.folder));
        await note(page, "open-loop-run.md");
        const blocks = page.locator(".edit.blocks");
        await blocks.getByRole("button", { name: /^Run/ }).first().click();
        await page.getByText(/past horizontal at t = \d/).first().waitFor({ timeout: 600_000 });
        await blocks.locator(".runcard").last().getByRole("button", { name: /^Run/ }).first().click();
        await page.getByText(/open-loop poles: \[/).first().waitFor({ timeout: 600_000 });
        await sleep(3);
      } finally {
        await b.close();
      }
      without(t.folder, "notes_open-loop-run_md");
      fs.rmSync(path.join(t.folder, ".paperboat", "log"), { recursive: true, force: true });
    },
    async run(page, t) {
      await note(page, "open-loop-run.md");
      await scrollTo(page, "h1", 24);
      await sleep(2);
      await t.frame(1200);
      const cell = page.locator(".edit.blocks").getByRole("button", { name: /^Run/ }).first();
      let at = [900, 660];
      const press = async (button, ms) => {
        const to = await centre(button);
        await moveTo(page, t, at, to, 5);
        at = to;
        await button.click();
        await sleep(0.25);
        await t.frame(ms);
      };
      await press(cell, 500);
      await page.getByText(/past horizontal at t = \d/).first().waitFor({ timeout: 300_000 });
      await sleep(4);
      await pointer(page, ...at);
      await t.frame(1800);
      // down to the script's card, which runs the same way
      const top = await page.evaluate(() => document.querySelector(".edit.blocks").scrollTop);
      const end = await page.evaluate(() => { const s = document.querySelector(".edit.blocks"); return s.scrollHeight - s.clientHeight; });
      await pointer(page, -100, -100);
      for (let i = 1; i <= 6; i++) {
        const x = i / 6;
        await page.evaluate((y) => { document.querySelector(".edit.blocks").scrollTop = y; }, top + (end - top) * x * x * (3 - 2 * x));
        await t.frame(70);
      }
      at = [900, 660];
      const script = page.locator(".edit.blocks .runcard").last().getByRole("button", { name: /^Run/ }).first();
      await press(script, 400);
      await page.getByText(/open-loop poles: \[/).first().waitFor({ timeout: 300_000 });
      await sleep(3);
      await pointer(page, ...at);
      await t.frame(2000);
    },
  },

  // the earlier gain against today's, side by side
  "malachite/restore": {
    app: "malachite", project: "pendulum-lab", moving: true,
    setup: (t) => {
      const file = path.join(t.folder, "notes", "controller.md");
      const now = fs.readFileSync(file, "utf8");
      fs.writeFileSync(file, now.replace(/^With Q = diag\(60.*$/m,
        "With Q = diag(10, 1, 1, 1) the pendulum came back slowly and the cart drifted 9 cm.").replace(/\nNext: load K[\s\S]*$/, ""));
      version(t.folder, "2026-12-12T18:40:00");
      fs.writeFileSync(file, now);
      version(t.folder, DAY);
    },
    async run(page, t) {
      await note(page, "controller.md");
      await page.evaluate(() => { const s = document.querySelector(".edit.blocks"); s.scrollTop = s.scrollHeight; });
      await sleep(3);
      await t.frame(1500);
      const restore = page.locator('[data-help="malachite.panel.links"] button', { hasText: /^Restore$/ }).last();
      const row = page.locator('[data-help="malachite.panel.links"]').getByText("Added").last();
      await row.hover();
      const to = await centre(restore);
      await moveTo(page, t, [900, 640], to);
      await restore.click();
      await page.locator('[data-help="malachite.dialog.restore-version"]').waitFor();
      await sleep(1);
      await pointer(page, ...to);
      await t.frame(1600);
      const split = page.getByRole("dialog").getByText("Split", { exact: true });
      await moveTo(page, t, to, await centre(split));
      await split.click();
      await sleep(1);
      await t.frame(2800);
    },
  },
});
