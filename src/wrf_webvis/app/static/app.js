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
const halfWidth = (s) => Math.min((s.shape[0] - 1) * s.dy, (s.shape[1] - 1) * s.dx) / 2000;
const bySpacing = (a, b) => Math.max(a.dx, a.dy) - Math.max(b.dx, b.dy);
function spacingText({ dx, dy }) {
  if (!dx || !dy) return "格距未知";
  const metres = dx === dy ? [dx] : [dx, dy];
  return metres.map((value) => value / 1000).join(" × ") + " km";
}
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
  setRef();
}
function targetDates() {
  const time = $("time").value, axis = $("axis").value;
  if (!time) return [];
  const dates = active().map((it) => within(it).find((r) => String(r[axis]) === time)?.date);
  return dates.every(Boolean) ? [...new Set(dates)] : [];
}
function missingReferenceDate(it, dates) {
  const available = new Set(within(it).map((r) => r.date));
  return dates.find((date) => !available.has(date));
}
const referenceTimeError = (date) => "所选域缺少同步参考场 " + short(date) + "，请调整时次或参考域。";
function setRef() {
  const f = $("field").value;
  const usesReference = f === "theta_anomaly" || f === "shear";
  visible("reference", usesReference);
  visible("hei", f === "theta_anomaly");
  if (!usesReference) return;
  const el = $("ref");
  const choices = items.map((it) => [sourceKey(it), it.s.label + " · " + spacingText(it.s)]);
  const manual = items.find((it) => sourceKey(it) === manualReference);
  if (manualReference !== undefined && !manual) manualReference = "";
  options(el, [["", "请选择环境参考域"], ...choices]);
  const first = active()[0];
  const dates = targetDates();
  const candidates = dates.length ? items.filter(
    (it) => it.path === first?.path && halfWidth(it.s) >= number("outer") &&
      ["P", "PB", "U", "V", "T", "PH", "PHB"].every((k) => it.s.fields.includes(k)) &&
      !missingReferenceDate(it, dates),
  ).sort((a, b) => bySpacing(a.s, b.s)) : [];
  const suggested = candidates[0];
  el.value = manualReference ?? (suggested ? sourceKey(suggested) : "");
  const missing = manual && missingReferenceDate(manual, dates);
  const picked = manual ?? suggested;
  let message = "没有同时满足同步日期和环带范围的同一来源候选域，请手动选择参考域。";
  if (!dates.length) message = "请选择共同输出时次。";
  else if (missing) message = referenceTimeError(missing);
  else if (picked) {
    message = (manual ? "已选择 " : "推荐 ") + picked.s.domain + "，运行时复查逐时中心与完整环带。";
  }
  $("range").textContent = message;
}
// Presets always use the synthetic grids. Loading one never starts a job.
const examples = [
  ["horizontal", "Horizontal map", "10 m 风速 · 1 km / 3 km · 15 min · R = 6 km", "speed10", "wind U10 V10 风场 双网格 水平图"],
  ["track", "Storm track", "台风中心路径 · 7 / 3 个时次", "", "centre center position 路径图"],
  ["time_series", "Intensity time series", "中心气压 · 两组原生采样", "pressure", "强度 pressure hPa 时间序列图"],
  ["time_radius", "Time–radius", "切向风 · k=0 · R = 24 km", "tangential", "wind 时间 半径"],
  ["radius_height", "Radius–height", "水平风速 · 15 min · R = 24 km", "speed", "wind 半径 高度"],
  ["time_height", "Time–height", "垂直速度 · R = 24 km", "w", "vertical velocity 时间 高度"],
  ["time_azimuth", "Time–azimuth", "水平风速 · k=0 · R = 24 km", "speed", "wind 时间 方位"],
  ["height_azimuth", "Height–azimuth", "切向风 · 15 min · R = 24 km", "tangential", "wind 高度 方位"],
  ["budget", "Tangential wind budget", "切向风收支 · 15 min · k=0 · 研究性用途", "", "tendency 动力学 诊断"],
  ["agradient", "Agradient force", "超梯度力 · 15 min · k=0 · 研究性用途", "", "radial 动力学 诊断"],
  ["custom_code", "Custom Python", "自定义代码 · 读取第一条记录 · 手动确认运行", "", "script RECORDS 脚本"],
];
async function loadExample(k, field) {
  if (job) throw Error("请等待当前任务完成");
  if (!info) await config;
  const replaceCode = k === "custom_code" && $("editor").value !== info.example;
  if ((items.length || replaceCode) && !confirm(
    "载入示例将替换当前试验选择和绘图设置，保留已保存的图卡。" +
    (replaceCode ? "编辑区将显示内置示例，请先保存自己的代码。" : "") + "继续吗？"
  )) return;
  await demo();
  $("kind").value = k;
  $("axis").value = "elapsed";
  $("level").value = 0;
  $("radius").value = k === "horizontal" ? 6 : 24;
  timeChoices.set("elapsed", "900");
  controls();
  if (field) $("field").value = field;
  resetScale();
  if (k === "custom_code") $("editor").value = info.example;
  $("modal").close();
  $("kind").scrollIntoView({ block:"center" });
  say("已载入" + label(k) + "示例。核对参数后点击「运行出图」。");
}
function gallery() {
  const input = node("input"), count = node("p"), results = node("div");
  input.type = "search";
  input.ariaLabel = "搜索绘图示例";
  input.placeholder = "搜索图名、变量或英文关键词，如 切向风 / wind";
  input.autofocus = true;
  count.className = "hint";
  count.role = "status";
  results.className = "examples";
  input.oninput = () => {
    const words = input.value.trim().toLowerCase().split(/\s+/);
    const matches = examples.filter(row => {
      const text = [label(row[0]), ...row].join(" ").toLowerCase();
      return words.every(word => text.includes(word));
    });
    count.textContent = matches.length
      ? matches.length + " 个示例 · 点击载入合成数据及参数，确认后再运行。"
      : "没有匹配的示例。可以试试「风速」或「height」。";
    results.replaceChildren(...matches.map(([k, en, detail, field]) => {
      const b = button("", async () => {
        try { await loadExample(k, field); }
        catch (err) { count.textContent = err.message; }
      });
      b.append(node("strong", label(k) + " · " + en), node("small", detail));
      return b;
    }));
  };
  input.oninput();
  modal("绘图示例 · Examples", input, count, results);
}
const hasScale = () => !["track", "time_series", "custom_code"].includes(kind());
function resetScale(limits) {
  visible("scale", hasScale());
  $("scaleUnit").textContent = ["budget", "agradient"].includes(kind()) ? "m/s²" :
    ({ pressure:"hPa", theta_anomaly:"K" }[$("field").value] || "m/s");
  $("fixedScale").checked = hasScale() && !!limits;
  $("scaleMin").value = limits?.[0] ?? "";
  $("scaleMax").value = limits?.[1] ?? "";
  visible("bounds", $("fixedScale").checked);
}
function requestedScale() {
  const values = [$("scaleMin").value, $("scaleMax").value];
  const [lo, hi] = values.map(Number);
  if (values.some(v => !v.trim()) || !Number.isFinite(lo) || !Number.isFinite(hi) || lo >= hi)
    throw Error("请填写两个有限的色标值，下限必须小于上限。");
  return [lo, hi];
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
  resetScale();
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
    const legend = node("label", "图例名称 · 可选"), name = node("input");
    name.value = it.label || "";
    name.placeholder = "默认按顺序标为 A–F";
    name.oninput = () => {
      if (name.value.trim()) it.label = name.value.trim();
      else delete it.label;
    };
    legend.append(name);
    details.append(legend);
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
          s.projection +
          (s.parent_id > 0 ? " · 父域 d" + String(s.parent_id).padStart(2, "0") : "") +
          (s.parent_id > 0 && s.parent_grid_ratio > 1 ? " · 嵌套比 " + s.parent_grid_ratio : ""),
      ),
      node("p", s.fields.join(" · ")),
    );
    d.append(details);
    $("sources").append(d);
  });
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
    (s) => halfWidth(s) >= radius && ["U10", "V10"].every((k) => s.fields.includes(k)),
  );
  const rec = eligible.sort(bySpacing)[0];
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
  if (hasScale() && $("fixedScale").checked) req.color_limits = requestedScale();
  if (needsTime()) {
    const time = $("time").value;
    if (!time) throw Error("请选择共同输出时次");
    req.time = req.axis === "elapsed" ? Number(time) : time;
  }
  if (!$("reference").hidden) {
    const reference = items.find((it) => sourceKey(it) === $("ref").value);
    if (!reference) throw Error("请选择环境参考域");
    const missing = missingReferenceDate(reference, targetDates());
    if (missing) throw Error(referenceTimeError(missing));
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
  const hasEnvironment = c.kind === "horizontal" && ["theta_anomaly", "shear"].includes(req.field);
  const reference = req.reference ?? (hasEnvironment ? req.inputs[0] : undefined);
  const restored = [];
  let referenceKey = reference ? "" : undefined;
  for (const it of [...req.inputs, ...(req.reference ? [req.reference] : [])]) {
    if (restored.some((a) => sourceKey(a) === sourceKey(it))) continue;
    const enabled = req.inputs.includes(it);
    try {
      const groups = await request("scan", it);
      const s = it.domain == null && groups.length === 1
        ? groups[0] : groups.find((s) => s.domain === it.domain);
      if (!s) throw Error("原分析网格已不可用：" + it.domain);
      const input = { ...it, domain: s.domain, s, enabled };
      restored.push(input);
      if (reference && sourceKey(it) === sourceKey(reference)) referenceKey = sourceKey(input);
    } catch (e) {
      if (enabled) throw e;
    }
  }
  items = restored;
  setParent(c);
  timeChoices.clear();
  renderedAxis = undefined;
  manualReference = referenceKey;
  $("kind").value = c.kind;
  $("axis").value = req.axis || "elapsed";
  controls();
  for (const id of ["level", "radius", "inner", "outer", "height", "field"])
    if (req[id] != null) $(id).value = req[id];
  resetScale(req.color_limits);
  if (needsTime()) timeChoices.set($("axis").value, String(req.time ?? c.stamp ?? ""));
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
function description(c) {
  const r = c.request || {}, k = c.kind;
  if (k === "custom_code") return "提供给脚本的输入";
  if (["track", "budget", "agradient"].includes(k))
    return k === "track" ? "台风中心" : "k=" + (r.level ?? 0);
  if (k === "time_series") return r.field === "pressure" ? "中心气压" : "全域最大 10 m 风速";
  const f = r.field || (k === "horizontal" ? "speed10" : "speed");
  const title = {speed10:"10 m 风速", pressure:"气压", shear:"200–850 hPa 风切变",
    theta_anomaly:"位温异常 · 离地 " + (r.height ?? 900) + " m",
    speed:"水平风速", tangential:"切向风", w:"垂直速度"}[f] || f;
  return title + (["time_radius", "time_azimuth"].includes(k) ? " · k=" + (r.level ?? 0) : "");
}
function timeText(c, s) {
  const rs = s?.records;
  if (["time_radius","time_height","time_azimuth","time_series","track","custom_code"].includes(c.kind)) {
    if (!rs?.length) return "时段未知";
    return short(rs[0].date) + (rs.length > 1 ? " 至 " + short(rs.at(-1).date) : "");
  }
  const stamp = rs?.[s.index]?.date ?? c.stamp ?? c.request?.time;
  return typeof stamp === "string" ? short(stamp) :
    Number.isFinite(stamp) ? "T + " + stamp / 60 + " 分钟" : "时次未知";
}
function scaleText(c) {
  const limits = c.color_limits ?? c.request?.color_limits;
  if (!limits) return "";
  const compact = limits.map(v => String(Number(Number(v).toPrecision(6))));
  const ticks = compact[0] === compact[1] ? limits : compact;
  return (c.request?.color_limits ? "固定" : "自动") + " · " +
    ticks.join(" … ") + " " + (c.unit || "");
}
function caption(c) {
  const el = node("span");
  el.className = "caption";
  el.append(node("strong", label(c.kind) + " · " + description(c)));
  const sources = c.sources || c.provenance?.selections?.filter(s => s.role === "input") || [];
  const rows = sources.map((s, i) => {
    const text = c.plot_labels?.[i] || String.fromCharCode(65 + i) + " " + (s.domain || "域未知") + " · " + spacingText(s);
    return [timeText(c, s), text];
  });
  if (!rows.length) el.append(node("small", timeText(c)));
  for (const t of new Set(rows.map(r => r[0]))) {
    el.append(node("b", t), node("small", rows.filter(r => r[0] === t).map(r => r[1]).join(" / ")));
  }
  if (scaleText(c)) el.append(node("small", scaleText(c)));
  return el;
}
let currentCard;
async function compareCards(left, right) {
  const pair = node("div");
  pair.className = "compare";
  for (const card of [left, right]) {
    const panel = node("div");
    panel.append(caption(card), await imageFor(card));
    pair.append(panel);
  }
  const hint = node("p", "按原图并排显示。比较颜色前请核对变量、单位、色标范围和映射方式。");
  hint.className = "hint";
  modal("图卡对比", hint, pair);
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
  currentCard = c;
  for (const card of $("cards").children)
    card.children[1].disabled = card.dataset.id === c.id;
  $("active").replaceChildren(head, meta, img);
  if (scaleText(c)) {
    const scale = node("div", "色标 · " + scaleText(c));
    scale.className = "meta";
    $("active").append(scale);
    tools.append(button("沿用色标", async () => {
      await restore(c);
      resetScale(c.color_limits ?? c.request.color_limits);
      setParent(null);
      $("fullHash").checked = c.provenance?.mode === "sha256";
      say("已载入图卡参数并固定色标。选择其他时次可独立出图。");
    }));
  }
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
    const tile = node("div");
    tile.className = "card";
    tile.dataset.id = c.id;
    btn.append(await imageFor(c), caption(c));
    const compare = button("与当前图并排", () => compareCards(currentCard, c));
    compare.disabled = currentCard.id === c.id;
    compare.className = "link";
    tile.append(btn, compare);
    $("cards").append(tile);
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
$("time").onchange = () => {
  timeChoices.set($("axis").value, $("time").value);
  setRef();
};
$("outer").onchange = setRef;
$("ref").onchange = () => {
  manualReference = $("ref").value;
  setRef();
};
$("field").onchange = () => {
  resetScale();
  const shear = $("field").value === "shear";
  $("inner").value = shear ? 150 : 400;
  $("outer").value = shear ? 350 : 500;
  setRef();
};
$("fixedScale").onchange = () => visible("bounds", $("fixedScale").checked);
bind($("gallery"), gallery);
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
const config = request("info");
(async () => {
  info = await config;
  $("runtime").textContent = "本机运行 · " + buildLabel(info) + " · Python " + info.python;
  $("runtime").title = info.build_id || "";
  $("editor").value = localStorage.getItem("webvis-draft") ?? info.example;
  await refresh();
})().catch((e) => say(e.message, true));
