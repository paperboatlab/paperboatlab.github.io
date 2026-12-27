// explore.mjs <app> <project> [port]: keeps one app and one page open, and runs the JavaScript posted to it (the body of
// an async function of `page` and `h`), for finding out what a scene has to do. POST /quit ends it.
import http from "node:http";
import fs from "node:fs";
import * as h from "./lib.mjs";

const [app, project, port = "32190"] = process.argv.slice(2);
h.reset();
const folder = project && project !== "-" ? h.place(project) : null;
const url = h.openApp(app, folder);
const b = await h.browser();
const context = await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, colorScheme: "light", reducedMotion: "reduce" });
const page = await context.newPage();
const logs = [];
page.on("console", (m) => logs.push(m.text()));
await page.goto(url);
const state = { b, context, page, folder, url, logs };

const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", async () => {
    if (req.url === "/quit") {
      res.end("bye\n");
      await b.close();
      h.paperboat("session", "stop", "--all");
      server.close();
      process.exit(0);
    }
    try {
      const fn = new (async () => {}).constructor("page", "h", "state", body);
      const out = await fn(state.page, h, state);
      if (req.url !== "/quiet") await state.page.screenshot({ path: "/tmp/site-explore.png" });
      res.end((out === undefined ? "ok" : typeof out === "string" ? out : JSON.stringify(out, null, 1)) + "\n");
    } catch (e) {
      res.end("ERROR " + e.message.slice(0, 1500) + "\n");
    }
  });
});
server.listen(Number(port), "127.0.0.1", () => console.log("ready", url, folder));
