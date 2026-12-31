# The recordings of the home page

The scripts that make `home/media/*.mp4` and their first pictures again, from the released apps, so that they can follow
a release. `build.py` doesn't publish this folder.

## Where they run

In a test copy of Paperboat, as the still pictures do (`../README.md`: what the copy needs, and where the projects come
from). Besides that:

- an `ffmpeg` with x264, outside `/home`: put a static one at `/var/tmp/site-films/ffmpeg`, or name it in `FILM_FFMPEG`;
- Python with Pillow;
- room for the frames in `/var/tmp/site-films` (or `FILM_FRAMES`), a few hundred MB.

## Making them

```sh
. <docs-next-env>/copies/<name>/env.sh
shots/films/film.sh                               # all of them, into home/media/
shots/films/film.sh julix --theme dark            # one of them
shots/films/film.sh julix --out /tmp/try          # elsewhere, to look first
shots/films/film.sh julix --compose               # draw it again from the last take's frames
shots/films/film.sh montage                       # from the last takes of the four apps
```

A take starts from a fresh copy of its project and a fresh app, and stops every session of the copy: one runs at a time.
It takes from three to ten minutes, a round of all of them about an hour.

`collaboration` is one film for both themes. Its scene writes a small hub of its own, shares it on 127.0.0.1 with the
share server of the installed release, with running code allowed for the Board's figures, and signs three browsers in:
the one that is filmed, Mei and Tomas.

## How a film is made

The app is filmed one frame at a time, so none is dropped however busy the computer is: between two frames the page's
animations are moved on by 1/30 s, and waiting for the app takes no time in the film. What an app draws by the computer's
clock (a 3D view, a replay) is set for each frame by the scene. Notifications, the bell's unread dot and the blinking of
a text cursor are left out.

The pointer, its streak, what it drags, the close-ups and the fade from the end to the start are drawn afterwards, from
`timeline.json` in the take's folder. A film of one app has a page of 1440 × 810 at two pixels a point, so a close-up
stays sharp while it is at least 528 points wide.

| File | What it does |
| --- | --- |
| `film.sh`, `film.mjs` | takes the named films, once per theme, and encodes them |
| `record.mjs` | the camera: frames, the pointer's moves and clicks, the wait until the app is at rest |
| `compose.py` | pointer, close-ups, loop; `.mp4` (H.264, `yuv420p`, no sound) under the size limit, and `.webp` |
| `scenes/*.mjs` | one script per film: the project, what to set up and the steps |
| `hummingbird/` | the files a scene adds to the Hummingbird project |

A new window design usually breaks a scene at a selector or at a place given in points. `../explore.mjs` shows the window
after each step (`../README.md`); start it through `film.sh`, with `SITE_SCRIPT=explore.mjs`.
