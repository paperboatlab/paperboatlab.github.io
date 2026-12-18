// Each strip runs from the folded parcel to the app's resting icon.
(() => {
  const buttons = document.querySelectorAll("button.fold");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const header = document.querySelector("header.site");
  const busy = new Set();
  const leg = 1200;
  const duration = 2 * leg + 250;
  let timer;

  async function fold(button) {
    // The montage has one button and a separate image for each chapter.
    const icon = button.querySelector(":scope > img, [aria-hidden=false] img");
    if (!icon || busy.has(icon)) return;
    busy.add(icon);
    const still = icon.getAttribute("src");
    const strip = new Image();
    strip.src = icon.dataset.strip || still.replace(/\.webp$/, "-fold.webp");
    try {
      await strip.decode();
      if (document.hidden || !button.contains(icon)) return;
      const step = "steps(" + (strip.naturalWidth / strip.naturalHeight - 1) + ", end)";
      icon.src = strip.src;
      const motion = icon.animate([
        { objectPosition: "100% 50%", easing: step },
        { objectPosition: "0% 50%", offset: leg / duration },
        { objectPosition: "0% 50%", offset: 1 - leg / duration, easing: step },
        { objectPosition: "100% 50%" },
      ], duration);
      // Occluded tabs can defer both the first paint and the finish event.
      motion.startTime = document.timeline.currentTime;
      await new Promise((resolve) => setTimeout(resolve, duration));
      motion.cancel();
    } catch {
      // A missing strip or cancelled animation leaves the original icon in place.
    } finally {
      icon.setAttribute("src", still);
      busy.delete(icon);
    }
  }

  function schedule() {
    clearTimeout(timer);
    if (reduced.matches || document.hidden) return;
    timer = setTimeout(() => {
      // Check at play time so a scroll or a chapter change cannot leave a stale choice.
      const top = header?.getBoundingClientRect().bottom ?? 0;
      const choices = [...buttons].filter((button) => {
        const rect = button.getBoundingClientRect();
        return rect.height > 0 && rect.top >= top && rect.bottom <= innerHeight;
      });
      if (!document.hidden && choices.length && !busy.size) {
        fold(choices[Math.floor(Math.random() * choices.length)]);
      }
      schedule();
    }, 10000 + Math.random() * 10000);
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      fold(button);
      schedule();
    });
  });
  reduced.addEventListener("change", schedule);
  document.addEventListener("visibilitychange", schedule);
  schedule();
})();
