// Malachite on the Hummingbird hub: the pictures of the graph, the files, the equations, the mixer and the chain.
import { sleep } from "../lib.mjs";

/** The flight report's note on flight control, open and at rest. */
export async function flightControl(page) {
  await page.getByText("report", { exact: true }).first().click();
  await page.getByText("02 Flight control.md", { exact: true }).click();
  await page.locator(".edit.blocks .flowcard").waitFor({ timeout: 60_000 });
  await sleep(4);
}

/** How far the note has to scroll for heading `n` (0 is the first ##) to stand at the top of the page. */
export const headingAt = (page, n) => page.evaluate((n) => {
  const s = document.querySelector(".edit.blocks"), h = s.querySelectorAll("h2")[n];
  return s.scrollTop + h.getBoundingClientRect().y - s.getBoundingClientRect().y - 20;
}, n);

export const scrollNote = (page, top) => page.evaluate((top) => { document.querySelector(".edit.blocks").scrollTop = top; }, top);

const scene = (run, more = {}) => ({ app: "malachite", project: "Hummingbird", run, ...more });

export default {
  "malachite/hub": scene(async (page) => {
    await page.getByText("index.md", { exact: true }).first().click();
    await sleep(6);
  }),

  "malachite/graph": scene(async (page) => {
    await page.keyboard.press("Alt+3");
    await sleep(8); // the graph settles
  }),

  "malachite/equations": scene(async (page) => {
    await flightControl(page);
    await scrollNote(page, await headingAt(page, 0));
    await sleep(2);
  }),

  "malachite/mixer": scene(async (page) => {
    await flightControl(page);
    await scrollNote(page, await headingAt(page, 1));
    await sleep(3);
  }),

  // from the diagram, past the equation and the code that works out the gains, to the mixer
  "malachite/chain": scene(async (page, t) => {
    await flightControl(page);
    const code = await headingAt(page, 0), mixer = await headingAt(page, 1);
    let at = 0;
    const glide = async (to, steps) => {
      const from = at;
      for (let i = 1; i <= steps; i++) {
        const x = i / steps, eased = x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2;
        await scrollNote(page, from + (to - from) * eased);
        await sleep(0.05);
        if (i < steps) await t.frame(80);
      }
      at = to;
    };
    await t.frame(1500);
    await glide(code, 16);
    await sleep(0.5);
    await t.frame(1700);
    await glide(mixer, 16);
    await sleep(1);
    await t.frame(2000);
  }, { moving: true }),
};
