// Malachite on the Hummingbird project: a note about the second flight is finished. An arrow and a name go on its
// picture, then a model, a diagram, a script, an equation and a few lines of Julia; a task is ticked; the flight notes
// are seen as a board, a list and a graph, and the hub leaves as a website.
import fs from "node:fs";
import path from "node:path";

// where the pointer waits while a page scrolls: the note's right margin
const ASIDE = [1090, 520];
// the folder the website is written to, in the copy's own home
const SITE = "/home/mei/site";
const STAGES = { "01": ["trajectory", "Design"], "02": ["control", "Design"], "03": ["motors", "Simulation"],
  "04": ["tracking", "Analysis"], "05": ["wind", "Analysis"], "06": ["rebuild", "Simulation"] };
const EQUATION = "\\Delta x = \\frac{F}{m k_p} = \\frac{0.10}{0.50 \\times 16} = 12.50\\,\\mathrm{mm}";
const ease = (t) => t * t * t * (t * (6 * t - 15) + 10);

// the graph is painted, and lays itself out differently each time: where it writes a note's name is noted down
const watchName = (name) => {
  const write = CanvasRenderingContext2D.prototype.fillText;
  CanvasRenderingContext2D.prototype.fillText = function (text, x, y, ...rest) {
    if (text === name) {
      const p = this.getTransform().transformPoint({ x, y }), r = this.canvas.getBoundingClientRect();
      window.__named = [r.x + (p.x * r.width) / this.canvas.width, r.y + (p.y * r.height) / this.canvas.height];
    }
    return write.call(this, text, x, y, ...rest);
  };
};

/** The note (or a page) scrolled by hand, as the pointer's wheel would: until `to` stands at `at`, or by `to` pixels.
 *  The pointer goes to `aside` meanwhile. */
async function scroll(page, film, to, { at, sec = 0.6, aside } = {}) {
  const by = typeof to === "number" ? to : (await to.first().boundingBox()).y - at;
  if (Math.abs(by) < 4) return;
  const from = await page.evaluate(() => {
    const scrolls = (e) => e.scrollHeight > e.clientHeight + 10 && /auto|scroll/.test(getComputedStyle(e).overflowY);
    const covers = (e) => { const r = e.getBoundingClientRect(); return r.left < 720 && r.right > 720; };
    window.__scrolled = [...document.querySelectorAll("*")].filter((e) => scrolls(e) && covers(e))
      .sort((a, b) => b.clientHeight - a.clientHeight)[0] ?? document.scrollingElement;
    return window.__scrolled.scrollTop;
  });
  const n = Math.round(sec * 30), [x, y] = film.pointer;
  for (let i = 1; i <= n; i++) {
    if (aside) {
      film.pointer = [x + (aside[0] - x) * ease(i / n), y + (aside[1] - y) * ease(i / n)];
      await page.mouse.move(...film.pointer);
    }
    await page.evaluate((y) => { window.__scrolled.scrollTop = y; }, from + by * ease(i / n));
    await film.frame();
  }
  await film.rest({ quiet: 300 });
}

/** A new line under the paragraph that says `words`, and there the slash menu's `command`. The paragraph is brought
 *  high first: the menu then opens below the line, whole. */
async function slash(page, film, words, command, sec) {
  await scroll(page, film, page.getByText(words), { at: 220, sec, aside: ASIDE });
  const b = await page.getByText(words).first().boundingBox();
  await film.move([b.x + 300, b.y + b.height - 9], { sec: 0.3 });
  await film.click();
  await page.keyboard.press("End");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Enter");
  await film.type(command, 0.04);
  await film.rest({ quiet: 300 });
  await page.keyboard.press("Enter");
  await film.play(0.15);
  await film.rest({ quiet: 300 });
}

async function pick(page, film, name) {
  await film.type(name, 0.034);
  await film.rest({ quiet: 300 });
  await film.hold(0.15);
  await page.keyboard.press("Enter");
  await film.play(0.15);
  await film.rest();
}

// a long line typed two keys a frame
async function quickly(page, film, text) {
  for (let i = 0; i < text.length; i += 2) {
    await page.keyboard.type(text.slice(i, i + 2));
    await film.frame();
  }
}

async function press(film, target, sec = 0.3) {
  await film.move(target, { sec });
  await film.click();
}

export default {
  app: "malachite",
  project: "Hummingbird",
  page: [1440, 810],
  out: [1056, 594],
  max_kb: 2300,
  accent: "#2f8f6b",

  setup({ folder, here }) {
    fs.copyFileSync(path.join(here, "hummingbird", "Crosswind.md"), path.join(folder, "Crosswind.md"));
    const report = path.join(folder, "report");
    for (const file of fs.readdirSync(report).filter((f) => f.endsWith(".md"))) {
      const [tag, stage] = STAGES[file.slice(0, 2)] ?? [];
      if (!tag) throw new Error(`no stage for the note ${file}`);
      const note = path.join(report, file);
      fs.writeFileSync(note, `---\ntags: [flight, ${tag}]\nstage: ${stage}\n---\n\n${fs.readFileSync(note, "utf8")}`);
    }
    const views = path.join(folder, ".paperboat", "views");
    fs.mkdirSync(views, { recursive: true });
    fs.writeFileSync(path.join(views, "flight.toml"), 'name = "Flight review"\nshow = "board"\ngroup = "stage"\n' +
      'columns = "Design, Simulation, Analysis"\n\n[filter]\ntags = "flight"\n');
    fs.rmSync(SITE, { recursive: true, force: true });
  },

  async prepare(page) {
    const file = page.getByText("Crosswind.md", { exact: true }).first();
    await file.waitFor({ timeout: 180_000 });
    await page.waitForTimeout(3000);
    await file.click();
    await page.getByRole("heading", { name: "The second crossing" }).or(page.getByText("The second crossing")).first()
      .waitFor();
    await page.mouse.move(1090, 740);
    await page.waitForTimeout(3000);
  },

  async play(page, film) {
    film.pointer = [1090, 740];
    await film.hold(0.25);

    // the picture: an arrow to a motor, and its name
    await film.move([900, 420], { sec: 0.3 });
    await film.rest({ quiet: 300 });
    await press(film, [1009, 354], 0.28);
    const editor = page.getByRole("dialog");
    await editor.getByRole("button", { name: /^Arrow/ }).waitFor();
    await film.rest();
    await press(film, editor.getByRole("button", { name: /^Arrow/ }));
    await film.move([932, 634], { sec: 0.32 });
    await film.press();
    await film.move([836, 584], { sec: 0.32, bend: 0 });
    await film.release(0.1);
    await press(film, editor.getByRole("button", { name: /^Text/ }), 0.28);
    await press(film, [940, 640], 0.28);
    await film.rest({ quiet: 300 });
    const label = editor.locator("input").last();
    await press(film, label, 0.28);
    await page.keyboard.press("Control+a");
    await film.type("Motor 1", 0.07);
    await page.keyboard.press("Enter");
    await film.play(0.15);
    await film.rest({ quiet: 300 });
    await film.hold(0.15);
    await press(film, editor.getByRole("button", { name: "Save", exact: true }));
    await editor.waitFor({ state: "detached" });
    await film.rest();
    await film.hold(0.25);

    // the model, as a card
    await slash(page, film, "turn speed commands", "/file", 0.6);
    await pick(page, film, "Hummingbird.mo");
    await film.hold(0.3);

    // the diagram of the loop: one box moved, its arrows with it
    await scroll(page, film, page.getByText("The controller and its feedback paths"), { at: 640, sec: 0.6, aside: ASIDE });
    await press(film, page.getByRole("button", { name: "Edit", exact: true }).last());
    const done = page.getByRole("button", { name: /^Done/ });
    await done.waitFor();
    await film.rest();
    const d = await done.boundingBox();
    const box = [d.x + d.width / 2 - 54, d.y + d.height / 2 + 199];
    await film.move(box, { sec: 0.3 });
    await film.press();
    await film.move([box[0] + 40, box[1] - 40], { sec: 0.4, bend: 0 });
    await film.release(0.2);
    await film.hold(0.1);
    await press(film, done);
    await film.rest();

    // the script and its surface
    await slash(page, film, "throughout the turn", "/file", 0.5);
    await pick(page, film, "surface.jl");
    await press(film, page.getByRole("button", { name: "Run", exact: true }).last());
    const stop = page.getByRole("button", { name: "Stop", exact: true });
    await stop.waitFor();
    await film.play(0.2);
    await stop.waitFor({ state: "detached", timeout: 180_000 });
    await film.rest();
    await scroll(page, film, page.getByText("julia/surface.jl", { exact: true }), { at: 175, sec: 0.45, aside: ASIDE });
    // turned a little to each side and back, and only sideways: further round, an axis label would slide under the
    // card's buttons (the wheel scrolls the note here, so the plot can't be made smaller). Taken hold of beside the
    // surface, so that letting go picks no point of it
    const grip = [940, 320];
    await film.move(grip, { sec: 0.3 });
    await film.press();
    await film.move([grip[0] - 26, grip[1]], { sec: 0.7, bend: 0 });
    await film.move([grip[0] + 11, grip[1]], { sec: 0.8, bend: 0 });
    await film.move(grip, { sec: 0.5, bend: 0 });
    // letting go of a turned surface also counts as a click on the card, which asks for another file: closed unseen
    film.down = false;
    await page.mouse.up();
    await page.keyboard.press("Escape");
    await page.evaluate(() => document.activeElement?.blur());
    await film.play(0.1);
    await film.rest({ quiet: 300 });
    await film.hold(0.15);

    // what the offset should be
    await slash(page, film, "the expected shift is", "/equ", 0.5);
    await quickly(page, film, EQUATION);
    await film.rest({ quiet: 300 });
    await film.hold(0.5);

    // and what it is
    await slash(page, film, "The two crossings are", "/julia", 0.5);
    await quickly(page, film, 'include("julia/wind.jl")');
    await film.rest({ quiet: 300 });
    const run = page.getByRole("button", { name: "Run", exact: true }).last();
    const low = (await run.boundingBox()).y - 620;
    if (low > 0) await scroll(page, film, low + 60, { sec: 0.3 });
    await press(film, run, 0.3);
    await film.play(0.15);
    await page.getByText("Eastward shift at 9 s").waitFor({ timeout: 120_000 });
    await film.rest();
    await scroll(page, film, page.getByText("Eastward shift at 9 s"), { at: 245, sec: 0.45, aside: ASIDE });
    // what came out, up close: from the line over the numbers to the line under the plot
    const out9 = await page.getByText("Eastward shift at 9 s").boundingBox();
    await film.zoom([310, out9.y - 74, 820, 461.25], 0.5);
    await film.hold(0.6);
    await film.zoom(null, 0.4);

    // the task that was left
    await scroll(page, film, -(await page.evaluate(() => window.__scrolled.scrollTop)) + 420, { sec: 0.6 });
    const task = await page.getByText("Check the offset at 9 s").first().boundingBox();
    await press(film, [388, task.y + task.height / 2], 0.35);
    await film.play(0.2);
    await film.rest({ quiet: 300 });
    await film.hold(0.2);

    // the flight notes: board, list, graph
    await press(film, [26, 133], 0.4);
    await film.rest();
    await film.move([700, 500], { sec: 0.3 });
    await film.rest({ quiet: 300 });
    await film.hold(0.35);
    await press(film, page.getByText("List", { exact: true }), 0.35);
    await film.rest({ quiet: 300 });
    await film.hold(0.3);
    await page.evaluate(watchName, "The second crossing");
    await press(film, [26, 181], 0.4);
    await film.rest();
    await film.move(page.getByRole("button", { name: "Whole hub" }), { sec: 0.4 });
    await film.hold(0.1);
    await film.click();
    await film.rest();
    await film.hold(0.45);
    // its dot sits just above its name
    const [x, y] = await page.evaluate(() => window.__named);
    await press(film, [x, y - 22], 0.4);
    await page.getByText("A steady push from the west").first().waitFor();
    await film.rest();
    await film.hold(0.15);

    // and the whole hub as a website
    await page.keyboard.press("Control+k");
    await film.play(0.2);
    await film.rest({ quiet: 300 });
    await film.type("export", 0.07);
    await film.rest({ quiet: 300 });
    await press(film, page.getByText("Export hub as a site", { exact: false }).first());
    await film.rest();
    await film.type(SITE, 0.035);
    await film.rest({ quiet: 300 });
    await press(film, page.getByRole("button", { name: "Choose", exact: true }), 0.3);
    await page.getByRole("button", { name: "Choose", exact: true }).waitFor({ state: "detached" });
    const out = path.join(SITE, "Crosswind.html");
    for (let i = 0; !fs.existsSync(out); i++) {
      if (i > 120) throw new Error("the hub was not exported");
      await page.waitForTimeout(500);
    }
    await page.waitForTimeout(2000);
    await page.goto("file://" + out);
    await page.evaluate(() => document.fonts.ready.then(() => {}));
    await film.rest();
    await film.hold(0.45);
    await scroll(page, film, 420, { sec: 0.8 });
    await film.hold(0.3);
  },
};
