"use strict";
const $ = (id) => document.getElementById(id);
const icons = {
  eye: "M2 12Q12 -4 22 12Q12 28 2 12Z M15 12A3 3 0 1 0 9 12A3 3 0 1 0 15 12",
  lock: "M5 10H19V21H5Z M8 10V7A4 4 0 0 1 16 7V10 M12 14V17",
  plus: "M5 12H19M12 5V19",
  close: "M6 6L18 18M18 6L6 18",
  menu: "M3 6H21M3 12H21M3 18H21",
  clock: "M22 12A10 10 0 1 0 2 12A10 10 0 1 0 22 12 M12 6V12L16 14",
  exit: "M10 4H4V20H10 M9 12H21 M16 7L21 12L16 17",
  link: "M9 15L15 9M8 11L5 14A4 4 0 0 0 11 20L14 17M16 13L19 10A4 4 0 0 0 13 4L10 7",
  upload: "M4 15V20H20V15 M12 15V3 M7 8L12 3L17 8",
  paste: "M8 5H5V21H19V5H16M9 3H15V7H9Z M9 12H15M9 16H13",
  down: "M6 9L12 15L18 9",
  wave: "M3 9V15M7 6V18M11 3V21M15 8V16M19 5V19M22 10V14",
  info: "M22 12A10 10 0 1 0 2 12A10 10 0 1 0 22 12 M12 11V17M12 7v.5",
  trash: "M3 6H21 M6 6L7 21H17L18 6 M9 6V3H15V6 M10 10V17 M14 10V17",
  copy: "M8 8H20V21H8Z M15 5V3H4V16H5",
  search: "M17 10A7 7 0 1 0 3 10A7 7 0 1 0 17 10M15 15L21 21",
};
document.querySelectorAll("[data-icon]").forEach((el) => {
  el.innerHTML =
    '<svg class="ic" aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    icons[el.dataset.icon] +
    '"/></svg>';
});
for (let i = 0; i < 90; i++) {
  const u = i / 89,
    x = i * 6.1,
    y = 128 + Math.sin(u * 9 + 0.2) * 14,
    h =
      8 +
      Math.pow(Math.sin(u * 8.9), 2) *
        (26 + 57 * Math.pow(Math.sin(u * 21), 2)) *
        (0.5 + 0.5 * Math.pow(Math.sin(u * 111), 2)) +
      25 * Math.pow(Math.cos(u * 54), 6);
  const el = document.createElementNS("http://www.w3.org/2000/svg", "path");
  el.setAttribute("d", "M" + x + " " + (y - h) + "v" + h * 2);
  el.setAttribute("stroke", "#ee5427");
  el.setAttribute("stroke-opacity", 0.52 + 0.45 * Math.sin(u * 3.14));
  el.setAttribute("stroke-linecap", "round");
  el.setAttribute("stroke-width", "3.9");
  $("art").append(el);
}
[9, 19, 12, 26, 37, 19, 48, 33, 18, 25, 16, 42, 28, 13, 21, 9].forEach((h, i) => {
  let el = document.createElement("i");
  el.style.height = h + "px";
  el.style.opacity = 0.28 + h / 75;
  document.querySelector(".logo-wave").append(el);
});
let current = null,
  job = null,
  items = [],
  active = false,
  files = [],
  mode = "link",
  pending = false,
  version = "",
  renderKey = "",
  timer,
  noticeID,
  limit = 700;
const audio = $("audio");
function show(id, v) {
  $(id).hidden = !v;
}
function toast(s) {
  $("toast").textContent = s;
  show("toast", true);
  clearTimeout(noticeID);
  noticeID = setTimeout(() => show("toast", false), 3500);
}
function node(tag, text, cls) {
  const n = document.createElement(tag);
  n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function format(x) {
  let s = Math.max(0, Math.floor(x));
  return (
    (s >= 3600 ? Math.floor(s / 3600) + ":" : "") +
    String(Math.floor(s / 60) % 60).padStart(2, "0") +
    ":" +
    String(s % 60).padStart(2, "0")
  );
}
function lock() {
  window.reviewDesk?.reset(true);
  active = false;
  current = null;
  job = null;
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  clearTimeout(timer);
  show("workspace", false);
  show("gate", true);
  $("code").value = "";
  $("code").type = "password";
  $("error").textContent = "";
  $("tasks").replaceChildren();
  $("rows").replaceChildren();
  $("workspace").classList.remove("open");
  version = "";
}
async function api(path, method = "GET", data = null, file = false) {
  const options = { method, headers: { "X-Ting": "1" }, cache: "no-store" };
  if (data) {
    options.body = file ? data : JSON.stringify(data);
    options.headers["Content-Type"] = file ? "application/octet-stream" : "application/json";
  }
  const r = await fetch("/api/" + path, options);
  if (r.status === 401 && path !== "login") lock();
  const body = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : r.status === 413
          ? "文件太大，请换一个较小的文件。"
          : "服务暂时不可用，请稍后重试。",
    );
  return body;
}
$("auth").onsubmit = async (e) => {
  e.preventDefault();
  $("enter").disabled = true;
  $("error").textContent = "";
  try {
    await api("login", "POST", { code: $("code").value });
    $("code").value = "";
    await refresh();
  } catch (e) {
    $("error").textContent = e.message;
  } finally {
    $("enter").disabled = false;
  }
};
$("show").onclick = () => {
  $("code").type = $("code").type === "password" ? "text" : "password";
  $("show").ariaLabel = $("code").type === "password" ? "显示访问码" : "隐藏访问码";
};
function ask(title, desc, action) {
  $("question").textContent = title;
  $("consequence").textContent = desc;
  const d = $("dialog");
  d.returnValue = "cancel";
  d.onclose = async () => {
    if (d.returnValue === "yes")
      try {
        await action();
      } catch (e) {
        toast(e.message);
      }
  };
  d.showModal();
}
$("exit").onclick = () =>
  ask("退出听写台？", "当前浏览器的全部云端任务和文件将被清空，包括尚未完成的任务。", async () => {
    await api("logout", "POST");
    reset();
    lock();
  });
$("menu").onclick = () => $("workspace").classList.add("open");
$("shade").onclick = $("closemenu").onclick = () => $("workspace").classList.remove("open");
$("new").onclick = $("plus").onclick = () => choose(null);
function tab(m) {
  mode = m;
  show("filepane", m === "file");
  show("linkpane", m === "link");
  $("linktab").classList.toggle("chosen", m === "link");
  $("filetab").classList.toggle("chosen", m === "file");
  $("inputerr").textContent = "";
}
$("linktab").onclick = () => tab("link");
$("filetab").onclick = () => tab("file");
$("paste").onclick = async () => {
  try {
    const text = await navigator.clipboard.readText();
    $("links").value += ($("links").value ? "\n" : "") + text;
  } catch {
    toast("请在输入框内手动粘贴。");
  }
  $("links").focus();
};
function setFiles(list) {
  files = Array.from(list);
  $("filename").textContent =
    files.length > 1
      ? "已选择 " + files.length + " 份文件"
      : files[0]?.name || "点此选择，或拖入音视频文件";
}
function reset() {
  setFiles([]);
  $("links").value = "";
  $("file").value = "";
  $("inputerr").textContent = "";
}
$("file").onchange = () => setFiles($("file").files);
$("filepane").ondragover = (e) => {
  e.preventDefault();
  $("filepane").classList.add("drag");
};
$("filepane").ondragleave = () => $("filepane").classList.remove("drag");
$("filepane").ondrop = (e) => {
  e.preventDefault();
  $("filepane").classList.remove("drag");
  setFiles(e.dataTransfer.files);
};
$("links").onkeydown = (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) $("submit").requestSubmit();
};
$("submit").onsubmit = async (e) => {
  e.preventDefault();
  if (pending) return;
  pending = true;
  $("start").disabled = true;
  $("inputerr").textContent = "";
  const ids = [],
    lang = $("lang").value;
  try {
    if (mode === "link") {
      if (!$("links").value.trim()) throw Error("请先粘贴一条视频链接。");
      ids.push(
        ...(
          await api("links", "POST", {
            text: $("links").value,
            lang,
            analyze: $("autoAnalyze").checked,
          })
        ).ids,
      );
    } else {
      if (!files.length || files.length > 6) throw Error("每次请选择 1 至 6 份音视频文件。");
      if (files.some((f) => f.size > limit * 1048576))
        throw Error("单个文件不能超过 " + limit + " MB。");
      for (const f of files) {
        $("start").querySelector("span").textContent =
          "上传中 " + (ids.length + 1) + " / " + files.length;
        ids.push(
          ...(
            await api(
              "upload?name=" +
                encodeURIComponent(f.name) +
                "&lang=" +
                lang +
                "&analyze=" +
                $("autoAnalyze").checked,
              "POST",
              f,
              true,
            )
          ).ids,
        );
      }
    }
    reset();
    await refresh();
    choose(ids[0]);
  } catch (e) {
    $("inputerr").textContent = e.message;
    if (ids.length) {
      setFiles(files.slice(ids.length));
      await refresh();
    }
  } finally {
    pending = false;
    $("start").disabled = false;
    $("start").querySelector("span").textContent = "开始转写";
  }
};
function list() {
  let sig = JSON.stringify([current, items]);
  if (sig === version) return;
  version = sig;
  $("total").textContent = items.length;
  $("tasks").replaceChildren();
  if (!items.length) $("tasks").append(node("div", "还没有转写任务", "empty"));
  for (const j of items) {
    let b = node("button", "", "task " + j.state + (j.id === current ? " active" : ""));
    b.onclick = () => choose(j.id);
    b.title = j.title;
    const info = node("small", ""),
      st =
        j.analysis === "running"
          ? "分析中"
          : j.state === "running"
            ? Math.floor(j.progress * 100) + "%"
            : j.status;
    info.append(
      node("span", j.site + (j.duration ? " · " + format(j.duration) : "")),
      node("em", st),
    );
    b.append(node("b", j.title), info);
    $("tasks").append(b);
  }
}
function choose(id) {
  window.reviewDesk?.reset(false);
  $("shade").click();
  current = id;
  job = null;
  renderKey = "";
  $("query").value = "";
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  show("compose", !id);
  show("detail", false);
  list();
  window.scrollTo(0, 0);
  if (id) load(id);
  else if (mode === "link") $("links").focus();
}
function paint() {
  if (!job) return;
  const q = $("query").value.trim().toLowerCase(),
    key = current + ":" + job.state + ":" + job.rows.length + ":" + q;
  if (key === renderKey) return;
  renderKey = key;
  $("rows").replaceChildren();
  let count = 0;
  for (const row of job.rows) {
    if (!row.text.toLowerCase().includes(q)) continue;
    count++;
    const line = node("div", "", "line"),
      b = node("button", format(row.start));
    line.dataset.start = row.start;
    line.dataset.end = row.end;
    if (job.frames) {
      const view = node("button", "查帧", "checkFrame");
      view.onclick = () => window.reviewDesk.seek(row.start);
      b.append(document.createElement("br"));
      line.append(b, node("span", row.text), view);
    }
    b.onclick = () => {
      audio.currentTime = row.start;
      audio.play().catch(() => toast("音频暂不可用。"));
    };
    if (!job.frames) line.append(b, node("span", row.text));
    $("rows").append(line);
  }
  $("count").textContent = count + " 段";
  if (!count)
    $("rows").append(
      node(
        "div",
        q ? "没有匹配的内容" : job.error ? "暂无转写内容" : "识别完成的段落会显示在这里。",
        "empty",
      ),
    );
}
$("query").oninput = paint;
audio.ontimeupdate = () =>
  document
    .querySelectorAll(".line")
    .forEach((el) =>
      el.classList.toggle(
        "playing",
        audio.currentTime >= Number(el.dataset.start) && audio.currentTime < Number(el.dataset.end),
      ),
    );
async function load(id) {
  try {
    const j = await api("jobs/" + id);
    if (current !== id || !active) return;
    job = j;
    window.reviewDesk?.update(j);
    show("detail", true);
    $("title").textContent = j.title;
    $("meta").textContent = [
      j.site,
      j.duration ? format(j.duration) : "",
      j.state === "running" ? "处理中" : j.status,
      new Date(j.created * 1000).toLocaleTimeString("zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    ]
      .filter(Boolean)
      .join("   ·   ");
    const done = j.state === "done";
    show("progress", !done && !j.error);
    show("problem", !!j.error);
    show("retry", j.retryable);
    $("explain").textContent = j.error;
    $("stage").textContent = j.status;
    $("percent").textContent = Math.floor(j.progress * 100) + "%";
    document.querySelector("progress").value = j.progress;
    const base = "/api/jobs/" + id + "/";
    show("player", j.playable);
    if (j.playable && audio.getAttribute("src") !== base + "audio") audio.src = base + "audio";
    for (const [el, path, yes] of [
      ["txt", "txt", done && j.rows.length],
      ["srt", "srt", done && j.rows.length],
      ["m4a", "audio", j.playable],
      ["video", "video", j.media],
    ]) {
      show(el, yes);
      $(el).href = base + path;
      if (el === "m4a") $(el).download = j.title + ".m4a";
    }
    show("copy", j.rows.length > 0);
    paint();
  } catch (e) {
    if (active) toast(e.message);
  }
}
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(job.rows.map((r) => r.text).join("\n"));
    toast("全文已复制");
  } catch {
    toast("浏览器未授权，请选择原文复制。");
  }
};
$("retry").onclick = async () => {
  const id = current;
  $("retry").disabled = true;
  try {
    const result = await api("jobs/" + id + "/retry", "POST");
    if (current === id) choose(result.ids[0]);
    await refresh();
  } catch (e) {
    toast(e.message);
  } finally {
    $("retry").disabled = false;
  }
};
$("another").onclick = () => {
  tab("link");
  choose(null);
};
$("remove").onclick = () => {
  const id = current;
  ask("删除这项任务？", "任务会立即停止，已保存的云端文件和转写内容也会删除。", async () => {
    await api("jobs/" + id, "DELETE");
    choose(null);
    await refresh();
  });
};
let round = 0;
async function refresh() {
  const stamp = ++round;
  clearTimeout(timer);
  try {
    const data = await api("jobs");
    if (stamp !== round) return;
    if (!active) {
      active = true;
      show("gate", false);
      show("workspace", true);
      show("compose", true);
      show("detail", false);
    }
    window.reviewDesk?.configure(data.provider);
    items = data.jobs;
    limit = data.maxMB;
    $("limit").textContent =
      "每次最多 15 条链接或 6 个文件，单条不超过 " + limit + " MB、" + data.minutes + " 分钟。";
    list();
    if (current && !items.some((i) => i.id === current)) choose(null);
    if (current && (!job || job.analysis === "running" || !["done", "failed"].includes(job.state)))
      await load(current);
  } catch (e) {
    if (active) toast("连接中断，正在重连。");
    else {
      show("gate", true);
    }
  } finally {
    if (active && stamp === round)
      timer = setTimeout(
        refresh,
        items.some((i) => i.analysis === "running" || !["done", "failed"].includes(i.state))
          ? 1800
          : 15000,
      );
  }
}
window.addEventListener("DOMContentLoaded", refresh);
