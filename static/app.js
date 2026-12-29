"use strict";
const $ = s => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids);
  return e;
};
const sv = (tag, attrs = {}) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};
const S = {
  user: null, datasetId: null, baseSeq: null, revisionId: null, sigs: [], integrity: true,
  loadedName: null, rows: [], result: null, dirty: false, sel: null, openRevId: null
};

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "oot" },
    body: JSON.stringify(body)
  };
  const r = await fetch(path, opt);
  let d = {};
  try { d = await r.json(); } catch (e) {}
  if (r.status === 401 && path !== "/api/login") { showLogin(); throw new Error("Войдите заново."); }
  if (!r.ok) {
    const e = new Error(d.error || "Ошибка " + r.status);
    e.status = r.status; e.data = d; throw e;
  }
  return d;
}
const fmt = (v, p = 9) => Number(v).toPrecision(p).replace(/\.?0+(e|$)/, "$1");
const val = id => $(id).value;
let toastTimer = null;
function toast(text, bad = false) {
  const box = $("#toast");
  box.hidden = false;
  box.textContent = text;
  box.className = bad ? "toast bad" : "toast";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, 4200);
}
function confirmDlg(text, title = "Подтверждение") {
  return new Promise(res => {
    const dlg = $("#dlg-confirm");
    $("#cf-title").textContent = title;
    $("#cf-text").textContent = text;
    const done = v => { dlg.close(); res(v); };
    $("#cf-ok").onclick = () => done(true);
    $("#cf-cancel").onclick = () => done(false);
    dlg.oncancel = () => res(false);
    dlg.showModal();
  });
}
function setMetrics(r) {
  $("#m-mean").textContent = r ? fmt(r.mean) : "—";
  $("#m-sigma").textContent = r ? fmt(r.sigma) : "—";
  $("#m-lcl").textContent = r ? fmt(r.lcl) : "—";
  $("#m-ucl").textContent = r ? fmt(r.ucl) : "—";
  $("#m-hits").textContent = r ? String(r.hits.length + r.bad.length) : "—";
}
function dirty() {
  S.dirty = true; S.result = null; S.sel = null;
  $("#chart").replaceChildren(el("p", { class: "empty" }, "Данные изменены. Выполните расчёт."));
  $("#events tbody").replaceChildren();
  $("#status").textContent = "Данные или настройки изменены. Выполните расчёт.";
  $("#specstatus").textContent = "";
  setMetrics(null);
  dbstatus();
}
const MEAN = { performed: "Выполнил", approved: "Согласовал" };
function dbstatus() {
  const saved = S.datasetId === null ? "новый набор" : `набор ID ${S.datasetId}, версия ${S.baseSeq ?? "—"}`;
  $("#dbstatus").textContent = `${saved} · ${S.dirty ? "есть несохранённые изменения" : "нет несохранённых изменений"}`;
  const sg = S.revisionId === null ? "версия не сохранена"
    : S.sigs.length ? S.sigs.map(x => `${MEAN[x.meaning]}: ${x.full_name} (${x.signed_utc.replace("T", " ")} UTC)${x.valid ? "" : " — НАРУШЕНА"}`).join("; ")
    : "без подписей";
  $("#sigstatus").textContent = `Подписи: ${sg}` + (S.integrity ? "" : " · контрольная сумма версии не совпадает");
  $("#sigstatus").className = S.integrity && S.sigs.every(x => x.valid) ? "" : "err";
}
function showLogin() { $("#main").hidden = true; $("#login").hidden = false; }
const ROLE_RU = { viewer: "просмотр", editor: "исполнитель", approver: "согласующий", admin: "администратор" };
function showMain() {
  $("#login").hidden = true; $("#main").hidden = false;
  $("#who").textContent = `${S.user.full_name || S.user.username} · ${ROLE_RU[S.user.role]} · v${S.user.app_version}`;
  $("#b-save").disabled = S.user.role !== "editor";
  $("#b-sign").disabled = !["editor", "approver"].includes(S.user.role);
  $("#b-audit").hidden = !["admin", "approver"].includes(S.user.role);
  $("#b-users").hidden = S.user.role !== "admin";
  dbstatus();
  if (S.user.must_change) openPwd(true);
}
async function discard() { return !S.dirty || confirmDlg("Продолжить без сохранения изменений?", "Несохранённые данные"); }

const rowOf = r => [String(r[0]), String(r[1]), !!(r[2]), String(r[3] || "")];
function renderRows() {
  const tb = $("#grid tbody"); tb.replaceChildren();
  S.rows.forEach((r, i) => {
    S.rows[i] = rowOf(r);
    const l = el("input", { value: S.rows[i][0] }), v = el("input", { value: S.rows[i][1] });
    const inc = el("input", { type: "checkbox" });
    inc.checked = !S.rows[i][2];
    const why = el("input", { value: S.rows[i][3], placeholder: S.rows[i][2] ? "обязательно" : "" });
    why.disabled = !S.rows[i][2];
    l.addEventListener("input", () => { S.rows[i][0] = l.value; dirty(); });
    v.addEventListener("input", () => { S.rows[i][1] = v.value; dirty(); });
    inc.addEventListener("change", () => {
      S.rows[i][2] = !inc.checked;
      if (!S.rows[i][2]) S.rows[i][3] = "";
      renderRows(); dirty();
      if (S.rows[i][2]) {
        const box = $("#grid tbody").children[i];
        if (box) box.querySelectorAll("input")[3].focus();
      }
    });
    why.addEventListener("input", () => { S.rows[i][3] = why.value; dirty(); });
    v.addEventListener("keydown", ev => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        if (i === S.rows.length - 1) S.rows.push([String(S.rows.length + 1), "", false, ""]);
        renderRows();
        const next = $("#grid tbody").children[i + 1];
        if (next) next.querySelectorAll("input")[1].focus();
        dirty();
      }
    });
    const del = el("button", { class: "btn small danger", type: "button" }, "Удалить");
    del.addEventListener("click", () => { S.rows.splice(i, 1); renderRows(); dirty(); });
    const tr = el("tr", {}, el("td", {}, String(i + 1)), el("td", {}, l), el("td", {}, v), el("td", { class: "inc" }, inc), el("td", {}, why), el("td", {}, del));
    if (S.rows[i][2]) tr.classList.add("excluded");
    tb.append(tr);
  });
}
function loadState(d) {
  S.datasetId = d.dataset_id; S.baseSeq = d.seq; S.loadedName = d.name; S.revisionId = d.id ?? null;
  S.sigs = d.signatures || []; S.integrity = d.integrity_ok !== false;
  $("#f-name").value = d.name; $("#f-title").value = d.title; $("#f-unit").value = d.unit; $("#f-method").value = d.method;
  $("#f-lower").value = d.lower ?? ""; $("#f-upper").value = d.upper ?? "";
  $("#f-wfrom").value = d.window_from ?? ""; $("#f-wto").value = d.window_to ?? "";
  S.rows = d.rows.map(rowOf);
  renderRows();
  S.dirty = false; S.result = null; S.sel = null;
  $("#chart").replaceChildren(el("p", { class: "empty" }, "Выполните расчёт, чтобы построить карту."));
  $("#events tbody").replaceChildren();
  $("#status").textContent = "Данные ещё не рассчитаны.";
  $("#specstatus").textContent = "";
  setMetrics(null);
  dbstatus();
}
const blank = () => ({
  dataset_id: null, seq: null, name: "Новый набор", title: "Показатель", unit: "", method: "mr",
  lower: null, upper: null, window_from: null, window_to: null,
  rows: Array.from({ length: 6 }, (_, i) => [String(i + 1), "", false, ""])
});
const payload = () => ({
  dataset_id: S.datasetId, name: val("#f-name"), title: val("#f-title"), unit: val("#f-unit"),
  method: val("#f-method"), lower: val("#f-lower"), upper: val("#f-upper"),
  rows: S.rows,
  window_from: val("#f-wfrom"), window_to: val("#f-wto")
});

async function calculate() {
  try {
    if (S.rows.some(r => r[2] && String(r[3] || "").trim().length < 3)) throw new Error("Для исключённой точки укажите обоснование (не менее 3 символов).");
    const r = await api("/api/analyze", payload());
    S.result = r; S.sel = null;
    const w = r.window;
    const ex = (r.excluded || []).length;
    $("#status").textContent = `Окно: строки ${w.start}–${w.end} из ${w.n}; n=${r.rows.length}` + (ex ? `; исключено: ${ex}` : "") + `; статистических срабатываний: ${r.hits.length}.` + r.note;
    $("#specstatus").textContent = (r.lower === null && r.upper === null)
      ? "Допуски не заданы."
      : `Допуски [${r.lower ?? "не задан"}; ${r.upper ?? "не задан"}] ${val("#f-unit")}. Вне допуска: ${r.bad.length}.`;
    setMetrics(r);
    const tb = $("#events tbody"); tb.replaceChildren();
    const ev = r.hits.map(h => [h.rule, h.a, h.b, h.label_a, h.label_b]).concat(r.bad.map(i => ["Вне допуска", i, i, r.rows[i][0], r.rows[i][0]]));
    if (!ev.length) tb.append(el("tr", {}, el("td", { colspan: "3" }, "События не обнаружены.")));
    ev.forEach(e => {
      const tr = el("tr", {}, el("td", {}, e[0]), el("td", {}, `${e[1] + 1}: ${e[3]}`), el("td", {}, `${e[2] + 1}: ${e[4]}`));
      tr.addEventListener("click", () => {
        S.sel = [e[1], e[2]];
        [...tb.children].forEach(x => x.classList.remove("sel"));
        tr.classList.add("sel");
        draw();
      });
      tb.append(tr);
    });
    draw();
  } catch (e) {
    $("#status").textContent = "Расчёт не выполнен.";
    toast(e.message, true);
  }
}
function draw() {
  const box = $("#chart"); box.replaceChildren();
  const r = S.result; if (!r) return;
  const w = Math.max(640, box.clientWidth), h = 420, n = r.rows.length, m = r.mean, s = r.sigma;
  const vs = r.rows.map(x => x[1]).concat([m - 3 * s, m + 3 * s], [r.lower, r.upper].filter(v => v !== null));
  let lo = Math.min(...vs), hi = Math.max(...vs); const pad = (hi - lo || 1) * .14; lo -= pad; hi += pad;
  const X = i => 78 + i * (w - 250) / Math.max(n - 1, 1), Y = v => 36 + (hi - v) * (h - 150) / (hi - lo);
  const svg = sv("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}` });
  const t = (x, y, txt, a = {}) => {
    const e = sv("text", Object.assign({ x, y, "font-size": 11, "font-family": "Segoe UI, Arial" }, a));
    e.textContent = txt; return e;
  };
  svg.append(t(w / 2, 18, val("#f-title") + (val("#f-unit") ? ` (${val("#f-unit")})` : ""), { "text-anchor": "middle", "font-size": 13 }));
  const lines = [];
  for (let k = -3; k <= 3; k++) lines.push([m + k * s, Math.abs(k) === 3 ? (k === 3 ? "UCL" : "LCL") : k === 0 ? "Среднее" : k + "σ", Math.abs(k) === 3 ? "control" : "zone"]);
  if (r.lower !== null) lines.push([r.lower, "Нижний допуск", "spec"]);
  if (r.upper !== null) lines.push([r.upper, "Верхний допуск", "spec"]);
  const used = [], placed = [];
  for (const [v, label, kind] of lines) {
    const y = Y(v);
    svg.append(sv("line", {
      x1: 70, x2: w - 160, y1: y, y2: y,
      stroke: kind === "spec" ? "#111" : kind === "control" ? "#b44" : "#d0d7de",
      "stroke-dasharray": kind === "spec" ? "9 3 2 3" : "4 3",
      "stroke-width": kind === "spec" ? 2 : 1
    }));
    if (kind !== "spec" && placed.every(p => Math.abs(y - p) >= 13)) {
      svg.append(t(66, y + 4, fmt(v, 5), { "text-anchor": "end" })); placed.push(y);
    }
    if (kind !== "zone") {
      let p = y; while (used.some(u => Math.abs(p - u) < 12)) p += 12; used.push(p);
      svg.append(t(w - 154, p + 4, `${label} ${fmt(v, 5)}`, { fill: kind === "spec" ? "#111" : "#a33" }));
    }
  }
  svg.append(sv("polyline", { points: r.rows.map((p, i) => `${X(i)},${Y(p[1])}`).join(" "), fill: "none", stroke: "#2563a6", "stroke-width": 2 }));
  r.rows.forEach((p, i) => {
    const x = X(i), y = Y(p[1]);
    if (r.bad.includes(i)) svg.append(sv("rect", { x: x - 7, y: y - 7, width: 14, height: 14, fill: "none", stroke: "#111", "stroke-width": 2 }));
    if (S.sel && S.sel[0] <= i && i <= S.sel[1]) svg.append(sv("circle", { cx: x, cy: y, r: 10, fill: "none", stroke: "#009fbc", "stroke-width": 2 }));
    svg.append(sv("circle", { cx: x, cy: y, r: 4, fill: r.colors[i] }));
    svg.append(t(x, h - 96, String(i + 1), { "text-anchor": "middle", "font-size": 10 }));
    const lab = p[0].length <= 18 ? p[0] : p[0].slice(0, 15) + "…";
    svg.append(t(x, h - 82, lab, { "text-anchor": "end", "font-size": 10, transform: `rotate(-60 ${x} ${h - 82})` }));
  });
  box.append(svg);
}
function askReason() {
  return new Promise(res => {
    const dlg = $("#dlg-reason"); $("#r-text").value = ""; $("#r-err").textContent = "";
    const done = v => { dlg.close(); res(v); };
    $("#r-ok").onclick = () => {
      const t = $("#r-text").value.trim();
      if (t.length < 3) { $("#r-err").textContent = "Укажите причину (не менее 3 символов)."; return; }
      done(t);
    };
    $("#r-cancel").onclick = () => done(null);
    dlg.oncancel = () => res(null);
    dlg.showModal();
  });
}
async function save(force = false, asNew = false, reason = null) {
  try {
    if (S.rows.some(r => r[2] && String(r[3] || "").trim().length < 3)) throw new Error("Для исключённой точки укажите обоснование (не менее 3 символов).");
    const p = payload(); p.base_seq = S.baseSeq; p.force = force; if (asNew) p.dataset_id = null;
    if (p.dataset_id !== null) { if (reason === null) reason = await askReason(); if (reason === null) return; p.reason = reason; }
    const r = await api("/api/save", p);
    const d = await api("/api/revisions/" + r.revision_id); loadState(d);
    toast(`Сохранено: набор ID ${r.dataset_id}, версия ${r.seq}. Для согласования версию нужно подписать.`);
  } catch (e) {
    if (e.status === 409 && e.data.code === "name_changed") {
      if (await confirmDlg("Название изменено. Сохранить как новый набор, не переименовывая старый?", "Название набора")) return save(force, true, reason);
      return;
    }
    if (e.status === 409 && e.data.code === "conflict") {
      if (await confirmDlg(`Набор уже изменён другим пользователем: последняя версия ${e.data.latest_seq}, а вы открывали ${S.baseSeq}. Сохранить свою версию поверх?`, "Конфликт версий")) return save(true, asNew, reason);
      return;
    }
    toast(e.message, true);
  }
}
async function openDlg() {
  const dlg = $("#dlg-open"); let cur = null; S.openRevId = null;
  const loadDs = async () => {
    const list = await api("/api/datasets?q=" + encodeURIComponent(val("#o-q")));
    const ul = $("#o-ds"); ul.replaceChildren();
    if (!list.length) ul.append(el("li", {}, "Наборы не найдены."));
    list.forEach(d => {
      const li = el("li", {}, `${d.name} · версий: ${d.count}`);
      if (d.id === cur) li.classList.add("sel");
      li.addEventListener("click", () => { cur = d.id; S.openRevId = null; loadDs(); loadRev(d.id); });
      ul.append(li);
    });
  };
  const loadRev = async id => {
    const list = await api(`/api/datasets/${id}/revisions`);
    const ul = $("#o-rev"); ul.replaceChildren();
    list.forEach(r => {
      const li = el("li", {}, `v${r.seq} · ${r.saved_utc} · ${r.title} · строк: ${r.n}${r.saved_by ? " · " + r.saved_by : ""}${r.signed.length ? " · подписей: " + r.signed.length : ""}${r.reason ? " · " + r.reason : ""}`);
      const open = async () => {
        if (!(await discard())) return;
        loadState(await api("/api/revisions/" + r.id));
        dlg.close();
      };
      li.addEventListener("click", () => { S.openRevId = r.id; [...ul.children].forEach(x => x.classList.remove("sel")); li.classList.add("sel"); });
      li.addEventListener("dblclick", open);
      ul.append(li);
    });
  };
  $("#o-q").oninput = loadDs;
  $("#o-rev").replaceChildren();
  $("#o-load").onclick = async () => {
    if (!S.openRevId) { toast("Выберите версию.", true); return; }
    if (!(await discard())) return;
    loadState(await api("/api/revisions/" + S.openRevId));
    dlg.close();
  };
  dlg.showModal();
  try { await loadDs(); } catch (e) { toast(e.message, true); }
}
async function applyImport(text, header) {
  const d = await api("/api/parse", { text, header: !!header });
  if (S.rows.some(r => String(r[1]).trim()) && !(await confirmDlg("Заменить текущую таблицу? Сохранённые версии БД не меняются.", "Импорт"))) return false;
  S.rows = d.rows.map(r => [String(r[0]), String(r[1]), false, ""]);
  renderRows(); dirty();
  return true;
}
async function pasteGrid(ev) {
  const text = ev.clipboardData && ev.clipboardData.getData("text");
  if (!text || (!text.includes("\t") && !text.includes("\n") && !text.includes(";"))) return;
  ev.preventDefault();
  try {
    if (await applyImport(text, false)) toast("Данные вставлены в таблицу.");
  } catch (e) { toast(e.message, true); }
}
function bind() {
  $("#login-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    try {
      S.user = await api("/api/login", { username: val("#l-user"), password: val("#l-pass") });
      $("#l-pass").value = ""; $("#l-err").textContent = ""; showMain();
    } catch (e) { $("#l-err").textContent = e.message; }
  });
  $("#b-logout").onclick = async () => {
    if (!(await discard())) return;
    await api("/api/logout", {});
    S.user = null; loadState(blank()); showLogin();
  };
  $("#b-new").onclick = async () => { if (await discard()) loadState(blank()); };
  $("#b-open").onclick = openDlg;
  $("#o-close").onclick = () => $("#dlg-open").close();
  $("#b-save").onclick = () => save();
  $("#b-calc").onclick = calculate;
  $("#b-add").onclick = () => { S.rows.push([String(S.rows.length + 1), "", false, ""]); renderRows(); dirty(); };
  $("#b-import").onclick = () => { $("#i-info").textContent = ""; $("#i-text").value = ""; $("#dlg-import").showModal(); };
  $("#i-close").onclick = () => $("#dlg-import").close();
  $("#i-apply").onclick = async () => {
    try {
      if (await applyImport(val("#i-text"), $("#i-header").checked)) $("#dlg-import").close();
    } catch (e) { $("#i-info").textContent = e.message; }
  };
  $("#grid").addEventListener("paste", pasteGrid);
  for (const id of ["#f-name", "#f-title", "#f-unit", "#f-lower", "#f-upper", "#f-method", "#f-wfrom", "#f-wto"]) $(id).addEventListener("input", dirty);
  window.addEventListener("resize", draw);
  window.addEventListener("beforeunload", e => { if (S.dirty) e.preventDefault(); });
}
(async () => {
  bind();
  loadState(blank());
  try { S.user = await api("/api/me"); showMain(); } catch (e) { showLogin(); }
})();
