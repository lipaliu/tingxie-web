"use strict";
window.reviewDesk = (() => {
  const film = $("film"),
    still = $("freeze"),
    memo = $("memo"),
    scrub = $("scrub"),
    num = $("frameNum");
  let config = {},
    id = null,
    meta,
    idx,
    frame = 0,
    pane = "",
    tray = "",
    edit = null,
    reportVersion = "",
    timer,
    epoch = 0,
    loading = false,
    badVideo = false,
    selected = null,
    handPicked = false;
  let cache = new Map();
  const route = () => "lab/" + id + "/";
  const asset = () => "/api/" + route();
  const time = (t) => {
    const n = Math.round(t * 1000);
    return format(Math.floor(n / 1000)) + "." + String(n % 1000).padStart(3, "0");
  };
  const button = (s, fn, cls) => {
    let b = node("button", s, cls);
    b.type = "button";
    b.onclick = fn;
    return b;
  };
  const on = (name, fn) => ($(name).onclick = fn);
  function configure(c) {
    if (!c) return;
    if (c.ready !== config.ready || config.personal !== c.personal)
      $("autoAnalyze").checked = c.ready;
    config = c;
    $("autoAnalyze").disabled = !c.ready;
    $("bindApi").textContent = c.ready
      ? (c.personal ? "个人 API" : "团队 API") + " · " + c.model
      : "连接分析 API";
    $("disclose").textContent = c.ready
      ? "开启后，文案、口播和测量数据" +
        (c.vision ? "、代表帧" : "") +
        (c.audio ? "、声音样本" : "") +
        "会发送至 " +
        c.host +
        "。每条视频调用一次分析，再分段校订口播，每段另计一次调用。"
      : "无需密钥即可转写和逐帧批注。连接分析 API 后，可整理分角色口播和观点拆解。";
  }
  function setup() {
    $("personalKey").value = "";
    $("personalModel").value = config.personal ? config.model : "gemini-4-carbon";
    $("keyState").textContent = config.ready
      ? "当前使用 " +
        (config.personal ? "个人" : "团队") +
        "配置 · " +
        config.model +
        " · " +
        config.host
      : "尚未配置，基础功能可以正常使用。";
    $("keyError").textContent = "";
    show("forget", config.personal);
    $("keyPanel").showModal();
  }
  for (const k of ["keySide", "bindApi", "configLab"]) on(k, setup);
  on("dismissKey", () => $("keyPanel").close());
  $("keyPanel").onclose = () => {
    $("personalKey").value = "";
  };
  async function key(d) {
    try {
      configure(await api("lab/key", "POST", d));
      $("keyPanel").close();
      if (job && meta) {
        reportVersion = "";
        report(job);
      }
      toast(d.clear ? "已移除个人配置" : "已保存，生成报告时验证连接。");
    } catch (e) {
      $("keyError").textContent = e.message;
    }
  }
  $("keyForm").onsubmit = (e) => {
    e.preventDefault();
    key({ key: $("personalKey").value.trim(), model: $("personalModel").value.trim() });
  };
  on("forget", () => key({ clear: true }));
  function reset(full) {
    epoch++;
    clearTimeout(timer);
    film.pause();
    film.removeAttribute("src");
    film.load();
    for (const v of cache.values()) if (v.url) URL.revokeObjectURL(v.url);
    cache.clear();
    for (const el of ["freeze", "prevStill", "nextStill"]) $(el).removeAttribute("src");
    for (const el of ["insights", "observations", "currentLine", "signal"]) $(el).replaceChildren();
    id = null;
    idx = meta = null;
    frame = 0;
    pane = tray = reportVersion = "";
    handPicked = badVideo = loading = false;
    selected = edit = null;
    memo.value = "";
    $("study").disabled = false;
    $("addMemo").textContent = "保存批注";
    show("lab", false);
    show("transcriptLab", true);
    show("freeze", false);
    if (full) {
      configure({ ready: false });
      $("keyPanel").close();
      $("personalKey").value = "";
    }
  }
  async function update(j) {
    if (!j.indexed || j.state === "failed") {
      if (id) reset(false);
      return;
    }
    if (id === j.id && meta) {
      report(j);
      if (idx) line();
      return;
    }
    if (loading) return;
    const stamp = epoch;
    id = j.id;
    loading = true;
    try {
      const [data, map] = await Promise.all([
        api(route().slice(0, -1)),
        j.frames ? api(route() + "frames") : Promise.resolve(null),
      ]);
      if (stamp !== epoch || current !== j.id) return;
      meta = data;
      idx = map;
      show("lab", true);
      show("toFilm", !!idx);
      if (idx) {
        film.src = asset() + "play";
        num.max = idx.times.length;
        scrub.max = idx.times.length - 1;
        $("totalFrames").textContent = " / " + idx.times.length;
        $("durationFilm").textContent = time(idx.times.at(-1));
        $("frameRate").textContent = data.picture.fps + " fps";
        draw();
        selectTray("cuts");
        set(0, true);
      }
      for (const [el, ext] of [
        ["downloadHTML", "html"],
        ["downloadMD", "md"],
        ["downloadJSON", "json"],
      ]) {
        $(el).href = asset() + "export/" + ext;
        show(el, job.state === "done");
      }
      open(job.state === "done" ? "report" : idx ? "film" : "text");
      report(job);
    } catch (e) {
      if (stamp === epoch) {
        id = null;
        meta = null;
        toast(e.message);
      }
    } finally {
      if (stamp === epoch) loading = false;
    }
  }
  function open(p) {
    pane = p;
    if (p !== "film") film.pause();
    if (p !== "text") audio.pause();
    for (const [k, v] of [
      ["film", "toFilm"],
      ["report", "toReport"],
      ["text", "toText"],
    ])
      $(v).classList.toggle("active", k === p);
    show("review", p === "film");
    show("summaryLab", p === "report");
    show("transcriptLab", p === "text");
  }
  on("toFilm", () => {
    handPicked = true;
    open("film");
  });
  on("toText", () => {
    handPicked = true;
    open("text");
  });
  on("toReport", () => {
    handPicked = true;
    open("report");
  });
  function nearest(t) {
    let a = idx.times,
      l = 0,
      h = a.length - 1;
    while (l < h) {
      const m = Math.ceil((l + h) / 2);
      if (a[m] <= t + 0.00001) l = m;
      else h = m - 1;
    }
    return l;
  }
  function seek(t) {
    handPicked = true;
    if (idx) {
      open("film");
      set(nearest(t), true);
      $("screen").scrollIntoView({ block: "nearest" });
    } else {
      open("text");
      audio.currentTime = t;
      audio.play().catch(() => toast("无法播放音频"));
    }
  }
  function draw() {
    const canvas = $("wave"),
      ctx = canvas.getContext("2d"),
      w = (canvas.width = 1600),
      h = (canvas.height = 110);
    const levels = meta.sound?.wave || [];
    ctx.fillStyle = "#7991b1";
    for (let i = 0; i < 480; i++) {
      const v = levels[Math.floor((i / 480) * levels.length)] ?? -60;
      const height = Math.max(1, (v + 62) * 1.5);
      ctx.fillRect((w * i) / 480, (h - height) / 2, 2.3, height);
    }
    ctx.fillStyle = "#d46729";
    for (const c of meta.picture.changes)
      ctx.fillRect((c.frame / (idx.times.length - 1 || 1)) * w, 0, 2.5, 15);
    for (const n of meta.notes)
      ctx.fillRect((n.frame / (idx.times.length - 1 || 1)) * w, 95, 4, 14);
  }
  function line() {
    const t = idx.times[frame],
      rows = job?.rows || [];
    const row = rows.find((x) => x.start <= t && x.end > t);
    $("currentLine").textContent = row
      ? row.text
      : job.state === "running"
        ? "正在识别口播…"
        : "该帧没有对应口播。";
  }
  function set(n, pause) {
    if (pause && n !== 0) handPicked = true;
    if (!idx) return;
    frame = Math.min(idx.times.length - 1, Math.max(0, Math.round(n) || 0));
    if (pause) {
      film.pause();
      audio.pause();
    }
    const t = idx.times[frame],
      amp = meta.levels[Math.floor(t * 10)],
      delta = idx.scores[frame];
    scrub.value = frame;
    if (document.activeElement !== num || pause) num.value = frame + 1;
    $("before").disabled = frame === 0;
    $("after").disabled = frame === idx.times.length - 1;
    $("frameLabel").textContent = "第 " + (frame + 1) + " 帧";
    $("screenTime").textContent = time(t);
    $("saveStill").href = asset() + "still/" + frame;
    $("saveStill").download = "frame-" + (frame + 1) + ".jpg";
    $("signal").textContent =
      "亮度 " +
      idx.light[frame] +
      "%　帧差 " +
      delta +
      "%" +
      (amp !== undefined ? "　" + amp + " dBFS" : "");
    line();
    if (!pause) return;
    if (memo.value.trim() === "" && edit === null) selected = null;
    if (!badVideo && Number.isFinite(film.duration)) film.currentTime = t;
    const here = frame,
      stamp = epoch;
    show("loadingFrame", true);
    $("loadingFrame").textContent = "读取原帧…";
    show("freeze", false);
    $("compare").style.visibility = "hidden";
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        let url = await photo(here);
        if (frame !== here || stamp !== epoch || !film.paused) return;
        still.src = url;
        show("freeze", true);
        show("loadingFrame", false);
        const pair = await Promise.all([photo(here - 1), photo(here + 1)]);
        if (frame !== here || stamp !== epoch || !film.paused) return;
        ["prevStill", "nextStill"].forEach((el, k) => {
          if (pair[k]) $(el).src = pair[k];
          $(el).style.visibility = pair[k] ? "visible" : "hidden";
        });
        $("compare").style.visibility = "visible";
      } catch (e) {
        if (frame === here && epoch === stamp && film.paused) {
          $("loadingFrame").textContent = "原帧读取失败，点击帧号重试";
          show("loadingFrame", true);
        }
      }
    }, 55);
  }
  async function photo(n) {
    if (n < 0 || n >= idx.times.length) return "";
    if (cache.has(n)) return cache.get(n).pending;
    const stamp = epoch,
      entry = {};
    entry.pending = fetch(asset() + "still/" + n)
      .then(async (r) => {
        if (!r.ok) throw Error();
        const blob = await r.blob();
        if (stamp !== epoch || cache.get(n) !== entry) return "";
        entry.url = URL.createObjectURL(blob);
        return entry.url;
      })
      .catch((e) => {
        if (cache.get(n) === entry) cache.delete(n);
        throw e;
      });
    cache.set(n, entry);
    if (cache.size > 24) {
      let old = cache.keys().next().value;
      let hit = cache.get(old);
      if (hit.url) URL.revokeObjectURL(hit.url);
      cache.delete(old);
    }
    return entry.pending;
  }
  on("prevStill", () => set(frame - 1, true));
  on("nextStill", () => set(frame + 1, true));
  on("before", () => set(frame - 1, true));
  on("after", () => set(frame + 1, true));
  num.onchange = () => set(Number(num.value) - 1, true);
  num.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      num.blur();
      set(Number(num.value) - 1, true);
    }
  };
  scrub.oninput = () => set(+scrub.value, true);
  function play() {
    handPicked = true;
    if (badVideo) {
      if (!job.playable) return toast("原片编码不支持连续播放，仍可单帧查看。");
      if (!audio.paused) return audio.pause();
      audio.currentTime = idx.times[frame];
      audio.play().catch(() => toast("暂时无法播放"));
      return;
    }
    if (!film.paused) {
      film.pause();
      return;
    }
    if (film.ended || frame === idx.times.length - 1) film.currentTime = 0;
    else film.currentTime = idx.times[frame];
    film.play().catch(() => {
      badVideo = true;
      toast("浏览器不支持原片播放，可继续逐帧和回听。");
    });
  }
  on("playFilm", play);
  on("screen", play);
  film.onerror = () => {
    if (id && film.getAttribute("src")) {
      badVideo = true;
      $("playFilm").textContent = "回听";
    }
  };
  film.onplay = () => {
    clearTimeout(timer);
    show("freeze", false);
    show("loadingFrame", false);
    $("playFilm").textContent = "暂停";
    $("compare").style.visibility = "hidden";
  };
  film.ontimeupdate = () => {
    if (idx && !film.paused) set(nearest(film.currentTime), false);
  };
  film.onpause = () => {
    if (idx && !film.seeking && pane === "film") {
      set(nearest(film.currentTime), true);
    }
    $("playFilm").textContent = badVideo ? "回听" : "播放";
  };
  audio.addEventListener("pause", () => {
    if (badVideo && pane === "film") $("playFilm").textContent = "回听";
  });
  audio.addEventListener("play", () => {
    if (badVideo && pane === "film") $("playFilm").textContent = "暂停";
  });
  document.addEventListener("keydown", (e) => {
    if (
      pane !== "film" ||
      !idx ||
      document.querySelector("dialog[open]") ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      e.target.closest("textarea,input,select,[contenteditable]")
    )
      return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      set(frame + (e.key === "ArrowRight" ? 1 : -1), true);
    }
    if (e.key === " " && !e.target.closest("button")) {
      e.preventDefault();
      play();
    }
  });
  function clear() {
    memo.value = "";
    edit = null;
    selected = null;
    $("category").value = "画面";
    $("addMemo").textContent = "保存批注";
  }
  on("resetMemo", clear);
  memo.oninput = () => {
    handPicked = true;
    if (selected === null) selected = frame;
    $("addMemo").textContent = "保存第 " + (selected + 1) + " 帧";
  };
  on("addMemo", async () => {
    if (!memo.value.trim()) return toast("请先填写批注");
    const stamp = epoch;
    $("addMemo").disabled = true;
    try {
      const data = await api(route() + "notes", "POST", {
        id: edit,
        frame: selected ?? frame,
        kind: $("category").value,
        text: memo.value,
      });
      if (stamp !== epoch) return;
      meta.notes = data.notes;
      clear();
      draw();
      selectTray("notes");
      toast("已保存，导出报告可保留批注。");
    } catch (e) {
      toast(e.message);
    } finally {
      $("addMemo").disabled = false;
    }
  });
  async function study() {
    if (!config.ready) return setup();
    if (!config.vision) return toast("当前模型未开启图片输入");
    if (memo.value.trim()) return toast("请先保存当前批注或清空输入框。");
    const n = frame,
      stamp = epoch;
    set(n, true);
    $("study").disabled = true;
    $("study").textContent = "分析中…";
    try {
      const d = await api(route() + "study/" + n, "POST", {});
      if (stamp !== epoch) return;
      const text = [
        "构图 · " + d.composition,
        "转场 · " + d.transition,
        "声音 · " + d.audio,
        "剪辑建议 · " + d.advice,
      ].join("\n");
      if (memo.value.trim()) {
        const a = await api(route() + "notes", "POST", { frame: n, kind: "AI 观察", text });
        if (stamp === epoch) {
          meta.notes = a.notes;
          draw();
          selectTray("notes");
        }
      } else {
        set(n, true);
        memo.value = text;
        selected = n;
        $("category").value = "AI 观察";
        memo.oninput();
        toast("AI 草稿已生成，可编辑后保存。");
      }
    } catch (e) {
      toast(e.message);
    } finally {
      $("study").disabled = false;
      $("study").textContent = "AI 分析此帧";
    }
  }
  on("study", () =>
    !config.ready
      ? setup()
      : ask(
          "分析选中帧？",
          "将当前帧及紧邻画面、附近口播" +
            (config.audio ? "和声音样本" : "") +
            "发送至 " +
            config.host +
            "，消耗一次模型调用。",
          study,
        ),
  );
  function selectTray(k) {
    tray = k;
    const out = $("observations");
    out.replaceChildren();
    for (const [key, label, total] of [
      ["cuts", "转场候选", meta.picture.changes.length],
      ["sound", "声音", meta.sound?.quiet.length],
      ["notes", "批注", meta.notes.length],
    ]) {
      $(key + "Tab").textContent = label + " " + (total ?? "");
      $(key + "Tab").classList.toggle("active", k === key);
    }
    if (k === "cuts") {
      out.append(
        node("p", "按帧差和亮度变化筛选，动作和字幕也可能触发。点时间码核对前后帧。", "brief"),
      );
      for (const c of meta.picture.changes)
        out.append(
          button(
            time(c.time) + "　" + c.kind + "　·　第 " + (c.frame + 1) + " 帧",
            () => set(c.frame, true),
            "chip",
          ),
        );
    } else if (k === "sound") {
      if (!meta.sound) {
        out.append(node("p", "本片无音轨。", "brief"));
        return;
      }
      const a = meta.sound;
      out.append(
        node(
          "p",
          "分析轨峰值 " +
            a.peak +
            " dBFS　平均 " +
            a.rms +
            " dBFS　·　以下片段低于 " +
            a.gate +
            " dBFS，持续至少 0.5 秒。",
          "brief",
        ),
      );
      for (const [from, to] of a.quiet)
        out.append(
          button(
            time(from) + "　低能量 " + (to - from).toFixed(1) + " 秒",
            () => set(nearest(from), true),
            "chip",
          ),
        );
    } else {
      out.append(node("p", "批注随当前任务暂存，退出前请导出。", "brief"));
      for (const a of meta.notes) {
        const box = node("div", "", "note");
        box.append(
          button(time(a.time) + "　·　第 " + (a.frame + 1) + " 帧　" + a.kind, () =>
            set(a.frame, true),
          ),
          button("编辑", () => {
            set(a.frame, true);
            memo.value = a.text;
            selected = a.frame;
            edit = a.id;
            $("category").value = a.kind;
            memo.oninput();
            memo.focus();
          }),
          button("删除", () => {
            const stamp = epoch;
            const path = route() + "notes/" + a.id;
            ask("删除这条批注？", "已导出的报告不受影响。", async () => {
              const x = await api(path, "DELETE");
              if (epoch === stamp) {
                meta.notes = x.notes;
                if (edit === a.id) clear();
                draw();
                selectTray("notes");
              }
            });
          }),
          node("p", a.text),
        );
        out.append(box);
      }
    }
  }
  for (const k of ["cuts", "notes", "sound"]) on(k + "Tab", () => selectTray(k));
  function report(j) {
    let v = [
      j.state,
      j.analysis,
      j.frames,
      config.ready,
      j.report?.thesis,
      j.ai_error,
      j.stage_note,
    ].join("/");
    if (v === reportVersion) return;
    reportVersion = v;
    const r = j.report,
      done = j.state === "done",
      busy = j.analysis === "running";
    for (const el of ["downloadHTML", "downloadMD", "downloadJSON"]) show(el, done);
    $("noticeLab").textContent = j.message || meta.issue || "";
    show("noticeLab", !!$("noticeLab").textContent);
    if (done && !handPicked && pane !== "report" && film.paused && audio.paused && !memo.value)
      open("report");
    const edition = r?.reading;
    const url = asset() + "reading";
    for (const k of ["openEdition", "readerActions", "downloadEdition"]) show(k, done);
    $("openEdition").href = $("readHere").href = url;
    $("readAnalysis").href = url + "#analysis";
    $("downloadEdition").href = $("saveEdition").href = url + "?download=1";
    show("readAnalysis", !!r);
    $("toReport").textContent = busy ? "整理中" : "阅读版";
    $("reportMark").textContent =
      (edition?.byline || j.site) +
      "　 /　" +
      format(j.duration) +
      (edition?.chapters?.length ? "　 ·　" + edition.chapters.length + " 个章节" : "");
    $("thesis").textContent = edition?.headline || j.title;
    $("sourceLab").textContent = r
      ? r.thesis.replace(/\[\[([0-9.]+)\]\]/g, (_, n) => format(+n))
      : busy
        ? "正在整理原话、提问与回答。"
        : "口播整理稿按时间顺序编排，可从章节目录定位原话。";
    $("reportState").textContent = busy
      ? j.stage_note || "正在生成阅读版…"
      : j.ai_error ||
        (!done
          ? "转写完成后即可阅读。"
          : r
            ? edition?.fallbacks
              ? "有 " + edition.fallbacks + " 段保留自动转写，请回听核对。"
              : "已完成。点击拆解中的时间码可返回相应口播段落。"
            : "当前为基础阅读版，生成完整版可加入人物、章节与观点拆解。");
    $("generate").disabled = busy || !done;
    $("generate").textContent = !config.ready
      ? "连接分析 API"
      : busy
        ? "正在整理"
        : r
          ? "重新生成"
          : "生成完整阅读版";
    const box = $("insights");
    box.replaceChildren();
    if (edition?.chapters?.length) {
      box.append(node("h3", "按章节阅读"));
      for (let i = 0; i < edition.chapters.length; i++) {
        const [start, , heading] = edition.chapters[i];
        const a = node("a", format(start) + "　" + heading, "chapterLink");
        a.target = "_blank";
        a.rel = "noopener";
        a.href = url + "#s" + i;
        box.append(a);
      }
    }
  }
  on("generate", () => {
    if (!config.ready) return setup();
    const stamp = epoch;
    let calls = 1,
      size = 0,
      count = 0;
    for (const row of job.rows) {
      if (!count || size + row.text.length > 3600 || count >= 240) {
        calls++;
        size = 0;
        count = 0;
      }
      size += row.text.length;
      count++;
    }
    ask(
      "生成完整阅读版？",
      "将文案、口播原文、测量数据" +
        (config.vision ? "、选帧" : "") +
        (config.audio ? "、声音样本" : "") +
        "发送至 " +
        config.host +
        "。预计调用 " +
        calls +
        " 次，包含全片分析及分段口播校订。",
      async () => {
        if (stamp !== epoch) return;
        await api(route() + "generate", "POST", {});
        if (stamp !== epoch) return;
        await load(id);
        await refresh();
      },
    );
  });
  return { configure, reset, update, seek };
})();
