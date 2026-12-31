// The pictures of Julix: variables and scripts from Hummingbird, results, board and save from the step-response fit in
// shots/response/, debug and annotate from the tank-level script.
import fs from "node:fs";
import path from "node:path";

const panel = (page, name) => page.locator(`[data-help="julix.panel.${name}"]`);

async function open(page, file, folder) {
  const files = panel(page, "files");
  if (folder && !(await files.getByText(file, { exact: true }).isVisible()))
    await files.getByText(folder, { exact: true }).click();
  await files.getByText(file, { exact: true }).click();
  await page.waitForTimeout(600);
}

// the lowest point of the surface drawn in this part of the window: the lowest pixel in the dark end of its colours
async function lowest(page, clip) {
  const png = await page.screenshot({ clip, scale: "css" });
  const p = await page.evaluate(async (data) => {
    const img = new Image();
    img.src = "data:image/png;base64," + data;
    await img.decode();
    const c = new OffscreenCanvas(img.width, img.height).getContext("2d");
    c.drawImage(img, 0, 0);
    const d = c.getImageData(0, 0, img.width, img.height).data;
    for (let y = img.height - 1; y >= 0; y--) {
      const xs = [];
      for (let x = 0; x < img.width; x++) {
        const i = (y * img.width + x) * 4, r = d[i], g = d[i + 1], b = d[i + 2];
        if (r < 90 && g < 75 && b > 60 && b < 160 && b - g > 30) xs.push(x);
      }
      if (xs.length > 1) return { x: xs[Math.floor(xs.length / 2)], y };
    }
  }, png.toString("base64"));
  if (!p) throw new Error("no surface to mark");
  return { x: clip.x + p.x, y: clip.y + p.y };
}

// every run the session was given is over
async function finished(page) {
  for (let i = 0; i < 300; i++) {
    await page.waitForTimeout(1000);
    const r = await page.evaluate(async () => (await fetch("/api/runs")).json());
    const runs = Array.isArray(r) ? r : r.runs;
    if (runs.length && runs.every((x) => /done|failed|error/.test(x.state))) {
      if (runs.some((x) => /failed|error/.test(x.state))) throw new Error("a run failed");
      await page.waitForTimeout(1500);
      return;
    }
  }
  throw new Error("the run did not end");
}

async function run(page, file, folder) {
  await open(page, file, folder);
  await page.keyboard.press("F5");
  await finished(page);
}

// a splitter dragged to where it should be
async function handle(page, label, x) {
  const box = await page.locator(`[aria-label="${label}"]`).first().boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 300);
  await page.mouse.down();
  await page.mouse.move(x, box.y + 300, { steps: 6 });
  await page.mouse.up();
  await page.waitForTimeout(400);
}

// which panels are folded away, as the page remembers it
async function panels(page, folded) {
  await page.evaluate((v) => localStorage.setItem("julix.panels", JSON.stringify(v)), folded);
  await page.reload();
  await page.locator(".cm-content").waitFor();
  await page.waitForTimeout(3000);
}

const workspaceTab = async (page, name) => {
  await panel(page, "workspace").getByText(name, { exact: false }).first().click();
  await page.waitForTimeout(600);
};

// the Board of a folder, written as its own file: cards of the figures the three scripts make
function board(folder, cards) {
  const dir = path.join(folder, ".julix", "boards");
  fs.mkdirSync(dir, { recursive: true });
  const text = cards.map(([script, at, span], i) =>
    `\n[[card]]\nid = "c${i + 1}"\nkind = "figure"\nscript = "${script}"\nfigure = 1\nsize = "XL"\nat = [${at}]\nspan = [${span}]\n`);
  fs.writeFileSync(path.join(dir, "board-1.toml"), `name = "Board 1"\ncolumns = 6\n${text.join("")}`);
}
// the fit's figure without its legend, for the Board: while a board is arranged, the sizes of a card cover the legend and
// let a sliver of it show
function noLegend(folder) {
  const file = path.join(folder, "fit.jl");
  fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace(/^axislegend.*\n/m, ""));
}
const FIT = ["fit.jl", "0, 0", "3, 3"], RESIDUAL = ["residual.jl", "0, 3", "3, 2"], SURFACE = ["surface.jl", "3, 0", "3, 5"];

async function showBoard(page) {
  await page.keyboard.press("Alt+b");
  await panel(page, "board").waitFor();
  await page.waitForTimeout(3000);
}

// the pointer drawn and moved in a few frames, so a reader can follow it
function mouse(page, context) {
  let at = [720, 640];
  return {
    async to(x, y, down = false, steps = 6, ms = 70) {
      const [x0, y0] = at;
      for (let i = 1; i <= steps; i++) {
        const t = i / steps, e = t * t * (3 - 2 * t);
        const p = [x0 + (x - x0) * e, y0 + (y - y0) * e];
        await page.mouse.move(...p);
        await context.h.pointer(page, ...p, down);
        await context.frame(ms);
      }
      at = [x, y];
    },
    async rest(ms) {
      await page.waitForTimeout(500);
      await context.h.pointer(page, ...at);
      await context.frame(ms);
    },
    async onto(locator, dx = 0.5, dy = 0.5, steps) {
      const b = await locator.boundingBox();
      await this.to(b.x + b.width * dx, b.y + b.height * dy, false, steps);
    },
    async click(ms) {
      await page.mouse.down();
      await page.mouse.up();
      await this.rest(ms);
    },
  };
}

const hummingbird = { app: "julix", project: "Hummingbird" };
const response = { app: "julix", project: "Response" };

export default {
  "julix/variables": {
    ...hummingbird,
    async run(page) {
      await run(page, "analyze.jl", "julia");
      const prompt = page.getByRole("textbox", { name: "Julia expression" });
      await prompt.fill("R = round.(permutedims(reshape(samples[1801][11:19], 3, 3)), digits=4)");
      await prompt.press("Enter");
      await page.waitForFunction(() => /3×3 Matrix/.test(document.querySelector('[data-help="julix.panel.console"]').innerText),
        null, { timeout: 120000 });
      // the page read again has no figure beside the script, so each value fits beside its line
      await page.reload();
      await page.waitForTimeout(4000);
      await handle(page, "Workspace width", 1045);
      await panel(page, "workspace").getByText("R", { exact: true }).click();
      await page.waitForTimeout(1500);
    },
  },

  "julix/scripts": {
    ...hummingbird,
    async run(page) {
      // Files folded away once the script is open: its lines and the keys below them have the room
      await open(page, "surface.jl", "julia");
      await panels(page, { l: true, f: false, b: false, r: false });
      await page.keyboard.press("F5");
      await finished(page);
      await workspaceTab(page, "Figures");
      await handle(page, "Figure width", 600);
      await page.waitForTimeout(2000);
      // orbit the surface a little, as a reader would
      const box = await panel(page, "figure").boundingBox();
      await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.45);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * 0.44, box.y + box.height * 0.45, { steps: 10 });
      await page.mouse.up();
      await page.waitForTimeout(1500);
    },
  },

  "julix/board": {
    ...response,
    setup: ({ folder }) => { noLegend(folder); board(folder, [FIT, RESIDUAL, SURFACE]); },
    async run(page) {
      await run(page, "surface.jl");
      await run(page, "residual.jl");
      await run(page, "fit.jl");
      await showBoard(page);
      await page.getByRole("button", { name: "Arrange" }).click({ noWaitAfter: true });
      await page.waitForTimeout(2000);
    },
  },

  // a figure inspected beside its script, then dragged onto the Board beside two others and made larger
  "julix/results": {
    ...response,
    moving: true,
    setup: ({ folder }) => { noLegend(folder); board(folder, [FIT, RESIDUAL]); },
    async run(page, context) {
      await run(page, "surface.jl");
      await run(page, "residual.jl");
      await run(page, "fit.jl");
      await workspaceTab(page, "Figures");
      const m = mouse(page, context);
      await m.rest(800);
      const thumbnail = panel(page, "workspace").getByText("surface.jl · JulixPlot");
      await m.onto(thumbnail, 0.2);
      await m.click(700);
      // out of the panel: a Board takes the place of the script
      await page.mouse.down();
      await m.to(1040, 290, true, 5);
      await m.to(800, 215, true, 8);
      await m.rest(350);
      await page.mouse.up();
      await page.waitForTimeout(1500);
      await m.onto(page.getByRole("button", { name: "Board", exact: true }).first());
      await page.mouse.down();
      await page.mouse.up();
      await page.waitForTimeout(2500);
      await m.rest(350);
      await m.onto(page.getByRole("button", { name: "Arrange" }));
      await m.click(200);
      const corner = page.locator("[data-card]").filter({ hasText: "surface.jl" }).locator('[title^="Drag to resize"]');
      await m.onto(corner);
      await page.mouse.down();
      await m.to(1368, 800, true, 7);
      await page.mouse.up();
      await m.rest(300);
      await m.onto(page.getByRole("button", { name: "Done" }));
      await page.mouse.down();
      await page.mouse.up();
      await page.waitForTimeout(2000);
      await context.h.pointer(page, -1, -1);
      await context.frame(1300);
    },
  },

  // Screenshot and annotate, from the View menu: the whole window, with a mark on the plot a colleague should look at
  "julix/annotate": {
    app: "julix",
    project: "tank-level",
    async run(page, context) {
      // twice: the time the window shows is that of a session that is warm
      await run(page, "tank-level.jl");
      await run(page, "tank-level.jl");
      // the bell is read first, or its dot is in the captured window
      await context.h.plainBell(page);
      await page.getByText("View", { exact: true }).first().click();
      await page.getByText("Screenshot and annotate…").click();
      await page.getByRole("button", { name: /Capture/ }).click();
      const editor = page.getByRole("dialog", { name: "Screenshot and annotate" });
      await editor.getByText("No marks yet", { exact: false }).waitFor();
      await page.waitForTimeout(1500);
      // the bottom of the cost surface, where the two scripts' numbers give the best fit
      const low = await lowest(page, { x: 640, y: 320, width: 220, height: 280 });
      await page.keyboard.press("b");
      await page.mouse.move(low.x - 24, low.y - 34);
      await page.mouse.down();
      await page.mouse.move(low.x + 24, low.y + 10, { steps: 6 });
      await page.mouse.up();
      await page.waitForTimeout(600);
      await page.keyboard.press("t");
      await page.mouse.click(low.x + 34, low.y + 6);
      const text = editor.locator("input").last();
      await text.fill("The best fit is here");
      await text.press("Enter");
      await editor.getByRole("button", { name: /^Select/ }).click();
      // a click beside the marks, so none of them shows its handle
      await page.mouse.click(300, 650);
      await page.mouse.move(1430, 890);
      await page.waitForTimeout(1000);
      await page.evaluate(() => document.activeElement?.blur?.());
    },
  },

  // a figure saved by its script, and the button beside the figure that does the same
  "julix/save": {
    ...response,
    setup: ({ folder }) => fs.appendFileSync(path.join(folder, "fit.jl"), 'save("step-response.svg", fig)\n'),
    async run(page, context) {
      await run(page, "surface.jl");
      await run(page, "residual.jl");
      await run(page, "fit.jl");
      await workspaceTab(page, "Figures");
      await panel(page, "files").getByText("step-response.svg", { exact: true }).waitFor({ timeout: 60_000 });
      const button = panel(page, "figure").getByRole("button", { name: /Save the figure/ });
      await button.hover();
      await page.waitForTimeout(1500);
      const b = await button.boundingBox();
      await context.h.pointer(page, b.x + b.width / 2, b.y + b.height / 2);
      await context.frame();
    },
  },

  // the same script with its model written as a function block, so the debugger has lines to stop on inside it
  "julix/debug": {
    app: "julix",
    project: "tank-level-debug",
    folder: "tank-level",
    async run(page, context) {
      await open(page, "tank-level.jl");
      await panels(page, { l: true, f: true, b: false, r: false });
      await page.locator(".cm-content").getByText("return", { exact: true }).first().click();
      await page.keyboard.press("F9");
      await page.keyboard.press("Control+F5");
      let paused = false;
      for (let i = 0; i < 180 && !paused; i++) {
        await page.waitForTimeout(1000);
        paused = (await page.evaluate(async () => (await fetch("/api/debug")).json())).paused;
      }
      if (!paused) throw new Error("the debugger did not stop");
      await page.waitForTimeout(2000);
      const watch = page.getByPlaceholder("Add an expression");
      await watch.fill("K * τ");
      await watch.press("Enter");
      await page.waitForTimeout(2500);
      await watch.blur();
      // the notch of the run opens under the pointer, with Continue and the steps
      await panel(page, "run-notch").hover();
      await page.waitForTimeout(800);
      const bar = await panel(page, "run-notch").boundingBox();
      await page.mouse.move(bar.x + bar.width - 60, bar.y + bar.height / 2);
      await page.waitForTimeout(800);
      await context.frame();
    },
  },

};
