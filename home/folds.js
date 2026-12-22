// Each fold plays from the app's resting icon to the folded parcel and back. A browser that draws VP9 video with its
// alpha channel plays <app>-fold.webm; the others (Safari) step through <app>-fold.webp, a strip of frames that runs
// from the folded parcel to the resting icon. An app without a clip below plays its strip in every browser.
(() => {
  const clipped = new Set(["articula", "simplicial", "julix", "malachite", "chiselwork"]);
  const buttons = document.querySelectorAll("button.fold");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const header = document.querySelector("header.site");
  const busy = new Set();
  const leg = 1200;
  const duration = 2 * leg + 250;
  let timer;

  // A fully transparent VP9 clip, drawn on a canvas: only a browser that decodes the alpha channel leaves it transparent.
  const alpha = (async () => {
    const video = document.createElement("video");
    if (!video.canPlayType('video/webm; codecs="vp9"')) return false;
    video.muted = true;
    video.playsInline = true;
    video.src =
      "data:video/webm;base64,GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAJVEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggE2TbuMU6uEHFO7a1OsggI/7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjMuMS4xMDNXQYxMYXZmNjMuMS4xMDNEiYhAaQAAAAAAABZUrmvbrgEAAAAAAABS14EBc8WILmNC2zMvkrucgQAitZyDdW5kiIEAhoVWX1ZQOYOBASPjg4QF9eEA4JSwgRC6gRCagQJTwIEBVbCEVbmBAVXugQHsAQAAAAAAAAIAABJUw2f+c3OfY8CAZ8iZRaOHRU5DT0RFUkSHjExhdmY2My4xLjEwM3Nz2WPAi2PFiC5jQtszL5K7Z8ikRaOHRU5DT0RFUkSHl0xhdmM2My4xLjEwMyBsaWJ2cHgtdnA5Z8ihRaOIRFVSQVRJT05Eh5MwMDowMDowMC4yMDAwMDAwMDAAH0O2dUCA54EAoMihoIEAAACCSYNCAADwAPYAOCQcGIwAADBgAAAQv//6jeAAdaGjpqHugQGlnIJJg0IAAPAA9gA4JBwYjAAAMGAAABC///toaACgsaGTgQBkAIYAQJKcAFQAAAMgAABCQHWhlqaU7oEBpY+GAECSnABUAAADIAAAQkD7gZwcU7trkbuPs4EAt4r3gQHxggG58IED";
    await new Promise((resolve, reject) => {
      video.onloadeddata = resolve;
      video.onerror = reject;
      setTimeout(reject, 3000);
    });
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 16;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(video, 0, 0);
    return context.getImageData(8, 8, 1, 1).data[3] === 0;
  })().catch(() => false);

  // The clip is fetched once and played from memory, so the next fold starts at once.
  const clips = new Map();
  function load(url) {
    if (!clips.has(url)) {
      const clip = fetch(url).then((response) => {
        if (!response.ok) throw new Error(response.statusText);
        return response.blob().then(URL.createObjectURL);
      });
      clip.catch(() => clips.delete(url));
      clips.set(url, clip);
    }
    return clips.get(url);
  }
  const clipOf = (still) => still.replace(/\.webp$/, "-fold.webm");
  const hasClip = (still) => clipped.has(still.match(/([^/]+)\.webp$/)?.[1]);

  async function playClip(button, icon, still) {
    const src = await load(clipOf(still));
    if (document.hidden || !button.contains(icon)) return;
    const video = document.createElement("video");
    video.className = "clip";
    video.muted = true;
    video.playsInline = true;
    video.disablePictureInPicture = true;
    video.setAttribute("aria-hidden", "true");
    video.src = src;
    button.append(video);
    try {
      await Promise.race([video.play(), new Promise((_, reject) => setTimeout(reject, 3000))]);
      // The clip starts on the resting icon, so the still can go once its first frame is on screen.
      await Promise.race([
        new Promise((resolve) => (video.requestVideoFrameCallback ? video.requestVideoFrameCallback(resolve) : resolve())),
        new Promise((resolve) => setTimeout(resolve, 250)),
      ]);
      icon.style.visibility = "hidden";
      // Occluded tabs can defer the finish event.
      await new Promise((resolve) => {
        video.onended = resolve;
        setTimeout(resolve, (video.duration || duration / 1000) * 1000 + 500);
      });
    } finally {
      video.remove();
      icon.style.visibility = "";
    }
  }

  async function playStrip(button, icon, still) {
    const strip = new Image();
    strip.src = icon.dataset.strip || still.replace(/\.webp$/, "-fold.webp");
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
  }

  async function fold(button) {
    const icon = button.querySelector("img");
    if (!icon || busy.has(icon)) return;
    busy.add(icon);
    const still = icon.getAttribute("src");
    try {
      if (hasClip(still) && (await alpha)) {
        try {
          await playClip(button, icon, still);
          return;
        } catch {
          // A clip that cannot load or start falls back to the strip.
        }
      }
      await playStrip(button, icon, still);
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
      // Check at play time so a scroll cannot leave a stale choice.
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
    // Start fetching the clip when a pointer or the keyboard reaches the icon.
    const still = button.querySelector("img")?.getAttribute("src");
    const warm = () => alpha.then((supported) => supported && still && hasClip(still) && load(clipOf(still)).catch(() => {}));
    button.addEventListener("pointerenter", warm, { once: true });
    button.addEventListener("focus", warm, { once: true });
  });
  reduced.addEventListener("change", schedule);
  document.addEventListener("visibilitychange", schedule);
  schedule();
})();
