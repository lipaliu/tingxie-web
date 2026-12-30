// Runs inside a downloaded report. No network, analytics or persistent storage.
(() => {
  const el = (id) => document.getElementById(id);
  const times = JSON.parse(el("timeline").content.textContent);
  const video = el("original"),
    panel = el("player"),
    selector = el("selectVideo"),
    status = el("videoStatus"),
    seek = el("inputFrame");
  let fileURL = "",
    frame = 0,
    origin = null;
  function at(t) {
    let a = 0,
      b = times.length - 1;
    while (a < b) {
      const mid = Math.ceil((a + b) / 2);
      if (times[mid] <= t + 0.000001) a = mid;
      else b = mid - 1;
    }
    return a;
  }
  function label(i) {
    frame = i;
    const ms = Math.round(times[i] * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    el("timestamp").textContent =
      pad(Math.floor(ms / 3600000)) +
      ":" +
      pad(Math.floor(ms / 60000) % 60) +
      ":" +
      pad(Math.floor(ms / 1000) % 60) +
      "." +
      String(ms % 1000).padStart(3, "0");
    if (document.activeElement !== seek) seek.value = i + 1;
    el("stepBack").disabled = i === 0;
    el("stepForward").disabled = i === times.length - 1;
  }
  function go(i) {
    if (!Number.isFinite(i)) return;
    video.pause();
    i = Math.max(0, Math.min(times.length - 1, Math.round(i)));
    const start = times[i],
      end = times[i + 1] ?? video.duration;
    // Seek inside the presentation interval to avoid browser rounding at boundaries.
    video.currentTime = Math.min(
      video.duration,
      start + Math.max(0, Math.min(0.025, (end - start) / 2)),
    );
    label(i);
    seek.value = i + 1;
  }
  function fail(text) {
    panel.hidden = true;
    document.body.classList.remove("hasVideo");
    status.textContent = text;
  }
  selector.onchange = () => {
    const file = selector.files[0];
    if (!file) return;
    fail("正在核对原片…");
    if (fileURL) URL.revokeObjectURL(fileURL);
    video.src = fileURL = URL.createObjectURL(file);
  };
  video.onerror = () => fail("此浏览器无法播放该文件。可换用兼容浏览器或在听写台逐帧查看。");
  video.onloadedmetadata = () => {
    if (
      !Number.isFinite(video.duration) ||
      Math.abs(video.duration - times.at(-1)) > Math.max(1, 3 * (times.at(-1) - times.at(-2) || 0))
    ) {
      video.pause();
      fail("视频时长与索引不符，请选择生成此报告的同一份原片。");
      return;
    }
    panel.hidden = false;
    document.body.classList.add("hasVideo");
    status.textContent =
      "已载入。点击下文「看原片」即可定位。浏览器按时间码预览，精确帧图请在听写台核对。";
    go(0);
  };
  video.ontimeupdate = () => {
    if (!video.seeking) label(at(video.currentTime));
  };
  el("stepBack").onclick = () => go(frame - 1);
  el("stepForward").onclick = () => go(frame + 1);
  seek.onchange = () => go(+seek.value - 1);
  seek.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      seek.blur();
    }
  };
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-seek]");
    if (!b || panel.hidden) return;
    origin = b;
    el("returnPoint").hidden = false;
    go(at(Number(b.dataset.seek)));
    panel.scrollIntoView({ block: "center" });
  });
  el("returnPoint").onclick = () => {
    video.pause();
    if (origin) {
      origin.focus({ preventScroll: true });
      origin.scrollIntoView({ block: "center" });
    }
  };
})();
