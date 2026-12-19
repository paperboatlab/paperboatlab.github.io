const byId = (id) => document.getElementById(id);
const page = byId("page"),
  theme = byId("theme");
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
const films = [...document.querySelectorAll("[data-film]")];
const visible = new Set();
let preference = new URLSearchParams(location.search).get("theme");

// A Chladni pattern. Grains collect where the two standing waves cancel.
function resonance(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};

  const colors = {
    light: ["#86b4ff", "#ff86a7", "#ffdbb0", "#fffde8"],
    dark: ["#4a68f9", "#5786ff", "#59b8ff", "#b3dcff"],
  };
  const alpha = [0.47, 0.76, 0.93, 0.91];

  // Use the two existing SVG curves as the boundary of the central lobes
  // of one stylised mode. The mark is never drawn onto the canvas.
  const paths = [...document.querySelectorAll("#horizontal-logomark path")];
  const shape = new Path2D(paths.map(path => path.getAttribute("d")).join(" "));
  const samples = [];
  for (const path of paths) {
    const length = path.getTotalLength();
    for (let d = 0; d < length; d += 1.2) {
      const p = path.getPointAtLength(d);
      samples.push(p.x, p.y);
    }
  }

  // Signed distance to the curves, measured from the ink centre of the mark.
  function lobe(x, y) {
    x += 44.88;
    y += 48.25;
    let squared = 400;
    for (let i = 0; i < samples.length; i += 2) {
      const dx = x - samples[i], dy = y - samples[i + 1];
      squared = Math.min(squared, dx * dx + dy * dy);
    }
    return Math.sqrt(squared) * (ctx.isPointInPath(shape, x, y) ? 1 : -1) / 17;
  }

  const smooth = value => {
    const t = Math.max(0, Math.min(1, value));
    return t * t * (3 - 2 * t);
  };

  function standingMode(x, y) {
    // Follow two slanted wave fronts. Keep the neighbouring lobes along
    // the sail and the sides of the hull, away from the tips of the curves.
    const radius = Math.max(Math.abs(x), Math.abs(y));
    const r = smooth((radius - 43) / 80);
    const sweep = 0.28 + 0.34 * smooth((y + 6) / 58) + 0.19 * smooth(x / 45) * (1 - smooth((y + 14) / 42));
    const skew = (8 + 2 * smooth(x / 38)) * smooth((y + 5) / 34) * (1 - smooth(x / 72));
    const u = (x + sweep * y - 3.5 - skew) * Math.PI / 79;
    const v = (y - 0.52 * x - 5.3) * Math.PI / 78;
    const a = Math.cos(u + r * 0.49 * Math.sin(v * 0.7));
    const b = Math.cos(v + r * 0.49 * Math.sin(u * 0.64));
    const field = a * b + 0.4 * r * Math.sin(1.48 * v) * Math.sin(1.48 * u);
    if (radius >= 90) return field;
    const central = Math.max(lobe(x, y), Math.min(-a, -b));
    return central + smooth((radius - 51) / 39) * (field - central);
  }

  // One fixed bed of sand. Every grain, including the ones in the centre,
  // responds to the same continuously varying displacement field.
  const count = 55000;
  // Sample the fine gap between sail and hull more densely.
  const fine = 2700 * 8;
  const layers = alpha.map(() => {
    const grains = new Float32Array(count * 8);
    for (let i = 0; i < grains.length; i += 8) {
      const extra = i < fine;
      const x = (Math.random() - 0.5) * (extra ? 146 : 1220);
      const y = (Math.random() - 0.5) * (extra ? 146 : 800);
      grains[i] = x;
      grains[i + 1] = y;
      grains[i + 2] = Math.round(x * Math.cos(0.26) - y * Math.sin(0.26) + 124) + 900;
      grains[i + 3] = Math.round(x * Math.sin(0.26) + y * Math.cos(0.26) - 17) + 900;
      grains[i + 4] = extra ? 0.08 + Math.random() * 0.065 : 0.069 + Math.random() ** 3 * 0.32;
      grains[i + 5] = extra ? 1.3 + Math.random() * 1.3 : 1.4 + Math.random() * 1.82;
      grains[i + 6] = standingMode(x, y);
      grains[i + 7] = smooth((Math.max(Math.abs(x), Math.abs(y)) - 55) / 85);
    }
    return grains;
  });

  const a = new Float32Array(1801);
  const b = new Float32Array(1801);
  // Drift between different frequency ratios without cutting to a new scene.
  const modes = [[3.85, 9.15], [5, 7], [3, 9], [5, 8], [4, 8]];
  let frame, last, visible = false, time = 0, target = 0, tuning = 0;

  // Sample Funnel Display once per size. Fixed grain positions keep the letters
  // still during the hold and give the reverse transition the same texture.
  const lines = [...canvas.querySelectorAll("span")].map((line) => line.textContent);
  let lettering;
  function typeset() {
    const mask = document.createElement("canvas");
    const width = 840, height = 170, resolution = 2;
    mask.width = width * resolution;
    mask.height = height * resolution;
    const pen = mask.getContext("2d", { willReadFrequently: true });
    pen.scale(resolution, resolution);
    const fontSize = Math.max(46, Math.min(58, 19200 / canvas.clientWidth));
    pen.font = '600 ' + fontSize + 'px "Funnel Display", sans-serif';
    pen.textAlign = "center";
    pen.letterSpacing = -fontSize * 0.026 + "px";
    const metrics = lines.map((line) => pen.measureText(line));
    const pitch = fontSize * 1.11;
    const inkHeight = metrics[0].actualBoundingBoxAscent + pitch + metrics[1].actualBoundingBoxDescent;
    const top = (height - inkHeight) / 2 + metrics[0].actualBoundingBoxAscent;
    lines.forEach((line, i) => pen.fillText(line, width / 2, top + i * pitch));

    const pixels = pen.getImageData(0, 0, mask.width, mask.height).data;
    const piles = [[], [], []];
    let seed = 7123;
    const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
    for (let y = 0; y < height; y += 0.92) {
      for (let x = 0; x < width; x += 0.92) {
        const px = x + random() * 0.82, py = y + random() * 0.82;
        if (px >= width || py >= height) continue;
        const pixel = Math.floor(py * resolution) * mask.width + Math.floor(px * resolution);
        if (pixels[pixel * 4 + 3] < 128) continue;
        const r = random(), speck = r < 0.053;
        const dx = px - width / 2, dy = py - height / 2;
        piles[speck ? 0 : r < 0.19 ? 1 : 2].push(
          dx + (speck ? (random() - 0.5) * 3.5 : 0),
          dy + (speck ? (random() - 0.5) * 3.5 : 0),
          (speck ? 0.76 : 1.05) + random() * 0.49,
          random() * 0.38 + 0.18 * (dx / 850 + 0.5) + (dy > 0 ? 0.16 : 0) + 0.07 * Math.sin(dx * 0.041 + dy * 0.066),
        );
      }
    }
    return { piles, half: metrics[1].width / 2, height: inkHeight, scale: fontSize / 46 };
  }

  function drawLetters(reveal) {
    if (reveal <= 0) return;
    const inks = page.dataset.mode === "dark"
      ? ["#6fbcff", "#acdaff", "#e1f3ff"] : ["#ffc1b3", "#ffdfbb", "#fffdf4"];
    lettering.piles.forEach((dots, i) => {
      ctx.fillStyle = inks[i];
      ctx.globalAlpha = [0.86, 0.94, 1][i];
      for (let j = 0; j < dots.length; j += 4) {
        const size = dots[j + 2] * smooth((reveal - dots[j + 3]) / 0.26);
        if (size > 0) ctx.fillRect(dots[j] - size / 2, dots[j + 1] - size / 2, size, size);
      }
    });
  }

  function replay() {
    if (reduce.matches) return;
    time = 0;
    last = performance.now();
    draw();
  }
  canvas.addEventListener("click", replay);
  canvas.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      replay();
    }
  });
  // Rebuild after a cold font load. Leave the system fallback in place offline.
  document.fonts.load('600 46px "Funnel Display"').then(() => {
    lettering = null;
    update();
  }).catch(() => {});

  function draw() {
    // About eight seconds of fully formed type before the sand returns to the plate.
    const moment = reduce.matches ? 2 : time % (6 * modes.length);
    lettering ??= typeset();
    const reveal = Math.min(1.12, (moment - 0.12) / 1.2, (10.44 - moment) / 1.06);
    const hush = smooth(Math.min(moment / 0.82, (10.68 - moment) / 0.98));

    const palette = colors[page.dataset.mode];
    // Tune through the shaped mode once per cycle, holding it for four seconds.
    const elapsed = moment - 9.1;
    const transition = 2.4, hold = 4;
    const amount = smooth(Math.min(elapsed, 2 * transition + hold - elapsed) / transition);
    const phase = (time / 6) % modes.length;
    const mode = Math.floor(phase);
    const [f0, g0] = modes[mode];
    const [f1, g1] = modes[(mode + 1) % modes.length];
    const blend = 0.5 - 0.5 * Math.cos(Math.PI * (phase - mode));
    const f = (f0 + (f1 - f0) * blend + 0.32 * tuning) * Math.PI / 520;
    const g = (g0 + (g1 - g0) * blend) * Math.PI / 520;
    const mix = 0.83 + 0.28 * Math.sin(time * 0.74);
    for (let i = 0; i < a.length; i++) {
      a[i] = Math.sin(f * (i - 900));
      b[i] = Math.sin(g * (i - 900));
    }
    const scale = canvas.width / 1200;
    ctx.setTransform(scale, 0, 0, scale, canvas.width / 2, canvas.height / 2);
    ctx.clearRect(-610, -410, 1220, 820);
    const edge = canvas.height / (2 * scale) + 10;
    layers.forEach((grains, layer) => {
      ctx.fillStyle = palette[layer];
      ctx.globalAlpha = alpha[layer];
      for (let i = 0; i < grains.length; i += 8) {
        const x = grains[i], y = grains[i + 1];
        if (Math.abs(y) > edge) continue;
        const u = grains[i + 2], v = grains[i + 3];
        if (i < fine && !amount) continue;
        const free = a[u] * b[v] - mix * b[u] * a[v];
        const weight = amount * (0.98 - 0.20 * grains[i + 7]);
        const wave = free + (grains[i + 6] - free) * weight;
        const width = grains[i + 4] * (1 - amount * (1 - grains[i + 7]) * 0.16);
        const distance = Math.abs(wave) / width;
        if (distance >= 1) continue;
        let size = grains[i + 5] * smooth((1 - distance) * 1.6);
        if (i < fine) size *= amount * (1 - smooth((Math.max(Math.abs(x), Math.abs(y)) - 45) / 28));
        if (hush > 0) {
          const edgeX = lettering.half - (y < 0 ? 44 : 0) * lettering.scale;
          const clearance = Math.hypot(
            Math.max(0, Math.abs(x) - edgeX), Math.max(0, Math.abs(y) - lettering.height * 0.48),
          );
          size *= 1 - hush * 0.97 * (1 - smooth((clearance - 2) / 78));
        }
        ctx.fillRect(x - size / 2, y - size / 2, size, size);
      }
    });
    drawLetters(reveal);
  }

  function tick(now) {
    if (now - last >= 1000 / 30 - 1) {
      const dt = Math.min(0.08, (now - last) / 1000);
      last = now;
      time += dt;
      tuning += (target - tuning) * (1 - Math.exp(-4.5 * dt));
      draw();
    }
    frame = requestAnimationFrame(tick);
  }
  function update() {
    cancelAnimationFrame(frame);
    if (!visible || document.hidden) return;
    draw();
    if (!reduce.matches) {
      last = performance.now();
      frame = requestAnimationFrame(tick);
    }
  }
  function label() {
    canvas.setAttribute("role", reduce.matches ? "img" : "button");
    canvas.setAttribute("aria-label", lines.join(" ") + (reduce.matches ? "" : " Replay animation"));
    canvas.tabIndex = reduce.matches ? -1 : 0;
  }
  label();
  reduce.addEventListener("change", label);
  canvas.addEventListener("pointermove", (event) => {
    target = 2 * event.offsetY / canvas.clientHeight - 1;
  });
  canvas.addEventListener("pointerleave", () => { target = 0; });
  new ResizeObserver(([{ contentRect: { width, height } }]) => {
    const scale = Math.min(Math.max(1.5, devicePixelRatio), 2, 2048 / width);
    lettering = null;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    update();
  }).observe(canvas);
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    update();
  }).observe(canvas);
  document.addEventListener("visibilitychange", update);
  return update;
}
const updateResonance = resonance(byId("resonance"));

function poster(name) {
  return "home/media/" + name + "-" + page.dataset.mode + ".webp";
}
function refresh(video) {
  const name = video.dataset.film;
  const base = "home/media/" + name + "-" + page.dataset.mode;
  // Autoplay is muted. Keep a real frame when a browser blocks playback.
  video.muted = true;
  const show = visible.has(video) && !document.hidden && !reduce.matches;
  video.autoplay = show;
  if (!show) video.pause();
  if (reduce.matches && video.hasAttribute("src")) {
    video.removeAttribute("src");
    video.load();
  }
  if (show) {
    if (video.getAttribute("src") !== base + ".mp4") {
      const position = video.currentTime;
      video.src = base + ".mp4";
      video.currentTime = position;
    }
    video.play().catch(() => {});
  }
}
function appearance() {
  const dark = preference === "dark";
  page.dataset.mode = dark ? "dark" : "light";
  theme.title = "Switch to " + (dark ? "light" : "dark") + " mode";
  theme.setAttribute("aria-label", theme.title);
  for (const film of films) {
    film.poster = poster(film.dataset.film);
    refresh(film);
  }
  updateResonance();
}
theme.addEventListener("click", () => {
  preference = page.dataset.mode === "dark" ? "light" : "dark";
  appearance();
});
reduce.addEventListener("change", appearance);
const inView = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (entry.isIntersecting) visible.add(entry.target);
    else visible.delete(entry.target);
    refresh(entry.target);
  }
});
appearance();
films.forEach((f) => inView.observe(f));
document.addEventListener("visibilitychange", () => films.forEach(refresh));

// Each app owns its file. The hub graph follows those files through the flight.
const nodes = [...document.querySelectorAll(".node")];
const diagram = byId("appmap");
const descriptions = [
  "Articula exports the Modelica model as Hummingbird.pst, the station that Simplicial runs.",
  "Simplicial runs the controller against the station. A 0.10 N wind step pushes the aircraft east.",
  "Julix reads the flight log and plots the tracking error as a surface. The two ridges mark the turns.",
  "Malachite brings the model, flow and Julia plots into one report. At 9 seconds the wind shifts the crossing by 12.50 mm.",
];
nodes.forEach((button, i) =>
  button.addEventListener("click", () => {
    nodes.forEach((n) => n.setAttribute("aria-pressed", String(n === button)));
    diagram.dataset.focus = i;
    byId("example").textContent = descriptions[i];
  }),
);

const band = document.querySelector(".techs"),
  rail = band.querySelector(".logoRail"),
  group = rail.firstElementChild;
const repeat = group.cloneNode(true);
repeat.setAttribute("aria-hidden", "true");
repeat.querySelectorAll("a").forEach((el) => (el.tabIndex = -1));
rail.append(repeat);
function fitLogos() {
  rail.style.setProperty("--period", Math.max(16, group.scrollWidth / 39) + "s");
}
new ResizeObserver(fitLogos).observe(group);
fitLogos();
band.addEventListener("focusin", (event) => {
  if (event.target.matches(":focus-visible")) {
    band.classList.add("browsing");
    event.target.scrollIntoView({ block: "nearest", inline: "center" });
  }
});
band.addEventListener("focusout", (event) => {
  if (!band.contains(event.relatedTarget)) {
    band.scrollLeft = 0;
    band.classList.remove("browsing");
  }
});
