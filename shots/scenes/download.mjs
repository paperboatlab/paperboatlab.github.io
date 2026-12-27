// The pictures of the download page, taken from the Launcher: its four app cards, with Articula not installed, and the
// julixplot package (installed in the copy beforehand: paperboat package add julixplot).
import fs from "node:fs";
import path from "node:path";

const VERSIONS = { paperboat: "0.18.0", malachite: "0.19.1", julix: "0.13.0", articula: "0.13.0", simplicial: "0.16.0" };

// a list of releases the Launcher reads instead of GitHub's: these versions and no later one, whatever is out today
function releases(h) {
  const api = path.join(h.HOME, "pretend", "github");
  fs.rmSync(api, { recursive: true, force: true });
  for (const [repo, v] of Object.entries(VERSIONS)) {
    const dir = path.join(api, "repos", "paperboatlab", repo);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, "releases"), JSON.stringify([{ tag_name: `v${v}`,
      html_url: `https://github.com/paperboatlab/${repo}/releases/tag/v${v}`,
      assets: [{ name: `${repo}-${v}.tar.gz`, browser_download_url: "file:///nothing", size: 1 }] }]));
  }
  fs.rmSync(path.join(process.env.PAPERBOAT_HOME, "cache", "releases"), { recursive: true, force: true });
  process.env.PAPERBOAT_GITHUB_API = `file://${api}`;
  return () => { delete process.env.PAPERBOAT_GITHUB_API; };
}

// Articula set aside for one picture, so that its card offers Install; put back afterwards
function without(app) {
  const apps = path.join(process.env.PAPERBOAT_HOME, "apps"), aside = path.join(process.env.PAPERBOAT_HOME, "aside");
  const move = (from, to) => {
    for (const name of [app, `${app}.toml`])
      if (fs.existsSync(path.join(from, name))) fs.renameSync(path.join(from, name), path.join(to, name));
  };
  fs.mkdirSync(aside, { recursive: true });
  move(apps, aside);
  return () => move(aside, apps);
}

export default {
  "download/launcher-apps": {
    app: "launcher",
    async setup({ h }) {
      const done = releases(h), back = without("articula");
      return () => { back(); done(); };
    },
    async run(page) {
      await page.locator(".app-articula").getByText("Install", { exact: true }).waitFor({ timeout: 60_000 });
      await page.waitForTimeout(5000);
    },
  },
  "download/launcher-packages": {
    app: "launcher",
    async setup({ h }) { return releases(h); },
    async run(page) {
      await page.locator(".app-julix").waitFor({ timeout: 60_000 });
      await page.waitForTimeout(3000);
      await page.keyboard.press("Alt+3");
      const packages = page.locator('[data-help="launcher.page.packages"]');
      await packages.getByText("julixplot", { exact: true }).first().click();
      await packages.getByText("Examples", { exact: true }).waitFor();
      await page.waitForTimeout(3000);
    },
  },
};
