// The pictures of Simplicial: the Hummingbird hub's figure-eight flight. setup is the Station in mid-flight, flow and
// board the run of tracking.psf, solver its run settings, julix a gain taken from a Julix session on the same folder.
// pantograph is one of Paperboat's C++ examples and toolkit (the tab Python and Julia) its palletizer in Python, each with
// its station running.
import fs from "node:fs";
import path from "node:path";

const flow = (folder) => "?open=" + encodeURIComponent(path.join(folder, "tracking.psf"));

// which side panels are folded away, as the page remembers it: here the Variables card
async function foldVariables(page) {
  await page.evaluate(() => localStorage.setItem("simplicial.hidden", JSON.stringify({ navigator: ["r"], commander: [], lookout: ["fl", "r"] })));
  await page.reload();
}

async function loaded(page) {
  await page.locator(".react-flow__node").nth(3).waitFor({ state: "attached", timeout: 120_000 });
  await page.waitForTimeout(6000);
}

// the whole run, as fast as it goes
async function run(page) {
  await page.keyboard.press("Control+r");
  await page.getByText("19.0 s", { exact: false }).first().waitFor({ timeout: 180_000 });
  await page.waitForTimeout(2000);
}

async function ready(page, { fold = true } = {}) {
  if (fold) await foldVariables(page);
  await loaded(page);
  await run(page);
}

// the run controls open while the pointer is on the notch at the bottom
async function controls(page) {
  const { width, height } = page.viewportSize();
  await page.mouse.move(width / 2, height - 28);
  await page.waitForTimeout(1200);
}

function edit(folder, change) {
  const file = path.join(folder, "tracking.psf");
  const d = JSON.parse(fs.readFileSync(file, "utf8"));
  change(d);
  fs.writeFileSync(file, JSON.stringify(d, null, 2) + "\n");
}

// the Board of the flow, on two tabs: what the airframe does, and what the motors do
function board(folder) {
  const card = (tab) => (block, at, span) => ({ block, size: "large", at, span, tab });
  const flight = card("Flight"), motors = card("Motors");
  edit(folder, (d) => {
    d.board = { columns: 6, tabs: ["Flight", "Motors"], instruments: [
      flight("track", [0, 0], [4, 5]), flight("errorXY", [4, 0], [2, 3]), flight("pose", [4, 3], [2, 2]),
      motors("shafts", [0, 0], [4, 3]), motors("current", [4, 0], [2, 3]), motors("lift", [0, 3], [2, 2]),
      motors("normal", [2, 3], [2, 2]), motors("blades", [4, 3], [2, 2]),
    ] };
  });
}

// gains.jl run in Julix, whose session stays; and in the copy of the flow a Gain that takes kp from it
async function gains({ h, folder }) {
  edit(folder, (d) => {
    d.flow.nodes.push({ id: "correction", type: "gain", pos: [250, 170], params: { k: { var: "kp" } } },
      { id: "push", type: "graph", pos: [420, 170], params: {} });
    d.flow.edges.push({ from: ["distance", "y"], to: ["correction", "u"] }, { from: ["correction", "y"], to: ["push", "in"] });
  });
  const url = h.openApp("julix", folder);
  const b = await h.browser();
  try {
    const page = await b.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(url);
    const files = page.locator('[data-help="julix.panel.files"]');
    await files.getByText("julia", { exact: true }).click({ timeout: 120_000 });
    await files.getByText("gains.jl", { exact: true }).click();
    await page.locator(".cm-content").waitFor();
    await page.waitForTimeout(2000);
    await page.keyboard.press("F5");
    for (let i = 0; ; i++) {
      await page.waitForTimeout(1000);
      const r = await page.evaluate(async () => (await fetch("/api/runs")).json());
      const runs = Array.isArray(r) ? r : r.runs;
      if (runs.length && runs.every((x) => x.state === "done")) break;
      if (i > 300 || runs.some((x) => /failed|error/.test(x.state))) throw new Error("gains.jl did not run");
    }
  } finally {
    await b.close();
  }
}

const base = { app: "simplicial", project: "Hummingbird", query: flow };

// an example's C++ station on its port; its module is built once, in the build image
function example(project, folder, port) {
  return {
    app: "simplicial", project, folder,
    query: () => `?station=ws://localhost:${port}`,
    async setup({ h, folder }) {
      // a C++ station is compiled once; a Python one runs as it is
      if (!fs.existsSync(path.join(folder, "station.py")) && !fs.existsSync(path.join(folder, "build-wasm", "station.wasm")))
        h.paperboat("module", "build", folder);
      return h.station(folder, port);
    },
  };
}

// how fast the run goes, chosen in its settings
async function speed(page, choice) {
  await controls(page);
  await page.locator('[aria-label^="Run settings"], [title^="Run settings"]').first().click();
  await page.waitForTimeout(1500);
  await page.locator("[aria-label=Speed]").last().click();   // the one in the settings, not the replay's
  await page.getByText(choice, { exact: true }).last().click();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(800);
}

// the time of the run, as the notch at the bottom says it
const reached = (page, seconds) => page.waitForFunction((s) => [...document.querySelectorAll("body *")].some((e) =>
  /^\d+\.\d\s*s$/.test(e.textContent.trim()) && e.getBoundingClientRect().top > innerHeight - 60
  && parseFloat(e.textContent) >= s), seconds, { timeout: 60_000, polling: 50 });

export default {
  "simplicial/setup": {
    ...base,
    size: [1600, 900],
    async run(page) {
      await ready(page);
      await page.keyboard.press("Alt+1");
      await page.waitForTimeout(8000);
      await controls(page);
      // the hover before the figure eight starts: the aircraft above its pad
      const slider = await page.locator('[role=slider][aria-label^="Replay position"]').boundingBox();
      await page.mouse.click(slider.x + slider.width * 2.9 / 19, slider.y + slider.height / 2);
      await page.waitForTimeout(1500);
      // closer, a wheel notch at a time: events of the mouse would be run together while the view still draws
      await page.locator('[data-help="simplicial.panel.station"] canvas').first().evaluate(async (c) => {
        const r = c.getBoundingClientRect();
        for (let i = 0; i < 26; i++) {
          c.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: -120, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
          await new Promise((ok) => setTimeout(ok, 200));
        }
      });
      // the controls close again once the pointer and the focus have left them
      await page.mouse.move(300, 200);
      await page.evaluate(() => document.activeElement?.blur?.());
      await page.waitForTimeout(3000);
    },
  },
  "simplicial/flow": {
    ...base,
    async run(page) {
      await ready(page);
      await page.keyboard.press("Alt+2");
      await page.waitForTimeout(3000);
      await page.locator('[aria-label="Fit to view"], [title="Fit to view"]').first().click();
      await page.waitForTimeout(1000);
      await page.locator('[aria-label="Zoom out"], [title="Zoom out"]').first().click();
      await page.waitForTimeout(2000);
    },
  },
  "simplicial/board": {
    ...base,
    async setup({ folder }) { board(folder); },
    async run(page) {
      await ready(page);
      await page.keyboard.press("Alt+3");
      await page.waitForTimeout(4000);
    },
  },
  "simplicial/solver": {
    ...base,
    async run(page) {
      await ready(page);
      await page.keyboard.press("Alt+2");
      await page.waitForTimeout(3000);
      await controls(page);
      await page.locator('[aria-label^="Run settings"], [title^="Run settings"]').first().click();
      await page.waitForTimeout(1500);
      await page.locator("[aria-label=Solver]").first().click();
      await page.getByText("CVODE", { exact: true }).waitFor();
      await page.waitForTimeout(800);
    },
  },
  "simplicial/pantograph": {
    ...example("10-train-pantograph-cpp", "Pantograph", 51310),
    async run(page) {
      await foldVariables(page);
      await loaded(page);
      await page.keyboard.press("Control+r");
      await page.getByText("30.0 s", { exact: false }).first().waitFor({ timeout: 180_000 });
      await page.keyboard.press("Alt+1");
      await page.waitForTimeout(8000);
      await page.locator('[data-help="simplicial.panel.station"] canvas').first().evaluate(async (c) => {
        const r = c.getBoundingClientRect();
        for (let i = 0; i < 5; i++) {
          c.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: -120, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
          await new Promise((ok) => setTimeout(ok, 200));
        }
      });
      await page.waitForTimeout(3000);
    },
  },
  "simplicial/toolkit": {
    ...example("06-robot-pick-place-python", "Palletizer", 51306),
    async run(page) {
      await page.locator(".react-flow__node").first().waitFor({ state: "attached", timeout: 120_000 });
      await page.waitForTimeout(6000);
      await page.getByText("Lookout", { exact: true }).click();
      await page.waitForTimeout(3000);
      const grip = await page.locator('[aria-label="Station width"]').boundingBox();
      await page.mouse.move(grip.x + grip.width / 2, 500);
      await page.mouse.down();
      await page.mouse.move(660, 500, { steps: 8 });
      await page.mouse.up();
      await page.locator('[data-help="simplicial.panel.station"] canvas').first().evaluate(async (c) => {
        const r = c.getBoundingClientRect();
        for (let i = 0; i < 3; i++) {
          c.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: -120, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
          await new Promise((ok) => setTimeout(ok, 200));
        }
      });
      // paced to the clock, so that the picture is of the run itself; as fast as it goes, it is over at once
      await speed(page, "0.5×");
      // the pointer away and the focus off the run controls, or they stay open
      await page.mouse.move(1438, 2);
      await page.evaluate(() => document.activeElement?.blur?.());
      await page.waitForTimeout(1500);
      await page.keyboard.press("Control+r");
      await reached(page, 1.5);
      // the first joint's rate jumps where its angle wraps, and flattens the other two
      const chip = await page.getByText("arm-1.dt1").first().boundingBox();
      await page.mouse.click(chip.x - 12, chip.y + chip.height / 2);
      await page.mouse.move(1438, 2);
      await page.evaluate(() => document.activeElement?.blur?.());
      // the second part on its way to the pallet in front; the picture itself is taken about half a second of the run later
      await reached(page, 4.6);
    },
  },
  "simplicial/julix": {
    ...base,
    setup: gains,
    async run(page, context) {
      await loaded(page);
      await page.getByText("From Julix").waitFor({ timeout: 120_000 });
      await run(page);
      await page.mouse.move(380, 330);
      for (let i = 0; i < 3; i++) { await page.mouse.wheel(0, -120); await page.waitForTimeout(200); }
      // the canvas pulled to the right, so that the block on the left is whole
      await page.mouse.move(400, 800);
      await page.mouse.down();
      await page.mouse.move(470, 800, { steps: 5 });
      await page.mouse.up();
      await page.waitForTimeout(1500);
      await page.locator(".react-flow__node[data-id=correction]").dblclick();
      await page.waitForTimeout(1500);
      // the value typed as a reader would: the field offers the variables of the session
      await page.locator("input[aria-label=k]").click();
      await page.keyboard.press("Control+a");
      await page.keyboard.type("k");
      await page.waitForTimeout(1200);
      await page.keyboard.press("ArrowDown");
      await page.waitForTimeout(800);
      await context.frame();
    },
  },
};
