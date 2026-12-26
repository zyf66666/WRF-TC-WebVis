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
  urls = [],
  times = [];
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
    throw Error(e.detail || r.statusText);
  }
  return blob ? await r.blob() : await r.json();
}
async function save(path, name) {
  const a = node("a");
  a.href = URL.createObjectURL(await request(path, null, true));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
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
function within(it) {
  return it.s.records.filter(
    (r) => (!it.start || r.date >= it.start) && (!it.end || r.date <= it.end),
  );
}
function updateTimes() {
  const axis = $("axis").value;
  const groups = active().map((it) =>
    within(it)
      .map((r) => r[axis])
      .filter((v) => v !== null),
  );
  times = groups.length
    ? groups[0].filter((v) => groups.every((g) => g.includes(v)))
    : [];
  options(
    $("time"),
    times.length
      ? times.map((v, i) => [
          i,
          axis === "elapsed" ? "T + " + v / 60 + " 分钟" : short(v),
        ])
      : [["", "无共同输出时次"]],
  );
}
function setRef() {
  const f = $("field").value;
  visible("reference", f === "theta_anomaly" || f === "shear");
  visible("hei", f === "theta_anomaly");
  const old = $("ref").value;
  options(
    $("ref"),
    items.map((it, i) => [i, it.s.label + " · " + it.s.dx / 1000 + " km"]),
  );
  if (old && items[+old]) $("ref").value = old;
  const limit = (it) =>
    Math.min((it.s.shape[0] - 1) * it.s.dy, (it.s.shape[1] - 1) * it.s.dx) /
    2000;
  const first = active()[0];
  const candidates = items
    .map((it, i) => [it, i])
    .filter(
      ([it]) =>
        it.path === first?.path &&
        limit(it) >= number("outer") &&
        ["P", "PB", "U", "V", "T", "PH", "PHB"].every((k) =>
          it.s.fields.includes(k),
        ),
    )
    .sort(([a], [b]) => Math.max(a.s.dx, a.s.dy) - Math.max(b.s.dx, b.s.dy));
  if (candidates.length && !$("ref").dataset.manual)
    $("ref").value = candidates[0][1];
  $("range").textContent = candidates.length
    ? "推荐 " + candidates[0][0].domain + "，运行时复查逐时中心与完整环带。"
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
    line = node("p", "单击气压场指定首猜或修正选中时次的中心，深色代表低压。");
  options(
    sel,
    rs.map((r, i) => [i, short(r.date)]),
  );
  const first = rs.indexOf(within(it)[0]);
  sel.value = String(Math.max(0, first));
  let map, point;
  async function show() {
    point = null;
    const idx = Number(sel.value);
    map = await request("preview", { ...descriptor(it), index: idx });
    canvas.height = map.p.length;
    canvas.width = map.p[0].length;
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
  sel.onchange = () => show().catch((e) => (line.textContent = e.message));
  canvas.onclick = async (e) => {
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
    await show();
    point = { x, y };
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
  };
  const apply = button("将此格点设为中心", () => {
    if (!point) return;
    const chosen = within(it).indexOf(rs[Number(sel.value)]);
    if (chosen < 0) {
      line.textContent = "该时次在所选时段之外";
      return;
    }
    it.corrections = {
      ...it.corrections,
      [chosen]: { ...point, exact: true, date: rs[Number(sel.value)].date },
    };
    $("modal").close();
    renderSources();
  });
  const seed = button("设为首时次搜索起点", () => {
    if (!point) return;
    if (+sel.value !== first) {
      line.textContent = "请先选择起始时次";
      return;
    }
    it.seed = point;
    $("modal").close();
    renderSources();
  });
  await show();
  modal("定位与逐时修正", sel, line, canvas, apply, seed);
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
      delete $("ref").dataset.manual;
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
async function add(args) {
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
  for (const s of groups) {
    if (items.some((o) => o.path === s.source && o.domain === s.domain))
      continue;
    items.push({
      ...args,
      path: s.source,
      s,
      domain: s.domain,
      enabled: groups.length === 1 || s === rec,
      recommended: s === rec && groups.length > 1,
    });
  }
  renderSources();
}
async function demo() {
  const res = await request("demo", {});
  items = [];
  for (const path of res.paths) await add({ path });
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
      if (out.status === "confirm") {
        const msg =
          (out.ring ? "参考环带外径" : "分析半径") +
          " " +
          out.requested +
          " km 超出覆盖范围。" +
          (out.affected || []).slice(0, 5).join(" ") +
          "\n是否采用 " +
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
      await refresh();
      say("已保存图件和参数。");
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
  };
  if (!req.inputs.length) throw Error("请先添加并勾选一个试验");
  if (!$("times").hidden && kind() !== "custom_code")
    req.time = times[number("time")];
  if (!$("reference").hidden)
    Object.assign(req, {
      inner: number("inner"),
      outer: number("outer"),
      height: number("height"),
      reference: descriptor(items[number("ref")]),
    });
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
  items = [];
  for (const it of [...req.inputs, ...(req.reference ? [req.reference] : [])]) {
    const groups = await request("scan", it),
      s = groups.find((s) => s.domain === it.domain);
    if (!s) throw Error("原网格已不可用");
    if (!items.some((a) => a.path === it.path && a.domain === it.domain))
      items.push({ ...it, s, enabled: req.inputs.includes(it) });
  }
  $("kind").value = c.kind;
  $("axis").value = req.axis || "elapsed";
  controls();
  renderSources();
  for (const id of ["level", "radius", "inner", "outer", "height", "field"])
    if (req[id] != null) $(id).value = req[id];
  setRef();
  if (req.reference)
    $("ref").value = items.findIndex(
      (a) => a.path === req.reference.path && a.domain === req.reference.domain,
    );
  $("time").value = Math.max(0, times.indexOf(req.time));
  if (req.custom_code) $("editor").value = req.custom_code;
  say("已载入原设置。重新运行将生成新图。");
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
  const warnings = [...new Set(c.warnings || [])];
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
  allCards = await request("cards");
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
$("outer").onchange = setRef;
$("ref").onchange = () => ($("ref").dataset.manual = "1");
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
bind($("export"), () => save("export", "WRF-TC-WebVis.zip"));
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
  $("runtime").textContent = "● 本机运行  ·  Python " + info.python;
  $("editor").value = localStorage.getItem("webvis-draft") ?? info.example;
  await refresh();
})().catch((e) => say(e.message, true));
