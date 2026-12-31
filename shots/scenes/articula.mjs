// The pictures of Articula: library, diagram, simulate and resimulate from the DC motor in MotorLab; 3d, export and linear
// from Hummingbird.
import fs from "node:fs";
import path from "node:path";

// the model asks for 20 output steps, which draw its curves as straight pieces: the copy asks for more
function smooth({ folder }) {
  const file = path.join(folder, "DCMotor.mo");
  const text = fs.readFileSync(file, "utf8");
  if (!text.includes("Interval = 0.1)")) throw new Error("DCMotor.mo no longer has the interval to change");
  fs.writeFileSync(file, text.replace("Interval = 0.1)", "Interval = 0.005)"));
}

const figure = (page) => page.locator("section.panel.figure");

async function open(page, model) {
  await page.locator('[data-help="articula.panel.files"]').getByText(model, { exact: true }).locator("visible=true").first().dblclick();
  await page.locator(".notch-peek").waitFor();
  await page.waitForTimeout(8000);
}

// the diagram as large as the room it has now
async function fit(page) {
  await page.locator('button[aria-label^="Fit"], button[title^="Fit"]').first().click();
  await page.waitForTimeout(800);
}

/** The run that was just asked for has its figure. */
async function ran(page, n) {
  await page.waitForFunction((n) => {
    const f = document.querySelector("section.panel.figure");
    return f && new RegExp(`Run ${n}`).test(f.textContent) && f.querySelector('[title^="Simulated in"]');
  }, n, { timeout: 600000, polling: 500 });
  await page.waitForTimeout(3000);
}

// the two curves the text speaks of: the current the motor draws and the speed it reaches, chosen in the list of variables
async function speedAndCurrent(page, search = "w") {
  for (const other of ["emf.phi", "emf.tau"]) await figure(page).getByRole("button", { name: `Take ${other} out` }).click();
  await figure(page).getByRole("button", { name: "Add variable" }).click();
  await page.keyboard.type(search);
  await page.waitForTimeout(600);
  await page.locator(".popover, [role=dialog]").last().locator('input[type="checkbox"]').last().check();
  await page.waitForTimeout(1000);
}

const motor = { app: "articula", project: "MotorLab", setup: smooth };

// how wide the orange ring of the landing pad is drawn, in the view's part of the window
async function padWidth(page) {
  const png = await page.screenshot({ clip: { x: 60, y: 320, width: 640, height: 520 }, scale: "css" });
  return page.evaluate(async (data) => {
    const img = new Image();
    img.src = "data:image/png;base64," + data;
    await img.decode();
    const c = new OffscreenCanvas(img.width, img.height).getContext("2d");
    c.drawImage(img, 0, 0);
    const d = c.getImageData(0, 0, img.width, img.height).data;
    let low = Infinity, high = -Infinity;
    for (let i = 0; i < d.length; i += 4)
      if (d[i] > 170 && d[i + 1] > 70 && d[i + 1] < 150 && d[i + 2] < 90) {
        const x = (i / 4) % img.width;
        low = Math.min(low, x);
        high = Math.max(high, x);
      }
    return high < low ? 0 : high - low;
  }, png.toString("base64"));
}

// Hummingbird's four motors held just above its weight in a light wind, for a second and a half: it lifts off its pad,
// and the plot shows the lift taking over from the force of the ground
async function fly(page) {
  await open(page, "Hummingbird");
  // the folder's own model computes values for its icons, which Articula asks about once
  const allow = page.getByRole("button", { name: "Allow" });
  if (await allow.count()) await allow.click();
  await page.waitForTimeout(3000);
  const set = async (name, value) => {
    const input = page.getByRole("textbox", { name, exact: true });
    await input.fill(value);
    await input.press("Enter");
    await page.waitForTimeout(300);
  };
  for (const n of [1, 2, 3, 4]) await set(`motor${n}`, "482");
  await set("wind", "0.1");
  await page.locator(".notch-peek").hover();
  await page.waitForTimeout(800);
  await set("Stop time", "1.5");
  await page.mouse.click(640, 250);
  await page.keyboard.press("Control+r");
  await ran(page, 1);
  // the status under the model says balanced, as on the other pictures, not that nothing has checked it
  if (await page.getByText("not checked", { exact: true }).count()) {
    await page.getByRole("button", { name: "Check", exact: true }).click();
    await page.getByText("balanced", { exact: true }).first().waitFor({ timeout: 300_000 });
    await page.evaluate(() => document.activeElement?.blur?.());
  }
  for (const v of ["iq[1]", "iq[2]", "iq[3]"]) await figure(page).getByRole("button", { name: `Take ${v} out` }).click();
  await figure(page).getByRole("button", { name: "Variables" }).click();
  const list = page.locator(".popover, [role=dialog]").last();
  for (const name of ["lift", "normal"]) {
    await list.locator("input").first().fill(name);
    await page.waitForTimeout(800);
    await list.locator('input[type="checkbox"]').first().check();
  }
  await page.keyboard.press("Escape");
  await page.waitForTimeout(500);
  await page.getByText("3D", { exact: true }).first().click();
  await page.waitForTimeout(8000);
  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Axes" }).click();
  // the view of the model given most of the width, and the camera brought close to the pad
  const split = await page.locator('[aria-label="Figure width"]').first().boundingBox();
  await page.mouse.move(split.x + split.width / 2, split.y + 300);
  await page.mouse.down();
  await page.mouse.move(720, split.y + 300, { steps: 6 });
  await page.mouse.up();
  await page.waitForTimeout(800);
  await page.mouse.move(385, 545);
  for (let i = 0; i < 32; i++) {
    await page.mouse.wheel(0, -120);
    await page.waitForTimeout(150);
  }
  // and closer until the pad is large in the view: a wheel step is not the same everywhere
  for (let i = 0; i < 24 && (await padWidth(page)) < 240; i++) {
    await page.mouse.wheel(0, -120);
    await page.waitForTimeout(400);
  }
  // the pad lowered in the view, so the climb has room above it
  await page.mouse.down({ button: "right" });
  await page.mouse.move(385, 625, { steps: 8 });
  await page.mouse.up({ button: "right" });
  await page.waitForTimeout(1000);
}

// the playback's slider, set as a drag of it would
async function at(page, seconds) {
  await page.getByLabel("Time", { exact: true }).evaluate((e, v) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, v);
    e.dispatchEvent(new Event("input", { bubbles: true }));
  }, String(seconds));
  await page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))));
}

async function exportDialog(page, kind) {
  await fly(page);
  await at(page, 1.5);
  await page.keyboard.press("Control+e");
  await page.locator(".dialog").waitFor();
  await page.locator(`button[data-kind="${kind}"]`).click();
  await page.waitForTimeout(2000);
}

const hummingbird = { app: "articula", project: "Hummingbird" };

export default {
  "articula/library": {
    app: "articula",
    project: "MotorLab",
    async run(page) {
      await open(page, "DCMotor");
      await page.getByText("Library", { exact: true }).first().click();
      await page.getByLabel("Search components").fill("spring damper");
      await page.waitForTimeout(2500);
      await fit(page);
    },
  },

  "articula/diagram": {
    app: "articula",
    project: "MotorLab",
    async run(page, context) {
      await open(page, "DCMotor");
      // Files folded away, it has one row: the canvas is wider and the open controls leave the drawing tools free
      await page.evaluate(() => localStorage.setItem("articula.panels", JSON.stringify({ l: true, r: false })));
      await page.reload();
      await page.getByText("balanced", { exact: true }).last().waitFor({ timeout: 120_000 });
      await page.waitForTimeout(6000);
      await fit(page);
      await page.evaluate(() => document.activeElement?.blur?.());
      // the run's notch opens under the pointer and counts the equations and the unknowns
      await page.getByText("balanced", { exact: true }).last().hover();
      await page.waitForTimeout(1500);
      await context.frame();
    },
  },

  "articula/simulate": {
    ...motor,
    async run(page, context) {
      await open(page, "DCMotor");
      await page.keyboard.press("Control+r");
      await ran(page, 1);
      await fit(page);
      // the narrower search keeps the list short enough for the run's card to show under it
      await speedAndCurrent(page, "speed");
      await page.mouse.move(520, 880);
      await page.waitForTimeout(800);
      await context.frame();
    },
  },

  // the load made heavier and simulated again, the first run ticked so that both show in one figure
  "articula/resimulate": {
    ...motor,
    async run(page) {
      await open(page, "DCMotor");
      await page.keyboard.press("Control+r");
      await ran(page, 1);
      await speedAndCurrent(page);
      await page.keyboard.press("Escape");
      const load = page.getByLabel("J_load", { exact: true });
      await load.fill("0.12");
      await load.press("Enter");
      await page.waitForTimeout(1500);
      await page.locator(".notch-peek").hover();
      await page.waitForTimeout(800);
      await page.locator('[aria-label="Re-simulate"]').click();
      await ran(page, 2);
      await page.locator('input[aria-label="Compare Run 1"]').evaluate((e) => e.click());
      await page.waitForTimeout(2500);
      await fit(page);
    },
  },

  // the flight played back from the pad, with the view turned a little on the way
  "articula/3d": {
    ...hummingbird,
    moving: true,
    async run(page, context) {
      await fly(page);
      await at(page, 0);
      await page.waitForTimeout(800);
      await context.frame(900);
      await page.mouse.move(480, 760);
      await page.mouse.down();
      for (let i = 1; i <= 36; i++) {
        await page.mouse.move(480 + i * 1.5, 760);
        await at(page, ((1.5 * i) / 36).toFixed(3));
        await context.frame(i < 36 ? 80 : 1200);
      }
      await page.mouse.up();
    },
  },

  "articula/export": {
    ...hummingbird,
    async run(page) {
      await exportDialog(page, "station");
    },
  },

  "articula/linear": {
    ...hummingbird,
    async run(page) {
      await exportDialog(page, "linear");
    },
  },
};
