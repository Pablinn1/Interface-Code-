/* Relatorio do teste: junta captura, comparacao, condicoes e projeto numa pasta (p2m/report.py) */
"use strict";

const RP = { busy: false, last: null };

function renderReport() {
  const b = $("#repSave");
  b.disabled = RP.busy || !L.scope;
  b.textContent = RP.busy ? "Salvando o relatório…" : "Salvar relatório";
  b.title = L.scope ? "" : "Faça uma captura no osciloscópio primeiro";
  $("#repTitle").placeholder = L.scope ? modelTitle(L.scope.model) : "Teste";
}

/* so o grafico, sem legenda: a do relatorio e escrita ao lado, em tabela */
function chartPng() {
  const hover = L.hoverX;
  L.hoverX = null; L.dpr = 3; drawScope();
  const u = $("#scope").toDataURL("image/png");
  L.dpr = null; L.hoverX = hover; drawScope();
  return u.split(",")[1];
}
async function saveReport() {
  if (RP.busy || !L.scope) return;
  RP.busy = true; renderReport(); $("#repMsg").innerHTML = "";
  const r = cmpOn(), names = L.scope.names;
  const res = await api("report", {
    project: buildProject(), project_path: S.projectPath, seq: L.scope.seq,
    title: $("#repTitle").value.trim() || modelTitle(L.scope.model), author: $("#repAuthor").value.trim(), notes: $("#repNotes").value,
    hidden: names.filter(n => L.hidden[n]), trigger: L.scope.pre > 0 && !L.scopeForced ? L.scopeTrig : "", forced: !!L.scopeForced,
    compare: !!r, pairs: C.pairs, shift: r && !r.auto ? r.shift : null,
    chart: chartPng(), figure: cmpFigure().toDataURL("image/png").split(",")[1],
  });
  RP.busy = false; renderReport();
  if (res.error) { $("#repMsg").innerHTML = msgBox("err", esc(res.error.message), res.error.details); return; }
  RP.last = res;
  $("#repMsg").innerHTML = msgBox("ok", `<b>Relatório salvo.</b> A pasta tem o relatório, a figura, os dados e uma cópia do projeto.<br><code>${esc(res.folder)}</code>` +
    (res.pdf ? "" : "<br>Não consegui criar o PDF (o Edge não respondeu). Abra o relatório e use Imprimir → Salvar como PDF.") +
    `<div class="row" style="margin-top:8px"><button class="primary" data-rep="file">Abrir o relatório</button><button data-rep="folder">Abrir a pasta</button></div>`);
}
function bindReport(author) {
  $("#repAuthor").value = author || "";
  $("#repSave").onclick = saveReport;
  $("#repMsg").addEventListener("click", e => {
    const a = e.target.dataset.rep; if (!a || !RP.last) return;
    api("report_open", { path: a === "folder" ? RP.last.folder : RP.last.pdf || RP.last.html }).then(r => r.error && toast(r.error.message));
  });
}
