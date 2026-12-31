// Julix on the Hummingbird project: the peak marker is filled in and the script run, its figure is dragged onto the
// Board beside two others, and the surface of the tracking error is turned, up close.
import fs from "node:fs";
import path from "node:path";

const panel = (page, name) => page.locator(`[data-help="julix.panel.${name}"]`);
const tab = (page, name) => page.getByRole("tab").filter({ hasText: name });

async function finished(page) {
  for (let i = 0; i < 300; i++) {
    await page.waitForTimeout(500);
    const r = await page.evaluate(async () => (await fetch("/api/runs")).json());
    const runs = Array.isArray(r) ? r : r.runs;
    if (runs.length && runs.every((x) => /done|failed|error/.test(x.state))) {
      if (runs.some((x) => /failed|error/.test(x.state))) throw new Error("a run failed");
      return;
    }
  }
  throw new Error("the run did not end");
}

// where the cursor goes to write between the empty brackets
const brackets = (page) => page.locator(".cm-line").filter({ hasText: "scatter!" }).evaluate((line) => {
  const walk = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
  let text = "", node;
  const nodes = [];
  while ((node = walk.nextNode())) { nodes.push([node, text.length]); text += node.data; }
  const at = text.indexOf("[]") + 1;
  const [inside, from] = nodes.filter((n) => n[1] <= at).pop();
  const range = document.createRange();
  range.setStart(inside, at - from);
  range.setEnd(inside, at - from);
  const box = range.getBoundingClientRect();
  return [box.x, box.y + box.height / 2];
});

const card = (id, script, at, span) =>
  `\n[[card]]\nid = "${id}"\nkind = "figure"\nscript = "julia/${script}"\nfigure = 1\nsize = "XL"\nat = [${at}]\nspan = [${span}]\n`;

export default {
  app: "julix",
  project: "Hummingbird",
  page: [1440, 810],
  out: [1056, 594],
  max_kb: 1000,
  accent: "#7145bf",

  setup({ folder, here }) {
    for (const file of ["trajectory.jl", "analyze.jl"])
      fs.copyFileSync(path.join(here, "hummingbird", file), path.join(folder, "julia", file));
    const boards = path.join(folder, ".paperboat", "julix", "boards");
    fs.mkdirSync(boards, { recursive: true });
    fs.writeFileSync(path.join(boards, "board-1.toml"), 'name = "Flight review"\ncolumns = 6\n' +
      card("c1", "trajectory.jl", "0, 0", "2, 3") + card("c2", "surface.jl", "2, 0", "4, 5"));
  },

  async prepare(page) {
    const files = panel(page, "files");
    await files.getByText("julia", { exact: true }).click();
    for (const file of ["surface.jl", "trajectory.jl", "analyze.jl"]) {
      await files.getByText(file, { exact: true }).dblclick();
      await page.waitForTimeout(700);
    }
    // Files folded away
    await page.evaluate(() => localStorage.setItem("julix.panels", JSON.stringify({ l: true, f: false, b: false, r: false })));
    await page.reload();
    await page.locator(".cm-content").waitFor();
    await page.waitForTimeout(2000);
    for (const file of ["surface.jl", "trajectory.jl"]) {
      await tab(page, file).click();
      await page.waitForTimeout(600);
      await page.keyboard.press("F5");
      await page.waitForTimeout(1000);
      await finished(page);
    }
    await tab(page, "analyze.jl").click();
    await tab(page, "Figures").click();
    await page.mouse.move(760, 640);
  },

  async play(page, film) {
    film.pointer = [760, 640];
    await film.hold(0.35);

    // the marker's height
    await film.move(await brackets(page));
    await film.click();
    await film.type("peak", 0.12);
    await film.hold(0.15);

    // Run, from the notch
    const notch = page.locator('[data-help="julix.panel.run-notch"]:visible').first();
    await film.move(notch.locator(".notch-peek"), { dx: 0.3 });
    await film.play(0.25);
    await film.move(notch.locator('button[title^="Run analyze.jl"]'), { sec: 0.35 });
    await film.click();
    await film.play(0.25);
    await finished(page);
    await film.rest();
    await film.hold(0.8);

    // its figure onto the Board
    const row = panel(page, "workspace").getByText("analyze.jl · JulixPlot");
    await film.move(row, { dx: 0.15 });
    await film.hold(0.15);
    const carried = await film.carry(row.locator("xpath=ancestor::*[.//img or .//canvas][1]"));
    await film.press();
    carried();
    await film.move([1000, 330], { sec: 0.45 });
    await film.move([250, 620], { sec: 0.7 });
    await film.hold(0.3);
    await film.release(0.2);
    await film.rest();
    await film.hold(0.2);
    await film.move(page.getByRole("button", { name: "Board", exact: true }), { sec: 0.6 });
    await film.click();
    await film.play(0.15);
    await film.rest();
    await film.hold(0.6);

    // the surface, turned, up close; taken hold of beside it, so that no value of it is read out where the hand rests.
    // The close-up is the whole card's plot and the drag goes sideways only: the surface keeps its height, so it and
    // every number of its axes stay in the frame.
    const close = [512, 212, 857, 482], grip = [1210, 300];
    await film.move(grip, { sec: 0.5 });
    // one notch of the wheel outwards, so that its numbers stay on the card however it is turned
    await page.mouse.wheel(0, 100);
    await film.play(0.15);
    await film.press();
    await film.move([grip[0] - 40, grip[1]], { sec: 1.0, cam: close, bend: 0 });
    await film.move([grip[0] + 36, grip[1]], { sec: 1.15, bend: 0 });
    await film.move(grip, { sec: 0.7, bend: 0 });
    await film.release();
    // the pointer away, and with it the value it was reading off the surface
    film.pointer = null;
    await page.mouse.move(4, 800);
    await page.waitForTimeout(2500);
    await film.rest({ quiet: 300 });
    await film.hold(0.35);
  },
};
