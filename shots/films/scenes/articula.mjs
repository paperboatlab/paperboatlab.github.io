// Articula on the Hummingbird model: a first-order block is dragged from the library into the wind's way and wired,
// given its time constant, and the model is simulated. The craft lifts off in the 3D view, its curves are read off the
// plot, and the model is exported as a station.
import fs from "node:fs";
import path from "node:path";

const handle = (page, node, id) => page.locator(`.react-flow__handle[data-nodeid="${node}"][data-handleid="${id}"]`);

// the playback's time, set as a drag of its slider would: the 3D view draws by the computer's clock, not the film's
const at = (page, seconds) => page.getByLabel("Time", { exact: true }).evaluate((e, v) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, v);
  e.dispatchEvent(new Event("input", { bubbles: true }));
}, seconds.toFixed(3));

export default {
  app: "articula",
  project: "Hummingbird",
  page: [1440, 810],
  out: [1056, 594],
  max_kb: 1000,
  accent: "#3459ad",

  // the wind left loose, and further left, so that there is room for a block on its way to the craft
  setup({ folder }) {
    const file = path.join(folder, "Hummingbird.mo");
    let text = fs.readFileSync(file, "utf8");
    const wire = /^\s*connect\(wind,\s*craft\.gust\)[^;]*;\n/m;
    const place = /(Input wind\(.*)transformation\(extent=\{\{10,100\},\{50,140\}\}\)/;
    if (!wire.test(text) || !place.test(text)) throw new Error("Hummingbird.mo no longer has the wind where it was");
    fs.writeFileSync(file, text.replace(wire, "").replace(place, "$1transformation(extent={{-50,100},{-10,140}})"));
  },

  async prepare(page, { folder }) {
    const model = () => page.locator('[data-help="articula.panel.files"]').getByText("Hummingbird", { exact: true })
      .locator("visible=true").first();
    if (!(await page.locator(".react-flow__node").count())) await model().dblclick();
    await page.locator(".notch-peek").waitFor();
    await page.waitForTimeout(4000);
    // the folder's own model computes values for its icons, which Articula asks about once
    const allow = page.getByRole("button", { name: "Allow" });
    if (await allow.count()) await allow.click();
    await page.waitForTimeout(2000);
    // what the figure shows of a run: the current of one motor, the lift, the force of the ground and the height
    const hub = fs.readFileSync(path.join(folder, ".paperboat", "hub.toml"), "utf8").match(/^id = "(.+)"/m)[1];
    await page.evaluate(([key, picks]) => {
      localStorage.setItem(key, JSON.stringify([{ name: "Plot 1", kind: "time", picks }]));
      localStorage.setItem("articula.panels", JSON.stringify({ l: false, r: false }));
    }, [`articula.plots:${hub}:Hummingbird.mo`, ["iq[1]", "lift", "normal", "craft.state.position[2]"]]);
    await page.reload();
    await page.locator(".react-flow__node").first().waitFor({ timeout: 120_000 });
    await page.waitForTimeout(5000);
    if (await allow.count()) await allow.click();
    // the motors just above the craft's weight, a light wind, a second and a half
    const set = async (name, value) => {
      const input = page.getByRole("textbox", { name, exact: true });
      await input.fill(value);
      await input.press("Tab");
      await page.waitForTimeout(300);
    };
    for (const n of [1, 2, 3, 4]) await set(`motor${n}`, "482");
    await set("wind", "0.1");
    await page.locator(".notch-peek").hover();
    await page.waitForTimeout(800);
    await set("Stop time", "1.5");
    await page.getByText("Library", { exact: true }).first().click();
    await page.getByLabel("Search components").fill("FirstOrder");
    await page.waitForTimeout(1500);
    // while the wind is loose, the tab at the diagram's foot says "1 error" in red: the film leaves that tab out
    // until the model is whole, as it leaves out notifications
    await page.addStyleTag({ content: '.notch:has(> .notch-peek[aria-expanded="false"] .notch-key.danger)' +
      "{visibility:hidden}" });
    await page.mouse.click(620, 640);
    await page.mouse.move(520, 620);
  },

  async play(page, film) {
    film.pointer = [520, 620];
    await film.hold(0.1);

    // the block, from the library to where the wind passes, seen closely
    const close = [464, 196, 560, 315];
    const thumb = page.locator(".library-card .thumb").first();
    await film.move(thumb, { sec: 0.35 });
    const carried = await film.carry(thumb);
    await film.press();
    carried();
    await film.move([760, 262], { sec: 0.8, cam: close });
    await film.release();
    await film.rest();

    // wind to the block, the block to the craft
    const wire = async (from, to, sec) => {
      await film.move(handle(page, ...from), { sec: 0.22 });
      await film.press();
      await film.move(handle(page, ...to), { sec, bend: 0 });
      await film.release(0.1);
      await film.rest({ quiet: 300 });
    };
    await wire(["wind", "wind"], ["F1", "u"], 0.3);
    await wire(["F1", "y"], ["craft", "gust"], 0.45);
    await film.hold(0.15);

    // its time constant
    await film.move(page.locator('.react-flow__node[data-id="F1"]'), { sec: 0.25 });
    await film.dblclick();
    await film.rest();
    await film.zoom([254, 143, 932, 524], 0.3);
    await film.move(page.locator('input[aria-label="T"]'), { sec: 0.25 });
    await film.click();
    await film.type("0.15", 0.07);
    await film.move(page.getByRole("button", { name: "OK", exact: true }), { sec: 0.35 });
    await film.click();
    await film.rest();
    await film.zoom(null, 0.3);

    // simulated, from the run bar
    await film.move(page.locator(".notch-peek"), { sec: 0.3 });
    await film.play(0.15);
    await film.move(page.locator('.notch-full button[aria-label="Simulate"]'), { sec: 0.2 });
    await film.click();
    await film.play(0.1);
    await page.waitForFunction(() => document.querySelector('section.panel.figure [title^="Simulated in"]'), null,
      { timeout: 600_000, polling: 500 });
    await film.rest();
    await film.hold(0.6);

    // the flight: the 3D view up close, the camera taken a little round while the craft climbs off its pad
    await film.move(page.getByRole("tab", { name: "3D" }).or(page.getByText("3D", { exact: true })).first(), { sec: 0.35 });
    await film.click();
    await page.getByRole("button", { name: "Pause" }).evaluate((b) => b.click());
    await at(page, 0);
    await page.waitForTimeout(3000);
    await film.rest({ quiet: 300 });
    const view = [54, 290, 546, 307];
    await film.move([430, 560], { sec: 0.2 });
    const from = film.cam;
    for (let i = 1; i <= 15; i++) {
      await page.mouse.wheel(0, -54);
      film.cam = from.map((v, k) => v + (view[k] - v) * (i / 15) ** 2 * (3 - 2 * (i / 15)));
      await film.frame();
    }
    await film.press();
    const n = 54; // the run's second and a half, slowed to 1.8 s
    for (let i = 1; i <= n; i++) {
      await at(page, (1.5 * i) / n);
      await film.move([430 - 70 * (i / n), 560], { sec: 1 / 30, bend: 0 });
    }
    await film.release();

    // beside the plot again, where the curves are read
    // the pointer passes unheard over the plot's left part, where the readout would be cut at the edge
    await film.move([892, 560], { sec: 0.45, cam: [0, 0, 1440, 810], bend: 0, unheard: true });
    await film.move([944, 430], { sec: 0.65, bend: 0 });

    // the model as a station
    await film.move(page.locator(".notch-peek"), { sec: 0.3 });
    await film.play(0.15);
    await film.move(page.locator('.notch-full button[aria-label^="More: Export"]'), { sec: 0.2 });
    await film.click();
    await film.play(0.1);
    await film.move(page.getByText("Export station…").last(), { dx: 0.2, sec: 0.25 });
    await film.click();
    await page.locator(".dialog").waitFor();
    await film.rest();
    await film.hold(0.2);
    await film.move(page.locator(".dialog").getByRole("button", { name: "Export station" }), { sec: 0.35 });
    await film.click();
    await film.play(0.35);
    // the station is built while the film stands still, and the window is left as it was
    await page.locator(".dialog").waitFor({ state: "detached", timeout: 600_000 });
    film.pointer = null;
    await page.mouse.move(4, 800);
    await page.waitForTimeout(2000);
    await film.rest();
    await film.hold(0.1);
  },
};
