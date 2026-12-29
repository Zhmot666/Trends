"use strict";
let idleTimer = null;
function resetIdle() {
  clearTimeout(idleTimer);
  if (!S.user) return;
  idleTimer = setTimeout(async () => {
    if (!S.user) return;
    S.dirty = false;
    try { await api("/api/logout", {}); } catch (e) {}
    S.user = null; showLogin();
    $("#l-err").textContent = "Сессия завершена из-за бездействия. Несохранённые данные потеряны.";
  }, (S.user.idle_minutes || 30) * 60000);
}
["click", "keydown", "input"].forEach(ev => document.addEventListener(ev, () => { if (S.user) resetIdle(); }, true));
const origShowMain = showMain;
showMain = function () { origShowMain(); resetIdle(); };

function openPwd(forced) {
  const dlg = $("#dlg-pwd");
  $("#p-info").textContent = forced ? "Необходимо сменить пароль (временный пароль или истёк срок действия). Работа до смены невозможна." : "";
  ["#p-old", "#p-new", "#p-new2"].forEach(i => $(i).value = "");
  $("#p-err").textContent = "";
  $("#p-cancel").hidden = !!forced;
  dlg.oncancel = ev => { if (forced) ev.preventDefault(); };
  $("#p-ok").onclick = async () => {
    if ($("#p-new").value !== $("#p-new2").value) { $("#p-err").textContent = "Новые пароли не совпадают."; return; }
    try {
      await api("/api/change_password", { old: $("#p-old").value, new: $("#p-new").value });
      S.user.must_change = false; dlg.close(); toast("Пароль изменён.");
    } catch (e) { $("#p-err").textContent = e.message; }
  };
  $("#p-cancel").onclick = () => dlg.close();
  if (!dlg.open) dlg.showModal();
}
$("#b-pwd").onclick = () => openPwd(false);

function openSign() {
  if (S.revisionId === null || S.dirty) { toast("Подписывается только сохранённая версия без несохранённых изменений.", true); return; }
  const have = S.sigs.map(x => x.meaning), sel = $("#s-meaning"); sel.replaceChildren();
  if (S.user.role === "editor" && !have.includes("performed")) sel.append(el("option", { value: "performed" }, "Выполнил (исполнитель)"));
  if (S.user.role === "approver" && have.includes("performed") && !have.includes("approved")) sel.append(el("option", { value: "approved" }, "Согласовал"));
  if (!sel.options.length) { toast("Для вашей роли нет доступных подписей. Сначала «Выполнил», затем «Согласовал».", true); return; }
  $("#s-info").textContent = `Набор ID ${S.datasetId}, версия ${S.baseSeq}. ${S.user.full_name} (${S.user.username}).`;
  $("#s-comment").value = ""; $("#s-pass").value = ""; $("#s-err").textContent = "";
  $("#s-ok").onclick = async () => {
    try {
      await api("/api/sign", { revision_id: S.revisionId, meaning: sel.value, password: $("#s-pass").value, comment: $("#s-comment").value });
      $("#s-pass").value = ""; $("#dlg-sign").close();
      const d = await api("/api/revisions/" + S.revisionId); S.sigs = d.signatures; dbstatus();
      toast("Подпись поставлена.");
    } catch (e) { $("#s-err").textContent = e.message; $("#s-pass").value = ""; }
  };
  $("#s-cancel").onclick = () => { $("#s-pass").value = ""; $("#dlg-sign").close(); };
  $("#dlg-sign").showModal();
}
$("#b-sign").onclick = openSign;

async function openAudit() {
  const dlg = $("#dlg-audit");
  try {
    const d = await api("/api/audit?limit=500");
    $("#a-info").textContent = `Записей: ${d.entries}. Цепочка хешей: ${d.chain_ok ? "целостна" : "НАРУШЕНА на записи " + d.bad_id}. Последний хеш: ${d.last_hash.slice(0, 16)}…`;
    $("#a-info").className = d.chain_ok ? "" : "err";
    const tb = $("#a-table tbody"); tb.replaceChildren();
    d.rows.forEach(r => tb.append(el("tr", {}, ...[r.id, r.ts_utc, r.username, r.ip, r.action, r.detail].map(x => el("td", {}, String(x))))));
    $("#a-verify").onclick = async () => {
      try {
        const v = await api("/api/verify");
        toast(v.ok
          ? `Целостность подтверждена. Версий: ${v.stat.revisions}, подписей: ${v.stat.signatures}, записей журнала: ${v.stat.audit_entries}.`
          : "Нарушения: " + v.problems.join("; "), !v.ok);
      } catch (e) { toast(e.message, true); }
    };
    $("#a-close").onclick = () => dlg.close();
    dlg.showModal();
  } catch (e) { toast(e.message, true); }
}
$("#b-audit").onclick = openAudit;

function askReset(username) {
  return new Promise(res => {
    const dlg = $("#dlg-reset");
    $("#rp-info").textContent = "Временный пароль для " + username + ". Пользователь сменит его при входе.";
    $("#rp-pass").value = ""; $("#rp-err").textContent = "";
    const done = v => { dlg.close(); res(v); };
    $("#rp-ok").onclick = () => {
      const p = $("#rp-pass").value;
      if (!p) { $("#rp-err").textContent = "Укажите временный пароль."; return; }
      done(p);
    };
    $("#rp-cancel").onclick = () => done(null);
    dlg.oncancel = () => res(null);
    dlg.showModal();
  });
}

async function openUsers() {
  const dlg = $("#dlg-users");
  const load = async () => {
    const list = await api("/api/users"), tb = $("#u-table tbody"); tb.replaceChildren();
    list.forEach(u => {
      const st = (u.active ? "активен" : "отключён") + (u.must_change ? "; смена пароля" : "") + (u.locked_until && new Date(u.locked_until) > new Date() ? "; заблокирован" : "");
      const act = (label, fn) => {
        const b = el("button", { class: "btn small", type: "button" }, label);
        b.addEventListener("click", async () => { try { await fn(); await load(); } catch (e) { $("#u-err").textContent = e.message; } });
        return b;
      };
      tb.append(el("tr", {},
        el("td", {}, u.username), el("td", {}, u.full_name), el("td", {}, u.role), el("td", {}, st),
        el("td", {},
          act(u.active ? "Отключить" : "Включить", () => api("/api/users/update", { username: u.username, active: !u.active })),
          act("Разблокировать", () => api("/api/users/unlock", { username: u.username })),
          act("Сброс пароля", async () => {
            const p = await askReset(u.username);
            if (p) await api("/api/users/reset_password", { username: u.username, password: p });
          })
        )
      ));
    });
  };
  $("#u-err").textContent = "";
  $("#u-add").onclick = async () => {
    try {
      await api("/api/users/add", { username: val("#u-name"), full_name: val("#u-full"), role: val("#u-role"), password: val("#u-pass") });
      $("#u-pass").value = ""; $("#u-err").textContent = ""; await load(); toast("Пользователь создан.");
    } catch (e) { $("#u-err").textContent = e.message; }
  };
  $("#u-close").onclick = () => dlg.close();
  try { await load(); dlg.showModal(); } catch (e) { toast(e.message, true); }
}
$("#b-users").onclick = openUsers;
