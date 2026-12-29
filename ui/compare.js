/* Passo 4: compara a captura da placa com a curva do PLECS (o calculo fica em p2m/plecs_cmp.py) */
"use strict";

const C = { key: "", models: [], ref: null, res: null, pairs: {}, busy: "", token: 0, load: 0 };

const cmpNum = v => v === 0 ? "0" : (Math.abs(v) < 1e-7 ? v.toExponential(1).replace(".", ",")
  : v.toLocaleString("pt-BR", { maximumSignificantDigits: 2, maximumFractionDigits: 10 }));
const cmpPct = r => { const p = r.span ? r.max / r.span * 100 : NaN; return !isFinite(p) ? "—" : p < 0.01 ? "menos de 0,01 %" : `${cmpNum(p)} %`; };
/* o resultado so vale para a captura que esta na tela */
const cmpOn = () => C.res && L.scope && C.res.seq === L.scope.seq ? C.res : null;
const cmpRow = k => { const r = cmpOn(); return r && r.rows[k] && r.rows[k].curve !== null ? r.rows[k] : null; };

/* ------------------------------------------------ modelo e Scope do projeto */
async function cmpProject() {
  if (!S.blocks.length) { C.key = ""; C.models = []; fillCmpModels(); return; }
  const project = buildProject(), key = JSON.stringify([S.projectPath, project.blocos]);
  if (key === C.key) return;
  C.key = key;
  const r = await api("plecs_info", { project, project_path: S.projectPath });
  if (C.key !== key) return;
  C.models = r.error ? [] : r.models;
  fillCmpModels();
}
function fillCmpModels() {
  $("#cmpModel").innerHTML = C.models.map((m, i) => `<option value="${i}">${esc(m.name)}</option>`).join("") || `<option value="">nenhum</option>`;
  fillCmpScopes();
}
function fillCmpScopes() {
  const m = C.models[+$("#cmpModel").value];
  $("#cmpScope").innerHTML = m && m.scopes.length ? m.scopes.map(s => `<option value="${esc(s)}">${esc(s.replace(/\s+/g, " "))}</option>`).join("")
    : `<option value="">nenhum</option>`;
  renderCmpState();
}

/* ------------------------------------------------ buscar a curva */
function renderCmpState() {
  const ok = !!(C.models.length && $("#cmpScope").value);
  $("#cmpRun").disabled = !ok || !!C.busy;
  $("#cmpRun").title = ok ? "" : "O modelo do projeto precisa ter um Scope com os sinais que você quer comparar";
  $("#cmpFile").disabled = !!C.busy;
  $("#cmpState").className = "pill" + (C.busy ? " wait" : "");
  $("#cmpState").textContent = C.busy || (C.ref ? `curva: ${C.ref.source}` : "");
}
async function cmpLoad(text, name, body) {
  const mine = ++C.load;
  C.busy = text; $("#cmpMsg").innerHTML = ""; renderCmpState();
  /* o PLECS para tudo enquanto uma janela dele espera resposta (recuperar modelo, salvar...) */
  const slow = setTimeout(() => {
    if (mine === C.load && C.busy) $("#cmpMsg").innerHTML = msgBox("warn", "<b>O PLECS ainda não terminou.</b> Se o modelo costuma simular rápido, " +
      `veja se o PLECS está com uma janela aberta esperando uma resposta sua. <button data-cmpact="stop">Desistir</button>`);
  }, 8000);
  const r = await api(name, body);
  clearTimeout(slow);
  if (mine !== C.load) return;                 /* a pessoa desistiu */
  C.busy = "";
  if (r.error) $("#cmpMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details);
  else {
    C.ref = r; C.res = null; C.pairs = {};
    if (!L.scope) toast("Curva pronta. Faça uma captura no osciloscópio para comparar.");
  }
  renderCmpState();
  if (!r.error) await cmpRun();
}
async function cmpOpenFile() {
  const m = C.models[+$("#cmpModel").value];
  const f = await api("browse", { kind: "curva", initial: m ? m.path : S.projectPath || "" });
  if (f.path) await cmpLoad("lendo a curva…", "plecs_file", { path: f.path });
}
function cmpStop() { C.load++; C.busy = ""; $("#cmpMsg").innerHTML = ""; renderCmpState(); }
function cmpClear() { C.ref = C.res = null; C.pairs = {}; $("#cmpMsg").innerHTML = ""; $("#cmpOut").innerHTML = ""; renderCmpState(); drawScope(); }

/* ------------------------------------------------ comparar */
async function cmpRun(shift = null) {
  if (!C.ref || !L.scope) { if (!C.ref) $("#cmpOut").innerHTML = ""; return; }
  const seq = L.scope.seq, token = ++C.token;
  const r = await api("compare", { seq, pairs: C.pairs, shift, ts: S.valid ? S.valid.ts : null });
  if (token !== C.token || !L.scope || L.scope.seq !== seq) return;      /* ja chegou outra captura */
  $("#cmpMsg").innerHTML = r.error ? msgBox("err", esc(r.error.message), r.error.details)
    : r.notes.length ? msgBox("info", r.notes.map(esc).join("<br>")) : "";
  C.res = r.error ? null : r;
  renderCmpOut();
  drawScope();
}
function renderCmpOut() {
  const box = $("#cmpOut"), r = cmpOn();
  if (!r) { box.innerHTML = ""; return; }
  if (box.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;   /* escolhendo uma curva agora */
  const names = L.scope.names;
  const opts = cur => `<option value="">— nenhuma —</option>` + r.curves.map((c, i) => `<option value="${i}"${i === cur ? " selected" : ""}>${esc(c)}</option>`).join("");
  box.innerHTML = `<table class="sum stats cmp"><tr><th>Sinal da placa</th><th style="text-align:left">Curva do PLECS</th><th>Maior diferença</th><th>em</th><th>Diferença típica</th><th>Maior, em % da variação</th></tr>` +
    r.rows.map(w => `<tr><td><span class="sw" style="background:${SERIES[w.ch % 8]}"></span> <code>${esc(names[w.ch])}</code></td>` +
      `<td style="text-align:left"><select data-cmp="${w.ch}">${opts(w.curve)}</select></td>` +
      (w.curve === null ? `<td colspan="4" class="hint" style="text-align:center">sem curva: escolha uma para comparar</td>`
        : `<td><b>${cmpNum(w.max)}</b></td><td>${w.max ? fmtT(w.at) : "—"}</td><td>${cmpNum(w.rms)}</td><td>${cmpPct(w)}</td>`) + "</tr>").join("") + "</table>" +
    `<div class="row cmpfoot"><span>O t = 0 da captura caiu em <b>${(r.offset * 1e3).toLocaleString("pt-BR", { maximumFractionDigits: 4 })} ms</b> da simulação${r.auto ? "" : " (escolhido por você)"}.</span>` +
    `<button data-cmpact="-1"${r.shift <= r.lo ? " disabled" : ""} title="Compara um passo antes">◀ 1 ${r.unit}</button>` +
    `<button data-cmpact="1"${r.shift >= r.hi ? " disabled" : ""} title="Compara um passo depois">1 ${r.unit} ▶</button>` +
    (r.auto ? "" : `<button data-cmpact="auto">Achar sozinho</button>`) + `</div>` +
    `<div class="row"><button data-cmpact="fig">Salvar figura</button><button data-cmpact="csv">Salvar dados (CSV)</button><button data-cmpact="off">Tirar a curva</button>` +
    `<span class="hint" style="align-self:center">No gráfico: linha fina = placa, faixa clara da mesma cor = PLECS.</span></div>`;
}

/* ------------------------------------------------ desenho (chamado por drawScope) */
function cmpRange(k, see) { const r = cmpRow(k); if (r) r.line[1].forEach(see); }
function cmpDraw(c, g) {
  c.lineWidth = 7; c.lineJoin = "round"; c.globalAlpha = 0.35;
  for (const k of g.vis) {
    const r = cmpRow(k);
    if (!r) continue;
    c.strokeStyle = SERIES[k % 8];
    c.beginPath();
    r.line[0].forEach((t, i) => { const x = g.x(t), y = g.y(r.line[1][i]); i ? c.lineTo(x, y) : c.moveTo(x, y); });
    c.stroke();
  }
  c.globalAlpha = 1;
}
function cmpTip(k, i) {
  const r = cmpRow(k);
  return !r || r.ref[i] === null ? "" : ` <span class="hint">PLECS ${fmtV(r.ref[i])}</span>`;
}

/* ------------------------------------------------ salvar */
function cmpStamp() {
  const t = scopeTime(), p2 = n => String(n).padStart(2, "0");
  return [t.getFullYear(), p2(t.getMonth() + 1), p2(t.getDate()), p2(t.getHours()), p2(t.getMinutes()), p2(t.getSeconds())].join("-");
}
function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function cmpCsv() {
  const r = cmpOn(); if (!r) return;
  exportCsv(r.rows.filter(w => w.curve !== null).map(w => ({ name: `PLECS ${r.curves[w.curve]}`, data: w.ref })), `comparacao_${cmpStamp()}.csv`);
}
/* "Modelo/CTRL + Modelo/PLANTA" vira "Modelo (CTRL + PLANTA)" */
function modelTitle(model) {
  const parts = model.split(" + "), base = parts[0].split("/")[0] + "/";
  return parts.every(p => p.startsWith(base)) ? `${base.slice(0, -1)} (${parts.map(p => p.slice(base.length)).join(" + ")})` : model;
}
/* figura pronta para relatorio: fundo branco, 3x a resolucao da tela, com a legenda e as diferencas */
function cmpFigure() {
  const r = cmpOn(), all = r ? r.rows : L.scope.names.map((_, ch) => ({ ch, curve: null }));
  const Z = 3, hover = L.hoverX, W = $("#scope").clientWidth, H = $("#scope").clientHeight;
  const rows = all.filter(w => !L.hidden[L.scope.names[w.ch]]), pad = 16, line = 22, top = 34 + rows.length * line + 8;
  L.hoverX = null; L.dpr = Z; drawScope();
  const cv = document.createElement("canvas");
  cv.width = W * Z; cv.height = (H + top + 26) * Z;
  const c = cv.getContext("2d");
  c.scale(Z, Z); c.fillStyle = "#fff"; c.fillRect(0, 0, W, H + top + 26);
  c.drawImage($("#scope"), 0, 0, W * Z, H * Z, 0, top, W, H);
  L.dpr = null; L.hoverX = hover; drawScope();
  c.fillStyle = "#1d2530"; c.textBaseline = "middle"; c.font = "600 15px Segoe UI, sans-serif";
  c.fillText(`${r ? "Placa × PLECS" : "Placa"}: ${modelTitle(L.scope.model)}`, pad, 18, W - 2 * pad);
  rows.forEach((w, i) => {
    const y = 34 + i * line + line / 2, col = SERIES[w.ch % 8];
    c.strokeStyle = col;
    if (w.curve !== null) { c.globalAlpha = 0.35; c.lineWidth = 7; c.beginPath(); c.moveTo(pad, y); c.lineTo(pad + 26, y); c.stroke(); }
    c.globalAlpha = 1; c.lineWidth = 2; c.beginPath(); c.moveTo(pad, y); c.lineTo(pad + 26, y); c.stroke();
    c.fillStyle = "#1d2530"; c.font = "600 13px Segoe UI, sans-serif"; c.fillText(L.scope.names[w.ch], pad + 36, y);
    const x = pad + 36 + c.measureText(L.scope.names[w.ch]).width + 10;
    c.fillStyle = "#4b5563"; c.font = "13px Segoe UI, sans-serif";
    c.fillText(w.curve === null ? (r ? "só na placa" : "") : `PLECS: ${r.curves[w.curve]} · maior diferença ${cmpNum(w.max)}` +
      (w.span ? ` (${cmpPct(w)} da variação)` : ""), x, y, W - x - pad);
  });
  c.fillStyle = "#66707d"; c.font = "12px Segoe UI, sans-serif";
  c.fillText((r ? `Linha fina: placa. Faixa clara: PLECS (${r.source}). ` : "") + `Captura de ${scopeTime().toLocaleString("pt-BR")}.`, pad, top + H + 12, W - 2 * pad);
  return cv;
}

function bindCmp() {
  $("#cmpModel").onchange = fillCmpScopes;
  $("#cmpScope").onchange = renderCmpState;
  $("#cmpRun").onclick = () => cmpLoad("simulando no PLECS…", "plecs_run", {
    project: buildProject(), project_path: S.projectPath, model: C.models[+$("#cmpModel").value].path,
    scope: $("#cmpScope").value, live: $("#cmpLive").checked });
  $("#cmpFile").onclick = cmpOpenFile;
  $("#cmpMsg").addEventListener("click", e => { if (e.target.dataset.cmpact === "stop") cmpStop(); });
  $("#cmpOut").addEventListener("change", e => {
    const k = e.target.dataset.cmp; if (k === undefined) return;
    C.pairs[k] = e.target.value === "" ? null : +e.target.value;
    e.target.blur();
    cmpRun(C.res && !C.res.auto ? C.res.shift : null);
  });
  $("#cmpOut").addEventListener("click", e => {
    const a = e.target.dataset.cmpact, r = cmpOn(); if (!a || !r) return;
    if (a === "fig") cmpFigure().toBlob(b => saveBlob(b, `comparacao_${cmpStamp()}.png`), "image/png");
    else if (a === "csv") cmpCsv();
    else if (a === "off") cmpClear();
    else cmpRun(a === "auto" ? null : r.shift + +a);
  });
}
