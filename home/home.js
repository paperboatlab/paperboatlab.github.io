const byId = (id) => document.getElementById(id);
const page = byId("page"),
  theme = byId("theme");
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
const films = [...document.querySelectorAll("[data-film]")];
const visible = new Set();
let preference = new URLSearchParams(location.search).get("theme");

const updateResonance = resonance(byId("resonance"), page, reduce);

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
