# The pictures of the app pages and the download page

The scripts that take `pages/<app>/*.webp` and `pages/download/*.webp` again, from the released apps, light and dark.
`build.py` doesn't publish this folder.

## Where they run

In a test copy of Paperboat (`docs-next-env`, see its `ENV.md`), never on your own: the home is `/home/mei` and nothing
opens on the screen. The copy needs:

- the released Paperboat, Malachite, Julix, Articula and Simplicial, and their runtimes;
- the package `julixplot` (Julix brings it);
- the projects, in `../site-pages/projects` next to `docs-next-env` (or `SITE_PROJECTS`). They are too large for the
  repository; `SOURCES.md` there says where each came from. The scripts of the step-response project are in `response/`.

## Taking them

```sh
. <docs-next-env>/copies/<name>/env.sh
shots/take.sh                                   # all of them, into pages/
shots/take.sh julix/board articula/3d           # only these
shots/take.sh julix/board --theme dark --out /tmp/try
```

Each picture starts from a fresh copy of its project and a fresh app. Lines marked `untidy:` name what a reader
shouldn't see (a toast, a banner, an offered update, a focus ring); look at the picture before you keep it. Two are
expected: the text field of `simplicial/julix`, which is being typed in, and the Launcher's **Update index** button. So
are Articula's `badge 1` (the runtime that is running), the group names on its library cards and the focus ring of the
editor in `malachite/syntax`.

A take stops every session of the copy, so run one at a time. A full round is a long step: start it in parts, through the
shared build queue if the computer has one.

## Files

| File | What it does |
| --- | --- |
| `take.sh`, `take.mjs` | takes the named pictures, once per theme |
| `lib.mjs` | the copy of the project, the app, the browser, the Launcher, the pointer of a moving picture |
| `encode.py` | frames to a `.webp`, at 1440 × 900 (or the picture's own size) |
| `scenes/*.mjs` | one entry per picture: its project, what to set up and what to do in the window |
| `explore.mjs` | keeps one app open and runs the JavaScript posted to it, to find out what a new scene has to do |

A new window design usually breaks a scene at a selector or a key. `explore.mjs` shows the window after each step:

```sh
SITE_SCRIPT=explore.mjs shots/take.sh simplicial Hummingbird 32190 &
curl http://127.0.0.1:32190/ --data-binary 'await page.keyboard.press("Alt+2")'   # then look at /tmp/site-explore.png
curl http://127.0.0.1:32190/quit
```
