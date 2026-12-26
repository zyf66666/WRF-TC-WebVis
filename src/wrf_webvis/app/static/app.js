"use strict";
const $ = (id) => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem("webvis");
if (location.hash) {
  sessionStorage.setItem("webvis", key);
  history.replaceState(null, "", "/");
}
let info,
  items = [],
  job = null,
  allCards = [],
  urls = [];
// A missing entry allows an initial default. An empty choice requires user input.
const timeChoices = new Map();
let renderedAxis, manualReference, editing;
function setParent(card) {
  editing = card;
  $("fullHash").checked = card?.provenance?.mode === "sha256";
  $("fullHash").disabled = $("fullHash").checked;
  visible("editing", !!card);
  $("editLabel").textContent = card ? "重画 " + card.id.slice(0, 8) + " · 原图将保留" : "";
}
const buildLabel = (entry) => entry.version
  ? "v" + entry.version + (entry.build_id ? " · " + entry.build_id.slice(0, 8) : "")
  : "版本未知";
const kind = () => $("kind").value;
const label = (k) =>
  [...$("kind").options].find((o) => o.value === k)?.textContent || k;
const visible = (id, v) => ($(id).hidden = !v);
const node = (tag, t = "") => {
  const el = document.createElement(tag);
  el.textContent = t;
  return el;
};
function say(t, error = false) {
  $("message").className = error ? "" : "ok";
  $("message").textContent = t;
}
async function request(path, data, blob = false) {
  const r = await fetch("/api/" + path, {
    method: data ? "POST" : "GET",
    headers: { "X-WebVis": key || "", "Content-Type": "application/json" },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    const err = Error(e.detail || r.statusText);
    if (r.status === 409 && Array.isArray(e.omitted)) err.report = e;
    throw err;
  }
  return blob ? await r.blob() : await r.json();
}
async function save(path, name, data = null) {
  const a = node("a");
  a.href = URL.createObjectURL(await request(path, data, true));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
async function exportBoard() {
  try {
    await save("export", "WRF-TC-WebVis.zip");
    say("已导出全部图卡。");
  } catch (err) {
    const report = err.report;
    if (!report?.available || !report.omitted.length) throw err;
    const ids = report.omitted.map((c) => c.id);
    const list = report.omitted.map((c) => c.id.slice(0, 8) + " · " + c.reason);
    if (!confirm("跳过 " + ids.length + " 张损坏图卡，导出其余 " +
        report.available + " 张？ZIP 内附遗漏清单 omitted.json。\n" + list.slice(0, 6).join("\n"))) {
      say("已取消导出，原看板不变。");
      return;
    }
    await save("export", "WRF-TC-WebVis.zip", { omit: ids });
    say("已导出正常图卡，遗漏清单见 omitted.json。");
  }
}
function bind(el, fn) {
  el.onclick = async (e) => {
    try {
      await fn(e);
    } catch (err) {
      say(err.message, true);
    }
  };
}
function button(text, fn) {
  const b = node("button", text);
  b.type = "button";
  bind(b, fn);
  return b;
}
function modal(title, ...children) {
  $("title").textContent = title;
  $("content").replaceChildren(...children);
  $("modal").showModal();
}
function options(el, choices) {
  el.replaceChildren(...choices.map(([v, t]) => new Option(t, v)));
}
const number = (id) => Number($(id).value);
const selected = () => items.filter((it) => it.enabled);
const short = (t) => t.replace("T", " ");
const multiple = () =>
  ["horizontal", "track", "time_series", "custom_code"].includes(kind());
const active = () => selected().slice(0, multiple() ? 6 : 1);
const needsTime = () => !$("times").hidden && kind() !== "custom_code";
const sourceKey = ({ path, domain }) => JSON.stringify([path, domain]);
function within(it) {
  return it.s.records.filter(
    (r) => (!it.start || r.date >= it.start) && (!it.end || r.date <= it.end),
  );
}
function updateTimes() {
  const grids = active().map((it) => it.s);
  visible("comparison", kind() !== "custom_code" && grids.some((s) => s.projection) &&
    grids.some((s) => s.dx !== grids[0].dx || s.dy !== grids[0].dy));
  const el = $("time"),
    axis = $("axis").value,
    records = active().map(within);
  const groups = records.map((rs) =>
    rs.filter((r) => r[axis] != null).map((r) => String(r[axis])),
  );
  const times = (groups[0] || []).filter((v) =>
    groups.every((g) => g.includes(v)),
  );
  let chosen = timeChoices.get(axis);
  const previous = timeChoices.get(renderedAxis);
  if (chosen === undefined && renderedAxis !== axis && previous !== undefined) {
    const matching = records.map((rs) =>
      rs.find((r) =>
        r[renderedAxis] != null && String(r[renderedAxis]) === previous,
      )?.[axis],
    );
    chosen =
      matching[0] != null && matching.every((v) => v === matching[0])
        ? String(matching[0])
        : "";
  }
  if (chosen === undefined) chosen = times[0];
  else if (!times.includes(chosen)) chosen = "";
  if (chosen !== undefined) timeChoices.set(axis, chosen);
  renderedAxis = axis;
  const choices = times.map((v) => [
    v,
    axis === "elapsed" ? "T + " + Number(v) / 60 + " 分钟" : short(v),
  ]);
  if (!chosen)
    choices.unshift([
      "",
      times.length ? "请重新选择共同输出时次" : "无共同输出时次",
    ]);
  options(el, choices);
  el.value = chosen || "";
}
function setRef() {
  const f = $("field").value;
  visible("reference", f === "theta_anomaly" || f === "shear");
  visible("hei", f === "theta_anomaly");
  const el = $("ref");
  const choices = items.map((it) => [
    sourceKey(it),
    it.s.label + " · " + it.s.dx / 1000 + " km",
  ]);
  const available = (key) => choices.some(([value]) => value === key);
  if (manualReference !== undefined && !available(manualReference)) {
    manualReference = "";
    choices.unshift(["", "请重新选择环境参考域"]);
  }
  const prior = available(el.value) ? el.value : choices[0]?.[0];
  options(el, choices);
  const limit = (it) =>
    Math.min((it.s.shape[0] - 1) * it.s.dy, (it.s.shape[1] - 1) * it.s.dx) /
    2000;
  const first = active()[0];
  const candidates = items
    .filter(
      (it) =>
        it.path === first?.path &&
        limit(it) >= number("outer") &&
        ["P", "PB", "U", "V", "T", "PH", "PHB"].every((k) =>
          it.s.fields.includes(k),
        ),
    )
    .sort((a, b) => Math.max(a.s.dx, a.s.dy) - Math.max(b.s.dx, b.s.dy));
  const suggested = candidates[0];
  el.value = manualReference ?? (suggested ? sourceKey(suggested) : prior ?? "");
  $("range").textContent = suggested
    ? "推荐 " + suggested.domain + "，运行时复查逐时中心与完整环带。"
    : "没有满足原范围的候选域，请核对参考域和环带。";
}
function controls() {
  const k = kind(),
    code = k === "custom_code",
    basic = ["horizontal", "time_series"].includes(k);
  const sec = [
    "time_radius",
    "time_height",
    "radius_height",
    "time_azimuth",
    "height_azimuth",
  ].includes(k);
  visible("code", code);
  visible("normal", !code);
  visible("fields", basic || sec);
  visible(
    "times",
    ![
      "track",
      "time_series",
      "time_radius",
      "time_height",
      "time_azimuth",
    ].includes(k),
  );
  visible("rad", !["track", "time_series"].includes(k));
  visible(
    "lev",
    ["budget", "agradient", "time_radius", "time_azimuth"].includes(k),
  );
  $("scope").textContent = multiple()
    ? "使用勾选的试验，最多六组。"
    : "使用首个勾选的试验。";
  if (k === "budget")
    $("scope").textContent += " 研究性用途。缺少边界层倾向时仅计算四项和，残差不能直接解释为摩擦。";
  if (k === "agradient")
    $("scope").textContent += " 研究性用途。超梯度力不能直接当作径向加速度。";
  const fields = basic
    ? [
        ["speed10", k === "horizontal" ? "10 m 风速" : "全域最大 10 m 风速"],
        ["pressure", k === "horizontal" ? "气压" : "中心气压"],
      ]
    : sec
      ? [
          ["speed", "水平风速"],
          ["tangential", "切向风"],
          ["w", "垂直速度"],
        ]
      : [];
  if (k === "horizontal")
    fields.push(["theta_anomaly", "位温异常"], ["shear", "200–850 hPa 风切变"]);
  options($("field"), fields);
  setRef();
  updateTimes();
}
function pick(label, initial, update, opts) {
  const l = node("label", label),
    el = node("select");
  options(el, opts);
  el.value = initial;
  el.onchange = () => {
    update(el.value);
    updateTimes();
  };
  l.append(el);
  return l;
}
async function preview(it) {
  const rs = it.s.records,
    sel = node("select"),
    canvas = node("canvas"),
    line = node("p");
  const instruction = "单击气压场指定首猜或修正选中时次的中心，深色代表低压。";
  options(
    sel,
    rs.map((r, i) => [i, short(r.date)]),
  );
  const inRange = within(it),
    axis = $("axis").value,
    time = $("time").value,
    chosen =
      needsTime() && time
        ? inRange.find((r) => r[axis] != null && String(r[axis]) === time)
        : undefined;
  sel.value = String(Math.max(0, rs.indexOf(chosen ?? inRange[0])));
  let map, point;
  let generation = 0;
  const open = () => canvas.isConnected && $("modal").open;
  const ready = () => open() && map?.index === Number(sel.value);
  async function show() {
    const version = ++generation;
    const index = Number(sel.value);
    const current = () =>
      open() && version === generation && index === Number(sel.value);
    map = null;
    point = null;
    apply.disabled = seed.disabled = true;
    canvas.hidden = true;
    line.textContent = "正在加载所选时次的气压场…";
    try {
      const data = await request("preview", { ...descriptor(it), index });
      if (!current()) return;
      map = { ...data, index };
      canvas.height = map.p.length;
      canvas.width = map.p[0].length;
      drawMap();
      canvas.hidden = false;
      line.textContent = instruction;
    } catch (e) {
      if (current()) {
        map = null;
        line.textContent = e.message;
      }
    }
  }
  function drawMap() {
    const ctx = canvas.getContext("2d");
    map.p.forEach((row, i) =>
      row.forEach((v, j) => {
        ctx.fillStyle =
          "rgb(" +
          Math.floor(v * 0.82) +
          "," +
          (48 + Math.floor(v * 0.75)) +
          "," +
          (95 + Math.floor(v * 0.55)) +
          ")";
        ctx.fillRect(j, canvas.height - 1 - i, 1, 1);
      }),
    );
  }
  sel.onchange = show;
  canvas.onclick = (e) => {
    if (!ready()) return;
    const rect = canvas.getBoundingClientRect();
    const x = Math.min(
      map.shape[1] - 1,
      Math.floor(((e.clientX - rect.left) * canvas.width) / rect.width) *
        map.step,
    );
    const y =
      Math.max(
        0,
        canvas.height -
          1 -
          Math.floor(((e.clientY - rect.top) * canvas.height) / rect.height),
      ) * map.step;
    point = { x, y };
    drawMap();
    const ctx = canvas.getContext("2d");
    ctx.strokeStyle = "#ff7040";
    ctx.lineWidth = Math.max(1, canvas.width / 200);
    ctx.beginPath();
    ctx.arc(
      x / map.step + 0.5,
      canvas.height - y / map.step - 0.5,
      canvas.width / 35,
      0,
      2 * Math.PI,
    );
    ctx.stroke();
    line.textContent = "已选择 x = " + x + "，y = " + y;
    apply.disabled = seed.disabled = false;
  };
  const apply = button("将此格点设为中心", () => {
    if (!ready() || !point) return;
    const record = rs[map.index];
    const chosen = within(it).indexOf(record);
    if (chosen < 0) {
      line.textContent = "该时次在所选时段之外";
      return;
    }
    it.corrections = {
      ...it.corrections,
      [chosen]: { ...point, exact: true, date: record.date },
    };
    $("modal").close();
    renderSources();
  });
  const seed = button("设为首时次搜索起点", () => {
    if (!ready() || !point) return;
    if (rs[map.index] !== within(it)[0]) {
      line.textContent = "请先选择起始时次";
      return;
    }
    it.seed = point;
    $("modal").close();
    renderSources();
  });
  modal("定位与逐时修正", sel, line, canvas, apply, seed);
  await show();
}
function renderSources() {
  $("sources").replaceChildren();
  items.forEach((it, i) => {
    const s = it.s,
      d = node("div");
    d.className = "source";
    const l = node("label"),
      cb = node("input");
    cb.type = "checkbox";
    cb.checked = it.enabled;
    cb.onchange = () => {
      it.enabled = cb.checked;
      updateTimes();
      setRef();
    };
    l.append(cb, node("strong", s.label));
    const head = node("div");
    head.className = "line";
    const remove = button("移出", () => {
      items.splice(i, 1);
      renderSources();
    });
    remove.className = "link";
    head.append(l, remove);
    d.append(head);
    const meta = node(
      "div",
      s.dx / 1000 +
        " × " +
        s.dy / 1000 +
        " km · " +
        s.shape.slice().reverse().join(" × ") +
        " · " +
        s.records.length +
        " 时次",
    );
    meta.className = "hint";
    d.append(meta);
    if (it.recommended)
      d.append(node("small", "推荐分析域 · 按范围和格距初筛"));
    if (it.seed || Object.keys(it.corrections || {}).length)
      d.append(node("p", "已指定目标或修订中心"));
    const details = node("details");
    details.append(node("summary", "时段、目标和变量预检"));
    const ts = s.records.map((r) => [r.date, short(r.date)]);
    details.append(
      pick(
        "从",
        it.start || ts[0][0],
        (v) => {
          it.start = v;
          it.corrections = {};
          it.seed = null;
        },
        ts,
      ),
      pick(
        "至",
        it.end || ts.at(-1)[0],
        (v) => {
          it.end = v;
        },
        ts,
      ),
    );
    const cadence = node("label", "已知输出间隔 · 秒，留空不推断缺测"),
      n = node("input");
    n.type = "number";
    n.min = 0;
    n.value = it.cadence || "";
    n.onchange = () => (it.cadence = +n.value || null);
    cadence.append(n);
    details.append(cadence);
    details.append(
      pick("定位", it.method || "min", (v) => (it.method = v), [
        ["min", "气压极小值 + 连续跟踪"],
        ["pcc", "原版 Bezier PCC · 大方格网"],
      ]),
    );
    details.append(
      button("地图点选 / 修正", () => preview(it)),
      button("重置", () => {
        it.seed = null;
        it.corrections = {};
        renderSources();
      }),
    );
    if (s.projection)
      details.append(
        button("输入经纬度", () => {
          const raw = prompt("初始经度,纬度，例如 116.1,19.3");
          if (!raw) return;
          const parts = raw.split(/[,， ]+/).map(Number);
          if (parts.length !== 2 || parts.some((v) => !Number.isFinite(v)))
            throw Error("需输入经度和纬度");
          it.seed = { lon: parts[0], lat: parts[1] };
          renderSources();
        }),
      );
    details.append(
      node("p", s.warnings.join(" · ")),
      node(
        "small",
        "起报 " +
          (s.origin || "未知") +
          " · " +
          s.nz +
          " 层 · 投影 " +
          s.projection,
      ),
      node("p", s.fields.join(" · ")),
    );
    d.append(details);
    $("sources").append(d);
  });
  setRef();
  updateTimes();
}
function descriptor(it) {
  const { s, enabled, recommended, ...rest } = it;
  return rest;
}
async function scanSources(args) {
  const groups = await request("scan", args),
    radius = number("radius");
  const eligible = groups.filter(
    (s) =>
      Math.min((s.shape[0] - 1) * s.dy, (s.shape[1] - 1) * s.dx) / 2000 >=
        radius && ["U10", "V10"].every((k) => s.fields.includes(k)),
  );
  const rec = eligible.sort(
    (a, b) => Math.max(a.dx, a.dy) - Math.max(b.dx, b.dy),
  )[0];
  return groups.map((s) => ({
    ...args,
    path: s.source,
    s,
    domain: s.domain,
    enabled: groups.length === 1 || s === rec,
    recommended: s === rec && groups.length > 1,
  }));
}
async function add(args) {
  const scanned = await scanSources(args);
  for (const it of scanned)
    if (!items.some((o) => sourceKey(o) === sourceKey(it))) items.push(it);
  renderSources();
}
async function demo() {
  const res = await request("demo", {});
  const examples = [];
  for (const path of res.paths) examples.push(...(await scanSources({ path })));
  items = examples;
  setParent(null);
  timeChoices.clear();
  renderedAxis = undefined;
  manualReference = undefined;
  renderSources();
  say("已载入合成样例。两组分别保留 7 和 3 个时次。");
}
async function jobRun(req) {
  $("run").disabled = true;
  visible("cancel", true);
  try {
    for (;;) {
      job = (await request("jobs", req)).job;
      let out;
      do {
        await new Promise((resolve) => setTimeout(resolve, 400));
        out = await request("jobs/" + job);
        if (out.status === "running")
          say(
            out.total
              ? "已下载 " + ((100 * out.received) / out.total).toFixed(1) + "%"
              : "正在本机处理…",
          );
      } while (out.status === "running");
      if (out.status === "error") throw Error(out.detail);
      if (out.status === "confirm" && out.source) {
        if (!confirm(out.detail + "\n是否使用本次输入生成新图？原图保留。")) {
          say("已取消重画，原图保留。");
          return;
        }
        req.accept_source = out.token;
        continue;
      }
      if (out.status === "confirm") {
        const msg =
          (out.ring ? "参考环带外半径" : "分析半径") +
          " " +
          out.requested +
          " km 超出覆盖范围。" +
          (out.affected || []).slice(0, 5).join(" ") +
          "\n是否采用" +
          (out.ring ? "外半径 " : " ") +
          out.limit +
          " km？此调整会改变分析范围。";
        if (!confirm(msg)) {
          say("已保留原参数，本次未出图。");
          return;
        }
        req[out.ring ? "accept_outer" : "accept_radius"] = out.limit;
        continue;
      }
      if (out.path) {
        $("path").value = out.path;
        say("下载校验完成，可检查并添加。");
        return;
      }
      if (req.redraw_of && req.redraw_of === editing?.id && out.id) setParent(out);
      await refresh();
      say(out.redraw ? out.redraw.detail + " 已另存新图。" : "已保存图件和参数。");
      return;
    }
  } finally {
    job = null;
    visible("cancel", false);
    $("run").disabled = false;
  }
}
async function run() {
  if (job) return;
  const req = {
    kind: kind(),
    axis: $("axis").value,
    radius: number("radius"),
    level: number("level"),
    field: $("field").value,
    inputs: active().map(descriptor),
    verification: $("fullHash").checked ? "sha256" : "quick",
    ...(editing ? { redraw_of: editing.id } : {}),
  };
  if (!req.inputs.length) throw Error("请先添加并勾选一个试验");
  if (needsTime()) {
    const time = $("time").value;
    if (!time) throw Error("请选择共同输出时次");
    req.time = req.axis === "elapsed" ? Number(time) : time;
  }
  if (!$("reference").hidden) {
    const reference = items.find((it) => sourceKey(it) === $("ref").value);
    if (!reference) throw Error("请选择环境参考域");
    Object.assign(req, {
      inner: number("inner"),
      outer: number("outer"),
      height: number("height"),
      reference: descriptor(reference),
    });
  }
  if (kind() === "custom_code") {
    if (
      !confirm(
        "代码将以你的本机账户权限执行，可以访问文件。确认运行这段可信代码？",
      )
    )
      return;
    req.trusted = true;
    req.custom_code = $("editor").value;
  }
  await jobRun(req);
}
async function restore(c) {
  const req = c.request;
  const restored = [];
  for (const it of [...req.inputs, ...(req.reference ? [req.reference] : [])]) {
    if (restored.some((a) => sourceKey(a) === sourceKey(it))) continue;
    const enabled = req.inputs.includes(it);
    try {
      const groups = await request("scan", it);
      const s = it.domain == null && groups.length === 1
        ? groups[0] : groups.find((s) => s.domain === it.domain);
      if (!s) throw Error("原分析网格已不可用：" + it.domain);
      restored.push({ ...it, domain: s.domain, s, enabled });
    } catch (e) {
      if (enabled) throw e;
    }
  }
  items = restored;
  setParent(c);
  timeChoices.clear();
  renderedAxis = undefined;
  const hasEnvironment = c.kind === "horizontal" && ["theta_anomaly", "shear"].includes(req.field);
  const reference = req.reference ?? (hasEnvironment ? req.inputs[0] : undefined);
  manualReference = reference ? sourceKey(reference) : undefined;
  $("kind").value = c.kind;
  $("axis").value = req.axis || "elapsed";
  controls();
  for (const id of ["level", "radius", "inner", "outer", "height", "field"])
    if (req[id] != null) $(id).value = req[id];
  if (needsTime()) timeChoices.set($("axis").value, String(req.time ?? ""));
  renderSources();
  if (req.custom_code) $("editor").value = req.custom_code;
  const missing = [];
  if (needsTime() && !$("time").value) missing.push("共同输出时次");
  if (!$("reference").hidden && manualReference === "") missing.push("环境参考域");
  if (missing.length)
    say("原图的" + missing.join("和") + "不可用，请重新选择。", true);
  else if (c.provenance?.schema !== 1)
    say("来源未验证。已载入旧图设置，运行前需要确认当前数据。", true);
  else say("已载入原设置。运行时会重新核对来源并生成新图。");
  $("kind").scrollIntoView({ block: "center" });
}
async function imageFor(c) {
  if (!c.imageURL) {
    c.imageURL = URL.createObjectURL(
      await request("cards/" + c.id + "/figure.png", null, true),
    );
    urls.push(c.imageURL);
  }
  const img = node("img");
  img.alt = label(c.kind);
  img.src = c.imageURL;
  return img;
}
async function display(c) {
  const head = node("div"),
    tools = node("div");
  head.className = "line";
  tools.className = "tools";
  head.append(node("h2", label(c.kind)), tools);
  tools.append(
    button("编辑重画", () => restore(c)),
    button("PNG ↓", () =>
      save("cards/" + c.id + "/figure.png", c.kind + ".png"),
    ),
    button("参数 ↓", () =>
      save("cards/" + c.id + "/manifest.json", c.kind + ".json"),
    ),
  );
  if (c.sources)
    tools.append(
      button("数值 ↓", () =>
        save("cards/" + c.id + "/values.npz", c.kind + ".npz"),
      ),
    );
  const img = await imageFor(c);
  bind(img, () => modal(label(c.kind), img.cloneNode()));
  const meta = node(
    "div",
    (c.sources || [])
      .map(
        (s, i) =>
          String.fromCharCode(65 + i) +
          " · " +
          s.label +
          " · " +
          s.track.length +
          " 时次",
      )
      .join("   /   ") +
      "   " +
      new Date(c.created).toLocaleString(),
  );
  meta.className = "meta";
  $("active").replaceChildren(head, meta, img);
  const source = c.provenance?.schema !== 1 ? "来源未验证"
    : c.provenance.mode === "sha256" ? "已记录 SHA-256" : "已记录文件大小和修改时间";
  const details = node("div", buildLabel(c) + " · " + source +
    (c.redraw ? " · " + c.redraw.detail : ""));
  details.className = "meta";
  details.title = c.build_id || "";
  $("active").append(details);
  if (c.scope?.summary) {
    const summary = node("div", c.scope.summary);
    summary.className = "hint";
    $("active").append(summary);
  }
  if (c.selected_records?.length)
    $("active").append(node("div", "向脚本提供 " + c.selected_records.length +
      " 条所选记录，首条 " + short(c.selected_records[0].date) +
      " · 原生记录号 " + c.selected_records[0].index));
  const research = c.evidence?.summary ||
    (["budget", "agradient"].includes(c.kind) ? "研究性用途。请核对诊断定义和缺项。" : "");
  const warnings = [...new Set([research, ...(c.warnings || [])].filter(Boolean))];
  if (warnings.length) {
    const w = node("div", warnings.slice(0, 8).join("\n"));
    w.className = "warn";
    $("active").append(w);
  }
  if (c.log) $("active").append(node("pre", c.log));
  if (c.environment)
    $("active").append(node("pre", JSON.stringify(c.environment, null, 2)));
}
async function refresh() {
  const entries = await request("cards");
  const broken = entries.filter((c) => c.status === "corrupt");
  allCards = entries.filter((c) => c.status !== "corrupt");
  visible("broken", !!broken.length);
  $("broken").textContent = broken.length
    ? "有 " + broken.length + " 张图卡损坏，原文件已保留。\n" +
      broken.map((c) => c.id + " · " + c.reason).join("\n")
    : "";
  urls.forEach((u) => URL.revokeObjectURL(u));
  urls = [];
  $("total").textContent = allCards.length + " 张图";
  $("cards").replaceChildren();
  visible("empty", !allCards.length);
  visible("active", !!allCards.length);
  if (!allCards.length) return;
  await display(allCards[0]);
  for (const c of allCards) {
    const btn = button("", async () => {
      await display(c);
      $("active").scrollIntoView({ block: "nearest" });
    });
    btn.className = "card";
    btn.append(
      await imageFor(c),
      node(
        "span",
        label(c.kind) + " · " + new Date(c.created).toLocaleTimeString(),
      ),
    );
    $("cards").append(btn);
  }
}
$("scan").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const args = {
      path: $("path").value.trim(),
      origin: $("origin").value || null,
      spacing: {},
    };
    for (const id of ["dx", "dy"])
      if (number(id)) args.spacing[id.toUpperCase()] = number(id);
    await add(args);
    say("已完成文件检查。");
  } catch (err) {
    say(err.message, true);
  }
};
$("kind").onchange = controls;
$("axis").onchange = updateTimes;
$("time").onchange = () => timeChoices.set($("axis").value, $("time").value);
$("outer").onchange = setRef;
$("ref").onchange = () => (manualReference = $("ref").value);
$("field").onchange = () => {
  const shear = $("field").value === "shear";
  $("inner").value = shear ? 150 : 400;
  $("outer").value = shear ? 350 : 500;
  setRef();
};
bind($("run"), run);
bind($("demo"), demo);
bind($("cancel"), () => job && request("jobs/" + job + "/cancel", {}));
bind($("close"), () => $("modal").close());
bind($("quick"), async () => {
  $("kind").value = "horizontal";
  $("radius").value = 24;
  controls();
  await demo();
  await run();
});
bind($("check"), async () => {
  await request("check", { custom_code: $("editor").value });
  say("语法检查通过，未执行脚本。");
});
bind($("example"), () => {
  $("editor").value = info.example;
});
$("editor").oninput = () =>
  localStorage.setItem("webvis-draft", $("editor").value);
bind($("export"), exportBoard);
bind($("stopEdit"), () => {
  setParent(null);
  say("已结束重画。当前设置保留，下一张图将独立保存。");
});
bind($("help"), () =>
  modal(
    "本地使用说明",
    node(
      "p",
      "先载入合成示例，或逐个添加不同试验。一个目录仅放一个试验，可含多个嵌套域。",
    ),
    node(
      "p",
      "对比空间图只取真实共同输出，曲线保留原采样。已知缺测时在试验设置中填写预期间隔。展开试验可选目标和逐时修正。",
    ),
    node(
      "p",
      "看板保存原始路径、数值和脚本。请先检查导出文件再分享。关闭启动终端即可退出。",
    ),
    node("p", "数据位置 " + info.home),
  ),
);
bind($("yagi"), () => {
  const sel = node("select");
  options(
    sel,
    info.yagi.map((f) => [
      f.name,
      f.scheme +
        " · " +
        short(f.time) +
        " · " +
        (f.size / 1e9).toFixed(2) +
        " GB",
    ]),
  );
  const dest = node("input");
  dest.placeholder = info.home + "/Yagi";
  const go = button("下载并核验所选文件", async () => {
    $("modal").close();
    await jobRun({ kind: "download", name: sel.value, dest: dest.value });
  });
  modal(
    "台风摩羯 · 2024",
    node(
      "p",
      "Long Wen · Zenodo 13986793 · CC BY 4.0。按需下载单个 WRF 输出，自动分方案保存。",
    ),
    node("p", "https://zenodo.org/records/13986793"),
    sel,
    node("p", "保存目录"),
    dest,
    go,
  );
});
controls();
(async () => {
  info = await request("info");
  $("runtime").textContent = "本机运行 · " + buildLabel(info) + " · Python " + info.python;
  $("runtime").title = info.build_id || "";
  $("editor").value = localStorage.getItem("webvis-draft") ?? info.example;
  await refresh();
})().catch((e) => say(e.message, true));
