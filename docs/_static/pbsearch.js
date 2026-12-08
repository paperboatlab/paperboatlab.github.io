// One search over the whole site: the top bar's box searches the index build.py writes (/_hub/search.json: every
// site's pages and sections, from its help.json), loaded on the first keystroke. Where the index can't be read (a site
// built alone), the box submits to this site's own search page, as before.
(() => {
  const form = document.querySelector("form.pb-search");
  if (!form) return;
  const input = form.querySelector("input"), list = form.querySelector(".pb-search-results");
  let index, active = -1;
  const load = () => index ??= fetch(form.dataset.index).then((r) => (r.ok ? r.json() : null)).catch(() => null);

  const rank = (i, words) => {
    const has = (t) => words.every((w) => t.includes(w));
    const title = i.title.toLowerCase();
    return has(title) ? 0 : has(`${title} ${i.page.toLowerCase()}`) ? 1 : has(`${title} ${i.page} ${i.summary}`.toLowerCase()) ? 2 : 9;
  };
  const show = (hits) => {
    active = -1;
    list.replaceChildren(...hits.map((i) => {
      const li = document.createElement("li"), a = document.createElement("a");
      a.href = i.url;
      a.append(Object.assign(document.createElement("b"), { textContent: i.title }),
        Object.assign(document.createElement("span"), { textContent: i.page === i.title ? i.site : `${i.site} · ${i.page}` }),
        Object.assign(document.createElement("small"), { textContent: i.summary }));
      li.append(a);
      return li;
    }));
    list.hidden = !hits.length;
  };
  const search = async () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    const items = words.length ? (await load())?.items : null;
    if (!items) return show([]);
    // A page in two versions (an app's released docs and its next): the one beside this page, once.
    const near = (u) => { const a = new URL(u, location.href).pathname.split("/"), b = location.pathname.split("/"); let n = 0; while (n < a.length && a[n] === b[n]) n++; return n; };
    const best = new Map();
    for (const i of items) {
      const r = rank(i, words);
      if (r === 9) continue;
      const key = `${i.site.split(" · ")[0]}\n${i.page}\n${i.title}`, was = best.get(key);
      if (!was || r < was[0] || (r === was[0] && near(i.url) > near(was[1].url))) best.set(key, [r, i]);
    }
    show([...best.values()].sort((a, b) => a[0] - b[0]).slice(0, 12).map(([, i]) => i));
  };
  const move = (by) => {
    const links = [...list.querySelectorAll("a")];
    if (!links.length) return;
    active = (active + by + links.length) % links.length;
    links.forEach((a, n) => a.classList.toggle("on", n === active));
    links[active].scrollIntoView({ block: "nearest" });
  };

  input.addEventListener("input", () => void search());
  input.addEventListener("focus", () => void load());
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (e.key === "Escape") { list.hidden = true; input.blur(); }
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const links = [...list.querySelectorAll("a")];
    if (links.length) location.href = links[Math.max(active, 0)].href;
    else if (!(await load())) form.submit();   // no index: this site's own search page
  });
  document.addEventListener("click", (e) => { if (!form.contains(e.target)) list.hidden = true; });
})();
