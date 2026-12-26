const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const app = readFileSync(
  join(__dirname, "../src/wrf_webvis/app/static/app.js"),
  "utf8",
);

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.disabled = false;
    this._value = "";
    this.context = { fillRect() {}, beginPath() {}, arc() {}, stroke() {} };
  }

  get options() { return this.children; }
  get value() { return this._value; }
  set value(raw) {
    const value = String(raw);
    this._value = this.tag !== "select" || this.options.some((o) => o.value === value)
      ? value : "";
  }

  get isConnected() { return this.root || !!this.parent?.isConnected; }
  append(...children) {
    for (const child of children) child.parent = this;
    this.children.push(...children);
  }
  replaceChildren(...children) {
    for (const child of this.children) child.parent = null;
    this.children = [];
    this.append(...children);
    if (this.tag === "select") this._value = children[0]?.value ?? "";
  }

  click() { this.clicked = true; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 70, height: 70 }; }
  getContext() { return this.context; }
}

class Option {
  constructor(text, value) {
    this.textContent = text;
    this.value = String(value);
  }
}

const date = (i) => `2024-09-04T00:${String(5 * i).padStart(2, "0")}:00`;
const fine = [0, 1, 2, 3, 4, 5, 6];
const coarse = [0, 3, 6];
const fields = ["U10", "V10", "P", "PB", "U", "V", "T", "PH", "PHB"];

function source(path, domain, steps, dx = 1000, offset = 0) {
  return {
    source: path, domain, dx, dy: dx, shape: [81, 81], nz: 10,
    origin: date(offset), projection: 0, label: path + " " + domain,
    fields, warnings: [],
    records: steps.map((i) => ({ date: date(i), elapsed: (i - offset) * 300 })),
  };
}

function fixture(cards = []) {
  const controls = {
    axis: ["elapsed", "date"], time: [], field: [], ref: [],
    kind: ["horizontal", "track", "time_series", "time_radius", "time_height", "time_azimuth", "height_azimuth", "radius_height", "custom_code", "budget", "agradient"],
  };
  const el = {};
  for (const [id, values] of Object.entries(controls)) {
    el[id] = new Element("select");
    el[id].replaceChildren(...values.map((v) => new Option(v, v)));
  }
  for (const [id, value] of Object.entries({ radius: 24, inner: 4, outer: 8, level: 0, height: 900 })) {
    el[id] = new Element("input");
    el[id].value = value;
  }
  const get = (id) => {
    el[id] ??= new Element("div");
    el[id].root = true;
    return el[id];
  };
  const groups = {
    "/fine": [source("/fine", "d01", fine)],
    "/coarse": [source("/coarse", "d01", coarse, 3000)],
    "/nested": [source("/nested", "d01", coarse, 3000), source("/nested", "d03", fine)],
  };
  const jobs = [];
  const pending = [];
  const slowPreviews = new Set();
  const statuses = [];
  const confirmations = [], answers = [], exports = [];
  const preview = (width = 7) => ({
    p: Array.from({ length: width }, () => Array(width).fill(50)),
    shape: [width, width],
    step: 1,
  });
  const fetch = async (url, options) => {
    const data = options.body && JSON.parse(options.body);
    let response;
    switch (url) {
      case "/api/info": response = { version: "0.1.0a3", build_id: "d".repeat(64), python: "3.12", example: "", yagi: [], home: "/fixture" }; break;
      case "/api/cards": response = cards; break;
      case "/api/export": {
        exports.push(data);
        const broken = cards.filter((c) => c.status === "corrupt");
        if (broken.length && !data) return { ok: false, status: 409,
          json: async () => ({ detail: "损坏", omitted: broken, available: cards.length - broken.length }) };
        return { ok: true, blob: async () => ({}) };
      }
      case "/api/demo": response = { paths: ["/fine", "/coarse"] }; break;
      case "/api/scan": response = groups[data.path] || []; break;
      case "/api/preview":
        response = data.index === 0 && !slowPreviews.has(data.path) ? preview() : await new Promise((resolve, reject) => {
          pending.push({ index: data.index, finish: (width) => resolve(preview(width)), reject });
        });
        break;
      case "/api/jobs": jobs.push(data); response = { job: "fixture" }; break;
      case "/api/jobs/fixture": response = statuses.shift() || { status: "done" }; break;
      default:
        assert.match(url, /^\/api\/cards\/[^/]+\/figure\.png$/);
        return { ok: true, blob: async () => ({}) };
    }
    return { ok: true, json: async () => response };
  };
  runInNewContext(app, {
    document: { getElementById: get, createElement: (tag) => new Element(tag) },
    Option, fetch, location: { hash: "" },
    sessionStorage: { getItem: () => null },
    localStorage: { getItem: () => null },
    URL: { createObjectURL: () => "blob:fixture", revokeObjectURL() {} },
    setTimeout: (callback) => callback(),
    confirm: (message) => { confirmations.push(message); return answers.shift() ?? true; },
  });
  return { get, groups, jobs, pending, slowPreviews, statuses, confirmations, answers, exports };
}

const change = (el, value) => {
  el.value = value;
  assert.equal(el.value, String(value));
  return el.onchange?.();
};
const click = (el) => el.onclick({});
const pick = (canvas, x = 35, y = 35) =>
  canvas.onclick({ clientX: x, clientY: y });

async function add(ui, path) {
  ui.get("path").value = path;
  await ui.get("scan").onsubmit({ preventDefault() {} });
}
function sourceControl(ui, i, label) {
  return ui.get("sources").children[i].children.at(-1).children.find((c) => c.textContent === label);
}
function remove(ui, i) {
  return click(ui.get("sources").children[i].children[0].children[1]);
}
function setTime(ui, label) {
  const option = ui.get("time").options.find((o) => o.textContent === label);
  assert.ok(option, label);
  return change(ui.get("time"), option.value);
}
function setReference(ui, label) {
  const option = ui.get("ref").options.find((o) => o.textContent.startsWith(label + " · "));
  assert.ok(option, label);
  return change(ui.get("ref"), option.value);
}
function environment(ui) {
  change(ui.get("field"), "theta_anomaly");
  ui.get("inner").value = 4;
  return change(ui.get("outer"), 8);
}
function card(request) {
  return {
    id: "original", created: date(0), kind: "horizontal",
    request: { kind: "horizontal", axis: "elapsed", radius: 24, field: "speed10", ...request },
  };
}
async function restore(ui) {
  await new Promise(setImmediate);
  const tools = ui.get("active").children[0].children[1];
  await click(tools.children[0]);
}

test("keeps the same time after changing tracking and saving a later center", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await add(ui, "/coarse");
  setTime(ui, "T + 15 分钟");
  change(sourceControl(ui, 0, "定位").children[0], "pcc");
  const loading = click(sourceControl(ui, 0, "地图点选 / 修正"));
  for (const request of ui.pending) request.finish(7);
  await loading;
  const [selector, , canvas, apply] = ui.get("content").children;
  assert.equal(selector.value, "3");
  assert.equal(ui.pending[0].index, 3);
  const picking = pick(canvas);
  for (const request of ui.pending.slice(1)) request.finish(7);
  await picking;
  await click(apply);
  await click(ui.get("run"));
  const req = ui.jobs.at(-1);
  assert.equal(req.time, 900);
  assert.equal(req.inputs[0].method, "pcc");
  assert.deepEqual(req.inputs[0].corrections, {
    3: { x: 3, y: 3, exact: true, date: date(3) },
  });
});

test("uses the selected time value when earlier options disappear", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  setTime(ui, "T + 15 分钟");
  change(sourceControl(ui, 0, "从").children[0], date(2));
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 900);
});

test("blocks a job when the selected time has disappeared until the user chooses again", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  setTime(ui, "T + 5 分钟");
  await add(ui, "/coarse");
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  assert.match(ui.get("message").textContent, /选择.*时次/);
  await remove(ui, 1);
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  setTime(ui, "T + 5 分钟");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 300);
});

test("cannot submit a space plot with no common output time", async () => {
  const ui = fixture();
  ui.groups["/later"] = [source("/later", "d01", [1, 2], 3000)];
  await add(ui, "/coarse");
  await add(ui, "/later");
  assert.equal(ui.get("time").options[0].textContent, "无共同输出时次");
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
});

test("keeps independent time-axis choices and maps the first switch to the same record", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  setTime(ui, "T + 15 分钟");
  change(ui.get("axis"), "date");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, date(3));
  setTime(ui, date(4).replace("T", " "));
  change(ui.get("axis"), "elapsed");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 900);
  change(ui.get("axis"), "date");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, date(4));
});

test("requires a choice when two runs map the old time to different dates", async () => {
  const ui = fixture();
  ui.groups["/later"] = [source("/later", "d01", [3, 4, 5, 6], 1000, 3)];
  await add(ui, "/fine");
  await add(ui, "/later");
  setTime(ui, "T + 15 分钟");
  change(ui.get("axis"), "date");
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  setTime(ui, date(3).replace("T", " "));
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, date(3));
});

test("restores both actual date and reference domain for editing and rerunning", async () => {
  const original = card({
    axis: "date", time: date(3), field: "theta_anomaly", inner: 4, outer: 8, height: 900,
    inputs: [{ path: "/nested", domain: "d03" }],
    reference: { path: "/nested", domain: "d01" },
  });
  const ui = fixture([original]);
  await restore(ui);
  const loading = click(sourceControl(ui, 0, "地图点选 / 修正"));
  for (const request of ui.pending) request.finish(7);
  await loading;
  const [selector, , canvas, apply] = ui.get("content").children;
  assert.equal(selector.value, "3");
  await pick(canvas);
  await click(apply);
  await click(ui.get("run"));
  const req = ui.jobs.at(-1);
  assert.equal(req.axis, "date");
  assert.equal(req.time, date(3));
  assert.deepEqual(req.reference, original.request.reference);
  assert.deepEqual(req.inputs[0].corrections, {
    3: { x: 3, y: 3, exact: true, date: date(3) },
  });
});

test("blocks a restored card with an absent time until the user picks an actual output", async () => {
  const ui = fixture([card({ time: 1200, inputs: [{ path: "/coarse", domain: "d01" }] })]);
  await restore(ui);
  assert.match(ui.get("message").textContent, /原图.*时次.*选择/);
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  change(ui.get("axis"), "date");
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  change(ui.get("axis"), "elapsed");
  setTime(ui, "T + 15 分钟");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 900);
});

test("keeps a manual reference identity after adding and removing domains", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await add(ui, "/nested");
  await environment(ui);
  setReference(ui, "/nested d01");
  await add(ui, "/coarse");
  await remove(ui, 0);
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs.at(-1).reference, {
    path: "/nested", domain: "d01", origin: null, spacing: {},
  });
  await remove(ui, 0);
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 1);
  assert.match(ui.get("message").textContent, /选择.*参考域/);
  setReference(ui, "/nested d03");
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs.at(-1).reference, {
    path: "/nested", domain: "d03", origin: null, spacing: {},
  });
});

test("allows picking a new reference when the card's reference domain has disappeared", async () => {
  const ui = fixture([card({
    time: 900, field: "theta_anomaly", inner: 4, outer: 8,
    inputs: [{ path: "/nested", domain: "d03" }],
    reference: { path: "/nested", domain: "d02" },
  })]);
  await restore(ui);
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  assert.match(ui.get("message").textContent, /选择.*参考域/);
  setReference(ui, "/nested d03");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 900);
  assert.deepEqual(ui.jobs.at(-1).reference, { path: "/nested", domain: "d03" });
});

test("restores the first analysis domain for a legacy card with an implicit reference", async () => {
  const inputs = [{ path: "/nested", domain: "d01" }, { path: "/nested", domain: "d03" }];
  const ui = fixture([card({
    time: 900, field: "theta_anomaly", inner: 4, outer: 8, inputs,
  })]);
  await restore(ui);
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs.at(-1).reference, inputs[0]);
});

test("selects the finest covering grid and compares nested outputs at native common times", async () => {
  const ui = fixture();
  const [outer, inner] = ui.groups["/nested"];
  outer.projection = inner.projection = 1;
  inner.dy = 2000;
  inner.shape = [21, 81];
  inner.parent_id = 1;
  inner.parent_grid_ratio = 3;
  await add(ui, "/nested");
  const boxes = () => ui.get("sources").children.map((source) => source.children[0].children[0].children[0]);
  assert.deepEqual(boxes().map((box) => box.checked), [true, false]);
  assert.match(contentOf(ui.get("sources").children[1]), /父域 d01.*嵌套比 3/);
  boxes()[1].checked = true;
  boxes()[1].onchange();
  assert.deepEqual(ui.get("time").options.map((o) => o.value), ["0", "900", "1800"]);
  assert.equal(ui.get("comparison").hidden, false);
  setTime(ui, "T + 15 分钟");
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs[0].inputs.map(({ domain }) => domain), ["d01", "d03"]);
  assert.equal(ui.jobs[0].time, 900);
  await environment(ui);
  assert.match(ui.get("ref").options.at(-1).textContent, /1 × 2 km/);
});

test("updates the reference recommendation for all target dates at the selected elapsed time", async () => {
  const ui = fixture();
  ui.groups["/nested"][1] = source("/nested", "d03", [0, 1, 2, 3, 4, 5]);
  ui.groups["/later"] = [source("/later", "d01", [3, 4, 5, 6], 3000, 3)];
  await add(ui, "/nested");
  await add(ui, "/later");
  await environment(ui);
  assert.match(ui.get("range").textContent, /推荐 d03/);
  setTime(ui, "T + 15 分钟");
  assert.match(ui.get("range").textContent, /推荐 d01/);
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).reference.domain, "d01");
  change(ui.get("axis"), "date");
  setTime(ui, date(3).replace("T", " "));
  assert.match(ui.get("range").textContent, /推荐 d03/);
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).reference.domain, "d03");
  assert.equal(ui.jobs.at(-1).time, date(3));
});

test("keeps a manual reference but blocks sending an unsynchronised job", async () => {
  const ui = fixture();
  await add(ui, "/nested");
  await environment(ui);
  setReference(ui, "/nested d01");
  setTime(ui, "T + 5 分钟");
  assert.match(ui.get("range").textContent, /缺少同步参考场.*00:05/);
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  assert.match(ui.get("message").textContent, /缺少同步参考场.*00:05/);
  setTime(ui, "T + 15 分钟");
  assert.equal(ui.get("ref").value, JSON.stringify(["/nested", "d01"]));
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].reference.domain, "d01");
});

test("respects the reference window when automatically selecting a covering grid", async () => {
  const ui = fixture();
  await add(ui, "/nested");
  await environment(ui);
  change(ui.get("outer"), 50);
  setTime(ui, "T + 15 分钟");
  assert.match(ui.get("range").textContent, /推荐 d01/);
  change(sourceControl(ui, 0, "至").children[0], date(0));
  assert.equal(ui.get("ref").value, "");
  await click(ui.get("run"));
  assert.equal(ui.jobs.length, 0);
  assert.match(ui.get("message").textContent, /选择.*参考域/);
  setReference(ui, "/nested d03");
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].reference.domain, "d03");
  assert.equal(ui.jobs[0].outer, 50);
});

test("restores an unambiguous legacy reference with an omitted domain", async () => {
  const ui = fixture([card({
    time: 900, field: "theta_anomaly", inner: 4, outer: 8,
    inputs: [{ path: "/fine" }],
  })]);
  await restore(ui);
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].reference.domain, "d01");
});

test("locks the map and both confirmation actions while loading", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await click(sourceControl(ui, 0, "地图点选 / 修正"));
  const [selector, , canvas, apply, seed] = ui.get("content").children;
  await pick(canvas);
  const loading = change(selector, "3");
  assert.equal(apply.disabled, true);
  assert.equal(seed.disabled, true);
  const picking = pick(canvas);
  const clicksDuringLoad = ui.pending.length;
  await click(apply);
  await click(seed);
  for (const request of ui.pending) request.finish(7);
  await Promise.all([loading, picking]);
  await click(apply);
  await click(ui.get("run"));
  assert.equal(clicksDuringLoad, 1);
  assert.equal(ui.jobs.at(-1).inputs[0].corrections, undefined);
  assert.equal(ui.jobs.at(-1).inputs[0].seed, undefined);
  assert.equal(apply.disabled, true);
  assert.equal(seed.disabled, true);
});

test("ignores an older preview that resolves after the current one", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await click(sourceControl(ui, 0, "地图点选 / 修正"));
  const [selector, , canvas, apply] = ui.get("content").children;
  const earlier = change(selector, "3");
  const latest = change(selector, "6");
  ui.pending[1].finish(9);
  await latest;
  ui.pending[0].finish(7);
  await earlier;
  assert.equal(canvas.width, 9);
  const picking = pick(canvas);
  for (const request of ui.pending.slice(2)) request.finish(9);
  await picking;
  assert.equal(ui.pending.length, 2);
  await click(apply);
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs.at(-1).inputs[0].corrections, {
    6: { x: 4, y: 4, exact: true, date: date(6) },
  });
});

test("keeps the current map after an older preview fails", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await click(sourceControl(ui, 0, "地图点选 / 修正"));
  const [selector, line, canvas] = ui.get("content").children;
  const earlier = change(selector, "3");
  const latest = change(selector, "6");
  ui.pending[1].finish(9);
  await latest;
  ui.pending[0].reject(new Error("旧请求失败"));
  await earlier;
  assert.equal(canvas.width, 9);
  assert.doesNotMatch(line.textContent, /旧请求失败/);
});

test("does not reopen a dismissed preview when its request returns", async () => {
  const ui = fixture();
  ui.slowPreviews.add("/fine");
  await add(ui, "/fine");
  await add(ui, "/coarse");
  const dismissed = click(sourceControl(ui, 0, "地图点选 / 修正"));
  await click(ui.get("close"));
  await click(sourceControl(ui, 1, "地图点选 / 修正"));
  const currentCanvas = ui.get("content").children[2];
  ui.pending[0].finish(11);
  await dismissed;
  assert.equal(ui.get("content").children[2], currentCanvas);
  assert.equal(currentCanvas.width, 7);
});

test("can switch the preview to the range start and select a seed without changing plot time", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  setTime(ui, "T + 15 分钟");
  const loading = click(sourceControl(ui, 0, "地图点选 / 修正"));
  for (const request of ui.pending) request.finish(7);
  await loading;
  const [selector, line, canvas, , seed] = ui.get("content").children;
  await pick(canvas);
  await click(seed);
  assert.match(line.textContent, /请先选择起始时次/);
  await change(selector, "0");
  await pick(canvas);
  await click(seed);
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 900);
  assert.deepEqual(ui.jobs.at(-1).inputs[0].seed, { x: 3, y: 3 });
  assert.equal(ui.jobs.at(-1).inputs[0].corrections, undefined);
});

test("prompts with the outer radius and retries with the accepted radius", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await environment(ui);
  ui.statuses.push({ status: "confirm", ring: true, requested: 8, limit: 7 });
  await click(ui.get("run"));
  assert.match(ui.confirmations[0], /参考环带外半径 8 km/);
  assert.match(ui.confirmations[0], /是否采用外半径 7 km/);
  assert.equal(ui.jobs[0].outer, 8);
  assert.equal(ui.jobs[0].accept_outer, undefined);
  assert.equal(ui.jobs[1].accept_outer, 7);
});

test("first run can use the first available time and quick demo starts with a fresh selection", async () => {
  const ui = fixture();
  await add(ui, "/fine");
  await click(ui.get("run"));
  assert.equal(ui.jobs.at(-1).time, 0);
  setTime(ui, "T + 5 分钟");
  await add(ui, "/coarse");
  await click(ui.get("quick"));
  assert.equal(ui.jobs.length, 2);
  assert.equal(ui.jobs.at(-1).time, 0);
  assert.deepEqual(ui.jobs.at(-1).inputs.map((it) => it.path), ["/fine", "/coarse"]);
});

test("redraw includes the parent and the exact source confirmation, demo clears it", async () => {
  const original = card({time: 900, inputs:[{path:"/fine", domain:"d01"}]});
  const ui = fixture([original]);
  await restore(ui);
  assert.match(ui.get("message").textContent, /来源未验证/);
  ui.get("fullHash").checked = true;
  ui.statuses.push({status:"confirm", source:true, detail:"输入来源变化", token:"new"});
  await click(ui.get("run"));
  assert.match(ui.confirmations[0], /输入来源变化/);
  assert.equal(ui.jobs[0].redraw_of, original.id);
  assert.equal(ui.jobs[1].accept_source, "new");
  assert.equal(ui.jobs[1].verification, "sha256");
  await click(ui.get("quick"));
  assert.equal(ui.jobs.at(-1).redraw_of, undefined);
  assert.equal(ui.jobs.at(-1).accept_source, undefined);
});

test("declining input changes creates no follow-up job", async () => {
  const ui = fixture([card({time:900, inputs:[{path:"/fine",domain:"d01"}]})]);
  await restore(ui);
  ui.statuses.push({status:"confirm",source:true,detail:"SHA-256 变化",token:"one"});
  ui.answers.push(false);
  await click(ui.get("run"));
  assert.match(ui.confirmations[0], /SHA-256/);
  assert.equal(ui.jobs.length, 1);
  assert.equal(ui.get("run").disabled, false);
});

test("shows build, scope and research use before and after drawing", async () => {
  const original = card({time:900, inputs:[{path:"/fine",domain:"d01"}]});
  original.scope = {summary:"方窗 13 × 13"};
  original.evidence = {summary:"研究性用途，请复核"};
  original.build_id = "a".repeat(64);
  original.version = "0.1.0a3";
  const ui = fixture([original]);
  await new Promise(setImmediate);
  assert.match(ui.get("runtime").textContent, /0\.1\.0a3.*ddddddd/);
  const text = ui.get("active").children.map(c=>c.textContent).join(" ");
  assert.match(text, /方窗 13 × 13/);
  assert.match(text, /研究性用途/);
  assert.match(text, /aaaaaaa/);
  for (const k of ["agradient","budget"]) {
    change(ui.get("kind"), k);
    assert.match(ui.get("scope").textContent, /研究性用途/);
  }
});

test("isolates a broken card and only exports the rest after explicit approval", async () => {
  const bad = {id:"c".repeat(32),status:"corrupt",reason:"清单损坏"};
  const ui = fixture([bad, card({inputs:[]})]);
  await new Promise(setImmediate);
  assert.equal(ui.get("cards").children.length, 1);
  assert.match(ui.get("broken").textContent, /清单损坏/);
  ui.answers.push(false, true);
  await click(ui.get("export"));
  assert.equal(ui.exports.length, 1);
  await click(ui.get("export"));
  assert.deepEqual(ui.exports[2], {omit:[bad.id]});
  assert.match(ui.confirmations[0], /遗漏|跳过/);
});

test("never offers an empty export when all cards are damaged", async () => {
  const ui = fixture([{id:"b".repeat(32),status:"corrupt",reason:"缺图"}]);
  await new Promise(setImmediate);
  assert.equal(ui.get("active").hidden, true);
  await click(ui.get("export"));
  assert.equal(ui.exports.length, 1);
  assert.equal(ui.confirmations.length, 0);
  assert.match(ui.get("message").textContent, /损坏/);
});

test("restores an old omitted domain only if the source is unambiguous", async () => {
  const ui = fixture([card({time:900, inputs:[{path:"/fine"}]})]);
  await restore(ui);
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].inputs[0].domain, "d01");
  const nested = fixture([card({time:900, inputs:[{path:"/nested"}]})]);
  await restore(nested);
  assert.match(nested.get("message").textContent, /网格/);
});

test("flags projected cross-resolution comparisons before drawing", async () => {
  const ui = fixture();
  ui.groups["/fine"][0].projection = 1;
  await add(ui, "/fine");
  assert.ok(ui.get("comparison").hidden);
  await add(ui, "/coarse");
  assert.equal(ui.get("comparison").hidden, false);
  change(ui.get("kind"), "budget");
  assert.equal(ui.get("comparison").hidden, true);
});

const contentOf = (el) => [el.textContent, ...(el.children || []).map(contentOf)].join(" ");
const searchExample = async (ui, term) => {
  await click(ui.get("gallery"));
  const [input, , results] = ui.get("content").children;
  input.value = term;
  input.oninput();
  return results.children;
};

test("gallery finds all 11 runnable presets without automatically executing any", async () => {
  for (const k of fixture().get("kind").options.map(o => o.value)) {
    const ui = fixture();
    assert.equal((await searchExample(ui, "")).length, 11);
    const found = await searchExample(ui, k.toUpperCase());
    assert.equal(found.length, 1, k);
    await click(found[0]);
    assert.equal(ui.get("kind").value, k);
    assert.equal(ui.jobs.length, 0);
    assert.equal(ui.get("modal").open, false);
    await click(ui.get("run"));
    assert.equal(ui.jobs[0]?.kind, k, ui.get("message").textContent);
    if (k === "horizontal") {
      assert.equal(ui.jobs[0].time, 900);
      assert.equal(ui.jobs[0].radius, 6);
      assert.equal(ui.jobs[0].inputs.length, 2);
    }
    if (k === "custom_code") assert.equal(ui.confirmations.length, 1);
  }
});

test("gallery searches bilingual terms and preserves selections and draft on cancel", async () => {
  const ui = fixture();
  await add(ui, "/nested");
  ui.get("editor").value = "private draft";
  assert.equal((await searchExample(ui, "切向风 budget")).length, 1);
  assert.equal((await searchExample(ui, "not-a-kind")).length, 0);
  ui.answers.push(false);
  await click((await searchExample(ui, "Python"))[0]);
  assert.equal(ui.get("editor").value, "private draft");
  assert.equal(ui.get("kind").value, "horizontal");
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].inputs[0].path, "/nested");
});

test("fixed limits survive time changes, reject invalid input and clear on variable or kind change", async () => {
  const ui = fixture(), g = ui.get;
  await click(g("demo"));
  g("fixedScale").checked = true;
  g("fixedScale").onchange();
  for (const [lo, hi] of [["", 0], [0, ""], [0, "Infinity"], [1,1], [1,0]]) {
    g("scaleMin").value = lo;
    g("scaleMax").value = hi;
    await click(g("run"));
    assert.match(g("message").textContent, /色标/);
  }
  assert.equal(ui.jobs.length, 0);
  g("scaleMin").value = 0;
  g("scaleMax").value = 40;
  for (const t of [0, 900]) {
    change(g("time"), t);
    await click(g("run"));
    assert.equal(ui.jobs.at(-1).time, t);
    assert.deepEqual(ui.jobs.at(-1).color_limits, [0, 40]);
  }
  change(g("field"), "pressure");
  assert.equal(g("fixedScale").checked, false);
  assert.match(g("scaleUnit").textContent, /hPa/);
  change(g("kind"), "track");
  assert.equal(g("scale").hidden, true);
  await click(g("run"));
  assert.ok(!("color_limits" in ui.jobs.at(-1)));
});

test("two cards show actual native times, grid, variable and limits and can be viewed together", async () => {
  const pair = [0, 3].map(i => ({
    ...card({time:i*300, color_limits:[0,40], inputs:[{path:"/fine",domain:"d01"}]}),
    id: "id"+i, unit:"m/s", color_limits:[0,40],
    sources: [{...source("/private", "d01", fine), index:i, track:[], dy:1500}],
  }));
  const ui = fixture(pair);
  await new Promise(setImmediate);
  const thumbs = ui.get("cards").children;
  for (const [i, thumb] of thumbs.entries()) {
    const text = contentOf(thumb);
    assert.match(text, i ? /00:15:00/ : /00:00:00/);
    assert.match(text, /d01.*1 × 1.5 km/);
    assert.match(text, /10 m 风速/);
    assert.doesNotMatch(text, /private/);
    assert.match(text, /0 … 40 m\/s/);
  }
  await click(thumbs[1].children.at(-1));
  assert.match(contentOf(ui.get("content")), /00:00:00.*00:15:00/);
  await restore(ui);
  assert.equal(ui.get("fixedScale").checked,true);
  assert.equal(ui.get("scaleMin").value,"0");
  assert.equal(ui.get("scaleMax").value,"40");
});

test("thumbnail distinguishes native layer zero, series range, script inputs and legacy metadata", async () => {
  const s = {...source("/secret", "d03", coarse, 3000), index:0, track:[]};
  const ui = fixture([
    {...card({level:0,field:"w"}),kind:"time_radius",sources:[s]},
    {...card({}),kind:"custom_code",provenance:{selections:[{...s,role:"input"}]}},
    card({time:900}),
  ]);
  await new Promise(setImmediate);
  const [series, code, old] = ui.get("cards").children.map(contentOf);
  assert.match(series,/垂直速度.*k=0/);
  assert.match(series,/00:00:00.*00:30:00/);
  assert.match(code,/提供给脚本.*d03.*3 km/);
  assert.match(old,/T \+ 15 分钟/);
  assert.doesNotMatch(old,/undefined|NaN/);
});

test("a display name is explicit, can be cleared and survives editing", async () => {
  const ui = fixture([card({time:900, inputs:[{path:"/fine", domain:"d01", label:"试验甲"}]})]);
  await restore(ui);
  const edit = sourceControl(ui, 0, "图例名称 · 可选").children[0];
  assert.equal(edit.value, "试验甲");
  edit.value = "  Test A  ";
  edit.oninput();
  await click(ui.get("run"));
  assert.equal(ui.jobs[0].inputs[0].label, "Test A");
  edit.value = "";
  edit.oninput();
  await click(ui.get("run"));
  assert.ok(!("label" in ui.jobs[1].inputs[0]));
});

test("reuse an auto scale with zero time from the recorded stamp as an independent card", async () => {
  const ui = fixture([{...card({inputs:[{path:"/fine",domain:"d01"}]}),
    stamp:0, color_limits:[0,29.5423], unit:"m/s"}]);
  await new Promise(setImmediate);
  const tools = ui.get("active").children[0].children[1];
  await click(tools.children.find(b => b.textContent === "沿用色标"));
  assert.equal(ui.get("time").value, "0");
  await click(ui.get("run"));
  assert.deepEqual(ui.jobs[0].color_limits,[0,29.5423]);
  assert.ok(!("redraw_of" in ui.jobs[0]));
});

test("opening a code preset immediately at startup waits for the built-in example", async () => {
  const ui = fixture();
  const hit = (await searchExample(ui, "custom_code"))[0];
  await click(hit);
  assert.equal(ui.get("kind").value, "custom_code");
  assert.equal(ui.jobs.length, 0);
  assert.equal(ui.get("modal").open, false);
});
