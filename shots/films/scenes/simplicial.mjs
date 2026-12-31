// Simplicial on the Hummingbird project: from a small flow the drone's flow is opened, a step is added as a gust of
// wind, the flight is run, watched in the station and laid out on the Board, where the track draws the figure eight.
import fs from "node:fs";
import path from "node:path";

const open = (context, file) =>
  new URL("?open=" + encodeURIComponent(path.join(context.folder, file)), context.url).href;

// the replay's line, set as a press on it would: the views draw by the computer's clock, not the film's
const seek = (page, t) => page.locator('[role=slider][aria-label^="Replay position"]').evaluate((e, t) => {
  const r = e.getBoundingClientRect();
  const props = e[Object.keys(e).find((k) => k.startsWith("__reactProps"))];
  props.onPointerDown({ currentTarget: { setPointerCapture() {} }, pointerId: 1, clientX: r.left + (t / 19) * r.width });
}, t);

const nodes = (page) => page.locator(".react-flow__node");

export default {
  app: "simplicial",
  project: "Hummingbird",
  page: [1440, 810],
  out: [1056, 594],
  max_kb: 1000,
  accent: "#b3522f",
  query: (folder) => "?open=" + encodeURIComponent(path.join(folder, "sine.psf")),

  setup({ folder }) {
    const file = path.join(folder, "tracking.psf");
    const flow = JSON.parse(fs.readFileSync(file, "utf8"));
    // the gust is added on camera
    const without = flow.flow.nodes.filter((n) => n.id !== "wind");
    if (without.length === flow.flow.nodes.length) throw new Error("tracking.psf no longer has its wind block");
    flow.flow.nodes = without;
    flow.flow.edges = flow.flow.edges.filter((e) => e.from[0] !== "wind");
    // the Board as it opens, with one difference: the track shows x and y, so that X–Y draws the path alone
    const card = (block, at, size = "normal", more) => ({ block, size, at, tab: "Main", ...more });
    flow.board = { columns: 6, tabs: ["Main"], instruments: [
      card("pose", [0, 0]), card("blades", [2, 0]), card("errorXY", [0, 1]), card("lift", [2, 1]),
      card("normal", [0, 2]), card("current", [2, 2]),
      card("track", [4, 0], "large", { settings: { hidden: ["a.z", "b.xr", "b.yr", "b.zr"] } }),
      card("shafts", [4, 2], "large"),
    ] };
    fs.writeFileSync(file, JSON.stringify(flow, null, 2) + "\n");
    // the small flow the window starts with
    fs.writeFileSync(path.join(folder, "sine.psf"), JSON.stringify({ ...flow, board: undefined, flow: { flow: "signal",
      nodes: [{ id: "sine", type: "sine", pos: [0, 0], params: {} }, { id: "scope", type: "graph", pos: [220, 0], params: {} }],
      edges: [{ from: ["sine", "y"], to: ["scope", "in"] }] } }, null, 2) + "\n");
  },

  async prepare(page, context) {
    await nodes(page).first().waitFor({ timeout: 180_000 });
    await page.evaluate(() => localStorage.setItem("simplicial.hidden",
      JSON.stringify({ navigator: ["r"], commander: [], lookout: ["fl", "r"] })));
    await page.goto(open(context, "sine.psf"));
    await nodes(page).first().waitFor({ timeout: 180_000 });
    await page.waitForTimeout(5000);
    await page.getByRole("button", { name: "Files" }).click();
    await page.getByText("tracking.psf", { exact: true }).waitFor();
    await page.mouse.move(520, 620);
  },

  async play(page, film) {
    film.pointer = [520, 620];
    await film.hold(0.3);

    // the drone's flow
    await film.move(page.getByText("tracking.psf", { exact: true }), { dx: 0.3, sec: 0.36 });
    await film.click();
    await nodes(page).nth(8).waitFor();
    await film.rest();
    await film.hold(0.25);

    // a step for the wind, found from the canvas itself, wired and given its values
    const close = [484, 306, 896, 504];
    await film.move([900, 590], { sec: 0.44, cam: close });
    await film.dblclick();
    await film.play(0.15);
    await film.type("step", 0.08);
    await film.hold(0.2);
    await page.keyboard.press("Enter");
    await film.play(0.2);
    await film.rest({ quiet: 300 });
    const step = page.locator('.react-flow__node[data-id^="step"]');
    await film.move(step.locator('.react-flow__handle[data-handleid="y"]'), { sec: 0.24 });
    await film.press();
    await film.move(page.locator('.react-flow__handle[data-nodeid="hummingbird-1"][data-handleid="wind"]'), { sec: 0.4 });
    await film.release(0.15);
    await film.rest({ quiet: 300 });
    await film.move(step, { sec: 0.24 });
    await film.dblclick();
    await film.play(0.15);
    for (const [name, value] of [["at", "6"], ["value", "0.1"]]) {
      await film.move(page.locator(`input[aria-label="${name}"]`), { dx: 0.8, sec: 0.2 });
      await film.click();
      await page.keyboard.press("Control+a");
      await film.type(value, 0.09);
      await page.keyboard.press("Enter");
      await film.play(0.1);
    }
    await film.move([560, 560], { sec: 0.24 });
    await film.click();
    await film.rest({ quiet: 300 });

    // run
    await film.move([727, 784], { sec: 0.4, cam: [0, 0, 1440, 810] });
    await film.play(0.2);
    const run = page.locator('.notch button[aria-label="Run"]').last();
    await film.move(run, { sec: 0.24 });
    await film.click();
    await film.play(0.25);
    await page.waitForFunction(() => document.querySelector('[role=slider][aria-label^="Replay position"]')
      ?.getAttribute("aria-valuetext") === "19.0 of 19.0 s", null, { timeout: 300_000, polling: 500 });
    await film.rest();
    await film.hold(0.2);

    // the flight in the station, up close, the view taken slowly round while the drone flies its figure eight
    await film.move([27, 184], { sec: 0.44 });
    await film.click();
    await seek(page, 0);
    await page.waitForTimeout(3000);
    await film.rest({ quiet: 300 });
    const view = [406, 252, 656, 369];
    await film.move([1000, 590], { sec: 0.4, cam: view });
    await film.press();
    const n = 90;
    for (let i = 1; i <= n; i++) {
      await seek(page, (19 * i) / n);
      await film.move([1000 - 80 * (i / n), 590], { sec: 1 / 30, bend: 0 });
    }
    await film.release();

    // the Board: a tab for the flight, a heading that reads the error, and three instruments moved over
    await film.move([27, 668], { sec: 0.44, cam: [0, 0, 1440, 810] });
    await film.click();
    await film.rest();
    await film.move(page.getByRole("button", { name: "Arrange" }).filter({ visible: true }).last(), { sec: 0.36 });
    await film.click();
    await film.play(0.15);
    await film.move(page.getByRole("button", { name: "Tab", exact: true }), { sec: 0.28 });
    await film.click();
    await film.rest({ quiet: 300 });
    await film.move([1052, 133], { sec: 0.24 });
    await film.click();
    await page.keyboard.press("Control+a");
    await film.type("Flight", 0.06);
    await page.keyboard.press("Enter");
    await film.play(0.15);
    await film.move(page.getByRole("button", { name: "Label", exact: true }), { sec: 0.28 });
    await film.click();
    await film.rest({ quiet: 300 });
    await film.move([105, 271], { sec: 0.28 });
    await film.dblclick();
    await page.keyboard.press("Control+a");
    await film.type("Wind response · XY error {errorXY}", 0.04);
    await page.keyboard.press("Enter");
    await film.play(0.2);
    await film.rest({ quiet: 300 });
    await film.hold(0.25);

    await film.move(page.getByRole("tab", { name: "Main" }), { sec: 0.32 });
    await film.click();
    await film.rest({ quiet: 300 });
    for (const from of [[975, 183], [140, 345], [140, 217]]) {
      await film.move(from, { sec: 0.24 });
      await film.press();
      await film.move([700, 160], { sec: 0.2 });
      await film.move(page.getByText("to Flight", { exact: true }), { sec: 0.2 });
      await film.release(0.1);
      await film.rest({ quiet: 300 });
    }
    await film.move(page.getByRole("tab", { name: "Flight" }), { sec: 0.32 });
    await film.click();
    await film.rest({ quiet: 300 });
    await film.hold(0.2);
    await film.move([911, 189], { sec: 0.28 });
    await film.click();
    await film.rest({ quiet: 300 });
    await film.move(page.getByRole("button", { name: "Done" }), { sec: 0.32 });
    await film.click();
    await film.rest();
    await film.hold(0.3);

    // the track as X–Y, drawn again as the run plays
    await film.move(page.getByRole("figure", { name: "Scope track" }).getByText("X–Y", { exact: true }), { sec: 0.4 });
    await film.click();
    await film.rest({ quiet: 300 });
    // from a part of the figure already flown, so that the axes start wide enough to read
    await seek(page, 5.5);
    await film.move([1010, 600], { sec: 0.28 });
    for (let i = 1; i <= 66; i++) {
      await seek(page, 5.5 + (13.5 * i) / 66);
      await film.frame();
    }
    await film.hold(0.35);
  },
};
