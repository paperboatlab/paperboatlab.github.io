const byId = (id) => document.getElementById(id);
const page = byId("page"),
  theme = byId("theme");
const system = matchMedia("(prefers-color-scheme: dark)");
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
const hero = document.querySelector(".hero video");
const scenes = [...document.querySelectorAll(".track button")];
const films = [...document.querySelectorAll("[data-film]")];
const visible = new Set();
let preference = new URLSearchParams(location.search).get("theme");
let current = -1;

// The encoder dissolves the last 15 frames of each 30 fps chapter into the next.
function sceneAt(time, starts, duration) {
  // Use chapter positions within this pass, including the wrap back to Articula.
  time = Math.max(0, time) % duration;
  const fade = 15 / 30;
  const from = starts.findLastIndex((start) => time >= start);
  const to = (from + 1) % starts.length;
  const end = starts[from + 1] ?? duration;
  const mix = Math.max(0, Math.min(1, 1 - (end - time) / fade));
  const active = mix < 0.5 ? from : to;
  const handoff = end - fade / 2;
  const progress = active === from ? (time - starts[from]) / (handoff - starts[from]) : 0;
  return { from, to, mix, active, progress, untilSwitch: handoff - time };
}

const starts = scenes.map((button) => Number(button.dataset.start));
const captions = scenes.map(({ dataset: { name } }) => {
  const label = document.createElement("span");
  label.className = "scene";
  const icon = new Image(28, 28);
  icon.src = "home/icons/" + name.toLowerCase() + ".webp";
  icon.alt = "";
  const title = document.createElement("span");
  title.textContent = name;
  label.append(icon, title);
  return label;
});
const activeApp = document.querySelector(".activeApp");
activeApp.append(...captions);
function cue({ active, from = active, to, mix = 0, progress = 0 }) {
  if (active !== current) activeApp.setAttribute("aria-label", "Fold " + scenes[active].dataset.name + " icon");
  scenes[active].style.setProperty("--progress", progress);
  scenes.forEach((button, i) => {
    const weight = i === from ? 1 - mix : i === to ? mix : 0;
    captions[i].style.setProperty("--weight", weight);
    if (active !== current) {
      button.setAttribute("aria-pressed", String(i === active));
      captions[i].setAttribute("aria-hidden", String(i !== active));
    }
  });
  current = active;
}
// Read the player position on every update. Frame timestamps can arrive late
// across a loop or seek, and some browsers suspend frame callbacks altogether.
let sceneTimer;
function syncScene() {
  clearTimeout(sceneTimer);
  if (reduce.matches || document.hidden || hero.seeking || hero.readyState < 2 ||
      !Number.isFinite(hero.duration) || hero.duration <= 0) return;
  const position = hero.currentTime;
  const scene = sceneAt(position, starts, hero.duration);
  cue(scene);
  if (hero.paused || hero.ended) return;
  // Schedule the handoff at the midpoint of the dissolve, even on the last chapter.
  const interval = scene.mix > 0 ? 1 / 60 : 0.1;
  const delay = scene.untilSwitch > 0 ? Math.min(scene.untilSwitch, interval) : interval;
  sceneTimer = setTimeout(syncScene, 1000 * delay / Math.max(hero.playbackRate, 1));
}
for (const event of ["loadeddata", "playing", "seeked", "timeupdate", "pause", "ratechange"]) {
  hero.addEventListener(event, syncScene);
}
scenes.forEach((control, index) =>
  control.addEventListener("click", () => {
    if (reduce.matches) {
      cue({ active: index });
      hero.poster = poster(control.dataset.name.toLowerCase());
    } else {
      hero.currentTime = starts[index];
      hero.play().catch(() => {});
    }
  }),
);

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
      const position = video === hero && !video.hasAttribute("src") ? starts[current] : video.currentTime;
      video.src = base + ".mp4";
      video.currentTime = position;
    }
    video.play().catch(() => {});
  }
}
function appearance() {
  const dark = preference === "dark" || (preference !== "light" && system.matches);
  page.dataset.mode = dark ? "dark" : "light";
  theme.title = "Switch to " + (dark ? "light" : "dark") + " mode";
  theme.setAttribute("aria-label", theme.title);
  for (const film of films) {
    const still = film === hero && (reduce.matches || current !== 0)
      ? scenes[current].dataset.name.toLowerCase() : film.dataset.film;
    film.poster = poster(still);
    refresh(film);
  }
  if (reduce.matches) cue({ active: current });
}
theme.addEventListener("click", () => {
  preference = page.dataset.mode === "dark" ? "light" : "dark";
  appearance();
});
system.addEventListener("change", appearance);
reduce.addEventListener("change", appearance);
const inView = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (entry.isIntersecting) visible.add(entry.target);
    else visible.delete(entry.target);
    refresh(entry.target);
  }
});
cue({ active: 0 });
appearance();
films.forEach((f) => inView.observe(f));
document.addEventListener("visibilitychange", () => films.forEach(refresh));

// Each app owns its file. The hub graph follows those files through the flight.
const nodes = [...document.querySelectorAll(".node")];
const diagram = byId("appmap"),
  plan = byId("planned");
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

// Same time warp as Hummingbird's figure8.jl. The aircraft starts and ends at rest.
const points = Array.from({ length: 601 }, (_, i) => {
  const a = (i * Math.PI) / 300;
  const q = a - (2 * Math.sin(a) + 0.5 * Math.sin(2 * a)) / 3;
  return [2 * Math.sin(q), Math.sin(2 * q)];
});
const coords = points.map(([x, y]) => [(270 + 110 * x).toFixed(2), (134 - 110 * y).toFixed(2)].join(" "));
byId("planline").setAttribute("d", "M" + coords.join("L"));
let animation,
  startTime,
  previous = -1;
function draw(i) {
  if (i === previous) return;
  previous = i;
  const [x, y] = points[i];
  byId("point").setAttribute("transform", "translate(" + coords[i] + ")");
  byId("trail").setAttribute("d", "M" + coords.slice(Math.max(0, i - 55), i + 1).join("L"));
  byId("pt").textContent = (3 + i / 50).toFixed(2) + " s";
  byId("px").textContent = (Math.abs(x) < 0.005 ? 0 : x).toFixed(2) + " m";
  byId("py").textContent = (Math.abs(y) < 0.005 ? 0 : y).toFixed(2) + " m";
}
function tick(time) {
  if (startTime == null) startTime = time;
  draw(Math.floor((time - startTime) / 20) % 600);
  animation = requestAnimationFrame(tick);
}
let graphVisible = false;
function animatePlan() {
  cancelAnimationFrame(animation);
  if (plan.hidden || !graphVisible) return;
  if (reduce.matches) draw(185);
  else animation = requestAnimationFrame(tick);
}
new IntersectionObserver(([entry]) => {
  graphVisible = entry.isIntersecting;
  animatePlan();
}).observe(plan.parentElement);
reduce.addEventListener("change", animatePlan);
function switchPlan(on) {
  plan.hidden = !on;
  diagram.hidden = on;
  byId("showPlan").setAttribute("aria-pressed", String(on));
  byId("showApps").setAttribute("aria-pressed", String(!on));
  byId("example").textContent = on
    ? "Julix plans a 12-second figure eight. The aircraft enters at 3 seconds, crosses the pad again at 9 and returns at 15."
    : descriptions[Number(diagram.dataset.focus)];
  startTime = null;
  animatePlan();
}
byId("showPlan").onclick = () => switchPlan(true);
byId("showApps").onclick = () => switchPlan(false);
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
