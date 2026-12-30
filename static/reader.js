(() => {
  const get = (id) => document.getElementById(id);
  const drawer = document.querySelector("aside"),
    menu = get("menu");
  function toggle(on) {
    drawer.classList.toggle("open", on);
    menu.textContent = on ? "收起" : "目录";
    menu.setAttribute("aria-expanded", String(on));
  }
  function display(id, back) {
    const dest = get(id),
      reading = dest?.closest("article")?.id !== "analysis";
    document.querySelector(".speech.now")?.classList.remove("now");
    if (dest?.classList.contains("speech")) dest.classList.add("now");
    document.body.dataset.view = reading ? "talk" : "ideas";
    get("talkTab").toggleAttribute("aria-current", reading);
    get("ideasTab").toggleAttribute("aria-current", !reading);
    toggle(false);
    requestAnimationFrame(() => {
      if (back != null) window.scrollTo(0, back);
      else if (dest) dest.scrollIntoView({ block: "start" });
      else window.scrollTo(0, 0);
    });
  }
  history.scrollRestoration = "manual";
  document.addEventListener("click", (event) => {
    const a = event.target.closest('a[href^="#"]');
    if (!a || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (location.hash !== a.hash) {
      try {
        history.replaceState({ y: scrollY }, "", location.href);
        history.pushState(null, "", a.hash);
      } catch {
        location.hash = a.hash;
      }
    }
    display(a.hash.slice(1));
  });
  window.addEventListener("popstate", () => display(location.hash.slice(1), history.state?.y));
  menu.onclick = () => toggle(!drawer.classList.contains("open"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") toggle(false);
  });
  get("print").onclick = () => window.print();
  display(location.hash.slice(1), history.state?.y);
})();
