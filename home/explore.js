const page = document.getElementById("page");
const theme = document.getElementById("theme");
const film = document.querySelector(".backfilm");
const dialog = document.querySelector("dialog");
const limited = matchMedia("(prefers-reduced-motion: reduce)");
const app = document.documentElement.dataset.app;
let onScreen = true;

function playback() {
  if (limited.matches || document.hidden || !onScreen || dialog.open) {
    film.pause();
  } else {
    film.play().catch(() => {});
  }
}

function updateFilm() {
  const base = "/home/media/" + app + "-" + page.dataset.mode;
  const time = film.currentTime;
  film.poster = base + ".webp";
  if (limited.matches) {
    film.removeAttribute("src");
    film.load();
    return;
  }
  film.muted = true;
  film.src = base + ".mp4";
  if (time) film.currentTime = time;
  playback();
}

function setMode(dark) {
  page.dataset.mode = dark ? "dark" : "light";
  theme.title = dark ? "Switch to light mode" : "Switch to dark mode";
  theme.setAttribute("aria-label", theme.title);
  for (const img of document.querySelectorAll(".shot img")) {
    img.dataset.light ??= img.getAttribute("src");
    const file = dark ? img.dataset.dark : img.dataset.light;
    if (img.getAttribute("src") !== file) img.src = file;
  }
  updateFilm();
}
setMode(new URLSearchParams(location.search).get("theme") === "dark");
theme.addEventListener("click", () => setMode(page.dataset.mode === "light"));
limited.addEventListener("change", updateFilm);
document.addEventListener("visibilitychange", playback);
new IntersectionObserver(([entry]) => {
  onScreen = entry.isIntersecting;
  playback();
}).observe(film);

for (const section of document.querySelectorAll(".feature")) {
  const controls = section.querySelectorAll(".choices button");
  const captions = section.querySelectorAll(".explain p");
  const shots = section.querySelectorAll(".shot");
  controls.forEach((button, i) =>
    button.addEventListener("click", () => {
      controls.forEach((control, j) => {
        control.setAttribute("aria-pressed", String(i === j));
        captions[j].hidden = shots[j].hidden = i !== j;
      });
    }),
  );
}

for (const button of document.querySelectorAll(".shot")) {
  button.addEventListener("click", () => {
    const img = button.querySelector("img");
    const full = dialog.querySelector("img");
    full.src = img.src;
    full.alt = img.alt;
    dialog.showModal();
    playback();
  });
}
dialog.addEventListener("click", () => dialog.close());
dialog.addEventListener("close", playback);
