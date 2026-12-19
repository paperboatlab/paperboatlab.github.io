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

  function draw() {
    const palette = colors[page.dataset.mode];
    // Tune through the shaped mode once per cycle, holding it for four seconds.
    const elapsed = time % (6 * modes.length) - 1;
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
        ctx.fillRect(x - size / 2, y - size / 2, size, size);
      }
    });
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
  canvas.addEventListener("pointermove", (event) => {
    target = 2 * event.offsetY / canvas.clientHeight - 1;
  });
  canvas.addEventListener("pointerleave", () => { target = 0; });
  new ResizeObserver(([{ contentRect: { width, height } }]) => {
    const scale = Math.min(Math.max(1.5, devicePixelRatio), 2, 2048 / width);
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
