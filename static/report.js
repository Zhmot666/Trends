"use strict";
(() => {
  const pad = n => String(n).padStart(2, "0");
  $("#b-report").addEventListener("click", async () => {
    if (S.revisionId === null) { toast("Отчёт формируется только по сохранённой версии. Сначала сохраните набор.", true); return; }
    if (S.dirty) { toast("Есть несохранённые изменения. Сохраните их или откройте версию заново.", true); return; }
    try {
      const r = await fetch("/api/report", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Requested-With": "oot" },
        body: JSON.stringify({ revision_id: S.revisionId })
      });
      if (r.status === 401) { showLogin(); throw new Error("Войдите заново."); }
      if (!r.ok) { let m = "Ошибка " + r.status; try { m = (await r.json()).error || m; } catch (e) {} throw new Error(m); }
      const blob = await r.blob(), d = new Date();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `oot_report_${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}.html`;
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      toast("Отчёт сформирован и сохранён.");
    } catch (e) { toast(e.message, true); }
  });
})();
