// Three people in one shared hub: the one who watches, with Mei and Tomas. A note, a script and a flow are changed by
// all of them at once, and a Board is laid out twice. The hub is made here, and shared to this computer only: the share
// server listens on 127.0.0.1, and the three are three browsers of its own.
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";

const HUB = "h_5e7d1c9a4b2f8a60";
const FOLDER = path.join(process.env.HOME, "Pendulum Lab");
const SIZE = [1200, 720];
const ease = (t) => t * t * t * (t * (6 * t - 15) + 10);

const NOTE = `# The pendulum

We measured ten swings at a time.

## First observations

A longer string makes the pendulum swing more slowly.

The period is two seconds.

## Next experiment

Keep the length fixed and change the angle.
`;

const SCRIPT = `## Pendulum motion
# A small swing about the vertical

length_m = 1.0
gravity = 9.81
angle = 0.12

## Angle and velocity
using JulixPlot
omega = sqrt(gravity / length_m)
t = range(0, 6; length = 320)
swing = angle .* exp.(-0.2 .* t)
for (name, values) in [("Angle", swing .* cos.(omega .* t)), ("Velocity", -omega .* swing .* sin.(omega .* t))]
    fig = Figure()
    ax = Axis(fig[1, 1]; title = name, xlabel = "Time (s)")
    lines!(ax, t, values)
    display(fig)
end
`;

const node = (id, type, x, y, params = {}) => ({ id, type, pos: [x, y], params });
const wire = (from, to, port) => ({ from: [from, "y"], to: [to, port] });
const FLOW = {
  paperboat: 1,
  station: { name: "scratchpad" },
  run: { duration: 6.25, dt: 0.01, speed: 0 },
  flow: { flow: "signal",
    nodes: [node("wave", "sine", 0, 0, { amplitude: 1, frequency: 1 }), node("gain", "gain", 230, 0, { k: 2 }),
      node("graph", "graph", 460, 0), node("display", "display", 460, 170)],
    edges: [wire("wave", "gain", "u"), wire("gain", "graph", "in"), wire("gain", "display", "in")] },
  board: { columns: 6, tabs: ["Main"], instruments: [
    { block: "graph", at: [0, 0], size: "xlarge", tab: "Main" },
    { block: "display", at: [4, 2], size: "compact", tab: "Main" }] },
};

const freePort = () => new Promise((ok) => {
  const s = net.createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
});

function write(file, text) {
  fs.mkdirSync(path.dirname(path.join(FOLDER, file)), { recursive: true });
  fs.writeFileSync(path.join(FOLDER, file), text);
}

function makeHub() {
  const settings = path.join(FOLDER, ".paperboat", "hub.toml");
  if (fs.existsSync(FOLDER)) {
    if (!fs.existsSync(settings) || !fs.readFileSync(settings, "utf8").includes(HUB))
      throw new Error(`${FOLDER} exists and was not made here`);
    fs.rmSync(FOLDER, { recursive: true, force: true });
  }
  write(".paperboat/hub.toml", `id = "${HUB}"\nname = "Pendulum Lab"\nschema = 3\nauthor = "Ana"\n` +
    'created = "2026-12-18T09:00:00.000Z"\n');
  write("Field notes.md", NOTE);
  write("swing.jl", SCRIPT);
  write("Oscillator.psf", JSON.stringify(FLOW, null, 2) + "\n");
  write(".paperboat/julix/boards/motion.toml", 'name = "Motion"\ncolumns = 6\n' + [1, 2].map((n) =>
    `\n[[card]]\nid = "c${n}"\nkind = "figure"\nscript = "swing.jl"\nfigure = ${n}\nsize = "L"\n` +
    `at = [${n === 1 ? "0, 0" : "3, 2"}]\nspan = [${n === 1 ? "3, 2" : "2, 2"}]\n`).join(""));
}

// ---- what somebody does, a frame at a time: each `yield` is one frame of the film, for all of them at once

async function together(film, ...people) {
  let busy = people;
  while (busy.length) {
    const still = [];
    for (const one of busy) if (!(await one.next()).done) still.push(one);
    busy = still;
    await film.page.waitForTimeout(60); // what the others did arrives
    await film.frame();
  }
}

async function* wait(sec) {
  for (let i = Math.round(sec * 30); i > 0; i--) yield;
}

async function* move(film, who, to, sec = 0.5) {
  const from = who.at, n = Math.max(1, Math.round(sec * 30));
  for (let i = 1; i <= n; i++) {
    const t = ease(i / n);
    who.at = [from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t];
    await who.page.mouse.move(...who.at);
    if (who.page === film.page) film.pointer = who.at;
    yield;
  }
}

async function* click(who) {
  await who.page.mouse.down();
  yield;
  yield;
  await who.page.mouse.up();
  yield;
}

async function* type(who, text, each = 2) {
  for (const key of text) {
    await who.page.keyboard.type(key);
    for (let i = 0; i < each; i++) yield;
  }
}

/** To the end of a line, and there its last `n` characters marked. */
async function* atEnd(film, who, to, n = 0) {
  yield* move(film, who, to, 0.6);
  yield* click(who);
  await who.page.keyboard.press("End");
  yield;
  if (!n) return;
  await who.page.keyboard.down("Shift");
  for (let i = 0; i < n; i++) {
    await who.page.keyboard.press("ArrowLeft");
    yield;
  }
  await who.page.keyboard.up("Shift");
  yield* wait(0.2);
}

// where the text of a line ends, a little past it
const endOf = (who, line, words) => who.page.locator(line).filter({ hasText: words }).first().evaluate((e) => {
  const r = document.createRange();
  r.selectNodeContents(e);
  const b = r.getBoundingClientRect();
  return [b.right - 1, b.y + b.height / 2];
});

const middle = async (who, locator, dx = 0.5, dy = 0.5) => {
  await locator.waitFor({ state: "visible" });
  const b = await locator.boundingBox();
  return [b.x + b.width * dx, b.y + b.height * dy];
};

/** Everybody to the same app and file, outside the film. */
async function all(context, app, file, ready) {
  for (const who of context.people) {
    await who.page.goto(`${context.url}${app}/?open=${encodeURIComponent(file)}${app === "malachite" ? "&mode=blocks" : ""}`);
    await who.page.locator(ready).first().waitFor({ timeout: 180_000 });
    await who.page.evaluate(() => document.fonts.ready.then(() => {}));
  }
}

async function park(film, context, places) {
  for (const [i, who] of context.people.entries()) {
    who.at = places[i];
    await who.page.mouse.move(...who.at);
  }
  film.pointer = context.people[0].at;
  await film.rest();
}

export default {
  page: SIZE,
  out: SIZE,
  max_kb: 5200,
  accent: "#3459ad",

  async setup(context) {
    makeHub();
    const port = await freePort();
    const share = path.resolve(execFileSync("sh", ["-c", "readlink -f \"$(command -v paperboat)\""],
      { encoding: "utf8" }).trim(), "../../share/paperboat/share/main.mjs");
    // running code is on for the Board's figures: the guests are the two browsers below
    const server = spawn(process.execPath, [share, FOLDER, "--run-code"],
      { stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, PAPERBOAT_SHARE_PORT: String(port) } });
    let said = "";
    const gone = new Promise((ok) => server.once("exit", ok));
    await new Promise((ok, no) => {
      const late = setTimeout(() => no(new Error(`the share did not start: ${said}`)), 120_000);
      server.stdout.on("data", (d) => {
        said += d;
        if (/Developer code .+\n/.test(said)) { clearTimeout(late); ok(); }
      });
      server.once("exit", () => no(new Error(`the share ended: ${said}`)));
    });
    context.url = said.match(/Shared hub (\S+)/)[1];
    const code = said.match(/Developer code (.+)/)[1].trim();
    context.code = code.startsWith("in ") ? fs.readFileSync(code.slice(3), "utf8").trim() : code;
    return async () => {
      server.kill("SIGTERM");
      await gone;
    };
  },

  async prepare(page, context) {
    const others = async () => (await page.context().browser().newContext({ viewport: { width: SIZE[0], height: SIZE[1] },
      reducedMotion: "no-preference" })).newPage();
    context.people = [{ page }, { page: await others() }, { page: await others() }];
    for (const [i, name] of ["Ana", "Mei", "Tomas"].entries()) {
      const p = context.people[i].page;
      await p.goto(context.url + "malachite/");
      await p.locator("input[name=code]").fill(context.code);
      await p.locator("input[name=name]").fill(name);
      await p.locator("input[name=name]").press("Enter");
      await p.locator("header").first().waitFor({ timeout: 180_000 });
    }
    await all(context, "malachite", "Field notes.md", ".pm-doc p");
    await page.getByRole("button", { name: "Hide Links", exact: true }).click();
    // the film begins at rest: no cursor of the one filmed stands in the note yet
    await page.evaluate(() => document.activeElement?.blur());
    await page.waitForTimeout(1500);
  },

  async play(page, film, context) {
    const [ana, mei, tomas] = context.people;

    // a note: three people write in it at once
    await park(film, context, [[760, 560], [820, 250], [420, 520]]);
    const line = ".pm-doc p";
    const ends = [await endOf(mei, line, "We measured"), await endOf(ana, line, "The period is"),
      await endOf(tomas, line, "Keep the length")];
    await film.hold(0.5);
    await together(film,
      (async function* () { yield* atEnd(film, mei, ends[0]); yield* type(mei, " We ran three trials."); })(),
      (async function* () { yield* wait(0.6); yield* atEnd(film, ana, ends[1]); yield* type(ana, " The model agrees."); })(),
      (async function* () { yield* wait(1.2); yield* atEnd(film, tomas, ends[2]); yield* type(tomas, " Start at 8°."); })(),
    );
    await film.play(0.8);

    // the script: three constants changed at once
    await page.emulateMedia({ colorScheme: "dark" });
    await all(context, "julix", "swing.jl", ".cm-content");
    await page.getByRole("button", { name: "Hide REPL", exact: true }).click();
    await page.waitForTimeout(1500);
    await park(film, context, [[760, 560], [640, 420], [520, 300]]);
    const code = ".cm-line";
    const at = [await endOf(mei, code, "angle ="), await endOf(ana, code, "length_m ="), await endOf(tomas, code, "gravity =")];
    await film.hold(0.4);
    await together(film,
      (async function* () { yield* atEnd(film, mei, at[0], 4); yield* type(mei, "0.08", 5); })(),
      (async function* () { yield* wait(0.5); yield* atEnd(film, ana, at[1], 3); yield* type(ana, "1.25", 5); })(),
      (async function* () { yield* wait(1); yield* atEnd(film, tomas, at[2], 4); yield* type(tomas, "3.71", 5); })(),
    );
    await film.play(0.8);

    // its figures on the Board, and the second one laid beside the first at the same size
    await ana.page.keyboard.press("F5");
    for (const who of context.people) await who.page.keyboard.press("Alt+b");
    await page.getByRole("button", { name: "Arrange" }).waitFor();
    await page.getByText("No figures from").first().waitFor({ state: "detached", timeout: 400_000 });
    await park(film, context, [[760, 560], [300, 560], [900, 600]]);
    await film.hold(0.6);
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, page.getByRole("button", { name: "Arrange" })), 0.6);
      yield* click(ana);
    })());
    await film.rest();
    const faces = page.getByRole("button", { name: "People" });
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, faces), 0.6);
      yield* click(ana);
      yield* wait(1.2);
      yield* click(ana);
    })());
    const cards = page.locator("[data-card]");
    const first = await cards.nth(0).boundingBox(), second = await cards.nth(1).boundingBox();
    await together(film, (async function* () {
      yield* move(film, ana, [second.x + second.width / 2, second.y + 14], 0.6);
      await page.mouse.down();
      yield* move(film, ana, [first.x + first.width + 10 + second.width / 2, first.y + 14], 0.8);
      await page.mouse.up();
      yield* wait(0.4);
    })());
    await film.rest();
    const moved = await cards.nth(1).boundingBox();
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, cards.nth(1).locator('[title^="Drag to resize"]')), 0.5);
      await page.mouse.down();
      yield* move(film, ana, [moved.x + first.width + 1, moved.y + first.height + 1], 0.6);
      await page.mouse.up();
      yield* wait(0.4);
      yield* move(film, ana, await middle(ana, page.getByRole("button", { name: "Done" })), 0.5);
      yield* click(ana);
    })());
    await film.rest();
    await film.hold(1);

    // the flow: Mei picks one block and Tomas another, while a third is moved
    await page.emulateMedia({ colorScheme: "light" });
    await all(context, "simplicial", "Oscillator.psf", ".react-flow__node");
    await page.waitForTimeout(4000);
    const block = (who, id) => who.page.locator(`.react-flow__node[data-id="${id}"]`);
    await park(film, context, [[570, 600], [260, 560], [620, 540]]);
    const sine = await middle(mei, block(mei, "wave")), graph = await middle(tomas, block(tomas, "graph"));
    const gain = await middle(ana, block(ana, "gain"));
    await film.hold(0.4);
    await together(film,
      (async function* () {
        yield* move(film, mei, sine, 0.6); yield* click(mei);
        yield* wait(3.4); yield* move(film, mei, [260, 560], 0.5); yield* click(mei);
      })(),
      (async function* () {
        yield* wait(0.3); yield* move(film, tomas, graph, 0.6); yield* click(tomas);
        yield* wait(3); yield* move(film, tomas, [620, 540], 0.5); yield* click(tomas);
      })(),
      (async function* () {
        yield* wait(1); yield* move(film, ana, gain, 0.5); await page.mouse.down();
        yield* move(film, ana, [gain[0], gain[1] + 130], 0.8); yield* wait(0.3);
        yield* move(film, ana, gain, 0.8); await page.mouse.up();
        yield* move(film, ana, [570, 600], 0.5); yield* click(ana);
      })(),
    );
    await film.play(0.5);

    // and the Board of the flow, running: the display laid beside the graph at the same size
    await page.keyboard.press("Control+r");
    await page.waitForTimeout(4000);
    for (const who of context.people) await who.page.keyboard.press("Alt+3");
    await page.getByRole("button", { name: "Arrange" }).last().waitFor();
    await park(film, context, [[570, 600], [300, 620], [800, 560]]);
    await film.hold(0.6);
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, page.getByRole("button", { name: "Arrange" }).last()), 0.6);
      yield* click(ana);
    })());
    await film.rest();
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, faces), 0.6);
      yield* click(ana);
      yield* wait(1.2);
      yield* click(ana);
    })());
    const figures = page.getByRole("figure");
    const big = await figures.nth(0).boundingBox(), small = await figures.nth(1).boundingBox();
    await together(film, (async function* () {
      yield* move(film, ana, [small.x + small.width / 2, small.y + small.height / 2], 0.6);
      await page.mouse.down();
      yield* move(film, ana, [big.x + big.width + 20 + small.width / 2, big.y + small.height / 2], 0.8);
      await page.mouse.up();
      yield* wait(0.5);
    })());
    await film.rest();
    await together(film, (async function* () {
      yield* move(film, ana, await middle(ana, page.getByLabel("Size of display").getByText("XL", { exact: true })), 0.5);
      yield* click(ana);
      yield* wait(0.5);
      yield* move(film, ana, await middle(ana, page.getByRole("button", { name: "Done" })), 0.6);
      yield* click(ana);
    })());
    await film.rest();
    await film.hold(1);
  },
};
