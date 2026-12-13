/* plecs2mcu - interface: estado, passo 1 (modelo), projeto e passo 3 (gravar) */
"use strict";

const TOKEN = new URLSearchParams(location.search).get("t") || "";
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];

const S = {
  boards: [], board: null, model: null, cs: null, projectPath: null, dirty: false, step: 1,
  inCfg: {}, outCfg: {}, params: {}, ts: null,
  opts: { float: true, stop: true, out: "" },
  valid: null, validErr: null, job: null, codeTab: null,
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmt(x) { return (+(+x).toPrecision(4)).toLocaleString("pt-BR"); }
function msgBox(kind, html, details) {
  return `<div class="msg ${kind}">${html}` +
    (details ? `<details><summary>Detalhes técnicos</summary><pre>${esc(details)}</pre></details>` : "") + "</div>";
}
function toast(t) {
  const el = $("#toast"); el.textContent = t; el.classList.add("show");
  clearTimeout(toast.h); toast.h = setTimeout(() => el.classList.remove("show"), 2200);
}

async function api(name, body = {}) {
  try {
    const r = await fetch("/api/" + name, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN },
      body: JSON.stringify(body),
    });
    return await r.json();
  } catch (e) {
    return { error: { message: "A interface perdeu contato com o programa. Feche esta janela e abra de novo.", details: String(e) } };
  }
}

/* ------------------------------------------------------------ navegacao */
function go(n) {
  S.step = n;
  $$(".page").forEach(p => p.classList.toggle("active", +p.dataset.page === n));
  updateSteps();
  if (n === 4) enterLive();
}

function updateSteps() {
  const st = {
    1: S.cs ? (S.cs.problems.length ? "bad" : "done") : "",
    2: S.valid ? "done" : (S.validErr && S.cs ? "bad" : ""),
    3: S.job && S.job.state === "ok" ? "done" : (S.job && S.job.state === "erro" ? "bad" : ""),
    4: L.st && L.st.connected && L.st.info ? "done" : "",
  };
  $$(".step").forEach(b => {
    const n = +b.dataset.step;
    b.className = "step" + (n === S.step ? " active" : "") + (st[n] ? " " + st[n] : "");
  });
  const name = S.projectPath ? S.projectPath.split(/[\\/]/).pop() : "Projeto novo";
  $("#projName").textContent = name + (S.dirty ? " •" : "") + (S.cs ? `  —  ${S.cs.path}` : "");
  $("#stepsFoot").innerHTML = S.board ? `${esc(S.board.name)}<br>${esc(S.board.mcu)}, ${S.board.mhz} MHz` : "";
}

function markDirty() { S.dirty = true; updateSteps(); }

/* --------------------------------------------------------------- passo 1 */
async function loadModel(path, quiet) {
  path = (path || "").trim().replace(/^"|"$/g, "");
  if (!path) { $("#modelMsg").innerHTML = msgBox("err", "Informe o caminho do arquivo .plecs."); return false; }
  $("#modelMsg").innerHTML = msgBox("info", "Lendo o modelo…");
  const r = await api("model", { path });
  if (r.error) {
    $("#modelMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details);
    S.model = null; S.cs = null; renderModel(); return false;
  }
  S.model = r;
  $("#modelPath").value = r.path;
  $("#modelMsg").innerHTML = quiet ? "" : msgBox("ok", `Encontrei ${r.cscripts.length} bloco${r.cscripts.length > 1 ? "s" : ""} C-Script em <b>${esc(r.name)}</b>.` +
    (r.cscripts.length > 1 ? " Escolha qual vai para a placa." : ""));
  const ok = r.cscripts.filter(c => !c.problems.length);
  if (!quiet) { S.cs = null; if (r.cscripts.length === 1) selectCs(0, true); }
  renderModel();
  return true;
}

function selectCs(i, keep) {
  const cs = S.model.cscripts[i];
  if (S.cs && S.cs.path === cs.path) return;
  S.cs = cs;
  const inC = {}, outC = {};
  for (const s of cs.inputs) inC[s.name] = (keep && S.inCfg[s.name]) || defIn();
  for (const s of cs.outputs) outC[s.name] = (keep && S.outCfg[s.name]) || defOut();
  S.inCfg = inC; S.outCfg = outC; S.params = {}; S.ts = null;
  S.codeTab = null;
  markDirty();
  renderModel(); renderWiring(); scheduleValidate();
}

function renderModel() {
  const m = S.model;
  if (!m) { $("#csList").innerHTML = ""; $("#csDetail").innerHTML = ""; updateSteps(); return; }
  $("#csList").innerHTML = m.cscripts.map((c, i) => {
    const sel = S.cs && S.cs.path === c.path ? " sel" : "";
    const chips = [
      `<span class="chip in">${c.inputs.length} entrada${c.inputs.length === 1 ? "" : "s"}</span>`,
      `<span class="chip out">${c.outputs.length} saída${c.outputs.length === 1 ? "" : "s"}</span>`,
      c.ts ? `<span class="chip">${fmt(c.ts * 1e6)} µs · ${fmt(1 / c.ts / 1e3)} kHz</span>` : "",
      c.disc_states ? `<span class="chip">${c.disc_states} estados</span>` : "",
      `<span class="chip">${c.code_lines} linhas</span>`,
      ...c.problems.map(p => `<span class="chip bad">${esc(p)}</span>`),
    ].join("");
    return `<button class="card${sel}" data-cs="${i}"><h3>${esc(c.name)}</h3><div class="path">${esc(c.path)}</div><div class="chips">${chips}</div></button>`;
  }).join("");
  renderCsDetail();
  updateSteps();
}

const SECTION_NAMES = { Declarations: "Declarações", StartFcn: "Start", OutputFcn: "Output", UpdateFcn: "Update", TerminateFcn: "Terminate", DerivativeFcn: "Derivative" };

function renderCsDetail() {
  const c = S.cs, box = $("#csDetail");
  if (!c) { box.innerHTML = ""; return; }
  let h = "";
  if (c.problems.length)
    h += msgBox("err", "<b>Este C-Script ainda não pode ir para a placa:</b><ul>" + c.problems.map(p => `<li>${esc(p)}</li>`).join("") + "</ul>");
  const secs = Object.keys(c.code);
  if (!S.codeTab || !c.code[S.codeTab]) S.codeTab = c.code.OutputFcn ? "OutputFcn" : secs[0];
  h += `<div class="panel"><b>Código do C-Script</b> <span class="hint">(só leitura — edite no PLECS)</span><div class="tabs" style="margin-top:8px">` +
    secs.map(s => `<button data-tab="${s}" class="${s === S.codeTab ? "on" : ""}">${SECTION_NAMES[s] || s}</button>`).join("") +
    `</div><pre class="code">${esc(c.code[S.codeTab] || "")}</pre></div>`;
  if (c.params.length) {
    h += `<div class="panel"><b>Parâmetros do bloco</b><table class="params">` + c.params.map((p, k) => {
      if (p.value) return `<tr><td>${k + 1}.</td><td><code>${esc(p.expr)}</code></td><td>= ${esc(p.value.join(", "))}</td></tr>`;
      const v = S.params[p.expr] ?? "";
      return `<tr><td>${k + 1}.</td><td><code>${esc(p.expr)}</code></td><td><input class="param${v === "" ? " bad" : ""}" data-expr="${esc(p.expr)}" value="${esc(v)}" placeholder="valor (ex.: 1e-3 ou [1 2 3])"></td>` +
        `<td class="hint">vem do workspace do PLECS: informe o número</td></tr>`;
    }).join("") + "</table></div>";
  }
  h += `<div class="row actions"><button class="primary" id="goStep2">Próximo: ligações →</button></div>`;
  box.innerHTML = h;
}

/* -------------------------------------------------------------- projeto */
function resetAll() {
  Object.assign(S, { model: null, cs: null, projectPath: null, dirty: false, inCfg: {}, outCfg: {}, params: {}, ts: null,
    opts: { float: true, stop: true, out: "" }, valid: null, validErr: null, job: null });
  $("#modelPath").value = ""; $("#modelMsg").innerHTML = ""; $("#jobBox").innerHTML = "";
}

async function setBoard(id) {
  const r = await api("board", { id });
  if (r.error) { toast(r.error.message); return false; }
  S.board = r; return true;
}

async function openProject(path) {
  const r = await api("open_project", { path });
  if (r.error) { toast(r.error.message); return; }
  const p = r.project;
  resetAll();
  S.projectPath = r.path;
  await setBoard(p.placa || "nucleo_f401re");
  if (!(await loadModel(p.modelo, true))) { go(1); updateSteps(); return; }
  const i = S.model.cscripts.findIndex(c => c.path === p.cscript || c.name === p.cscript);
  S.cs = null;
  selectCs(i >= 0 ? i : 0);
  applyIo(p);
  S.dirty = false;
  renderModel(); renderWiring(); await validate();
  $("#modelMsg").innerHTML = "";
  go(S.valid ? 3 : 2);
  toast("Projeto aberto");
}

async function saveProject(as) {
  if (!S.cs) { toast("Escolha um C-Script antes de salvar."); return false; }
  let path = S.projectPath;
  if (as || !path) {
    const sug = S.projectPath || (S.model ? S.model.path.replace(/\.plecs$/i, `_${S.board.id}.json`) : "");
    const r = await api("browse", { kind: "save", initial: sug, name: sug.split(/[\\/]/).pop() });
    if (!r.path) return false;
    path = r.path;
  }
  const r = await api("save_project", { path, project: buildProject() });
  if (r.error) { toast(r.error.message); return false; }
  S.projectPath = r.path; S.dirty = false; updateSteps();
  toast("Projeto salvo");
  scheduleValidate();
  return true;
}

/* -------------------------------------------------------------- passo 3 */
function renderRunSummary() {
  const v = S.valid;
  $("#needValid").style.display = v ? "none" : "";
  $("#runArea").style.display = v ? "" : "none";
  if (!v) return;
  let h = `<div class="summary-grid">
    <div class="stat"><div class="k">C-Script</div><div class="v" style="font-size:15px">${esc(v.cscript)}</div></div>
    <div class="stat"><div class="k">Placa</div><div class="v" style="font-size:15px">${esc(v.board)}</div></div>
    <div class="stat"><div class="k">Período</div><div class="v">${fmt(v.budget_us)} µs</div></div>
    <div class="stat"><div class="k">Frequência da tarefa</div><div class="v">${fmt(v.freq_khz)} kHz</div></div></div>`;
  h += `<table class="sum">` + v.rows.map(r => r.dir === "in"
    ? `<tr><td><b>${esc(pinOut(r.pin))}</b> <span class="hint">${r.pin}</span></td><td class="arrow">→</td><td><code>${r.sig}</code></td><td class="hint">${esc(r.desc)}</td></tr>`
    : `<tr><td><code>${r.sig}</code></td><td class="arrow">→</td><td><b>${esc(pinOut(r.pin))}</b> <span class="hint">${r.pin}</span></td><td class="hint">${esc(r.desc)}</td></tr>`).join("") + "</table>";
  if (v.warnings.length) h += msgBox("warn", "<b>Avisos:</b><ul>" + v.warnings.map(w => `<li>${esc(w)}</li>`).join("") + "</ul>");
  h += `<div class="hint" style="margin-top:8px">Código gerado em <code>${esc(v.out)}</code></div>`;
  $("#runSummary").innerHTML = h;
}

async function run(action) {
  const r = await api("run", { action, project: buildProject(), project_path: S.projectPath });
  if (r.error) { $("#jobBox").innerHTML = msgBox("err", esc(r.error.message), r.error.details); return; }
  S.job = r; renderJob();
  $("#btnBuild").disabled = $("#btnFlash").disabled = true;
  const poll = async () => {
    const j = await api("job");
    if (j.error) { S.job = { state: "erro", steps: [], error: j.error, result: {} }; }
    else S.job = j;
    renderJob();
    if (S.job.state === "rodando") setTimeout(poll, 400);
    else { $("#btnBuild").disabled = $("#btnFlash").disabled = false; updateSteps(); }
  };
  setTimeout(poll, 300);
}

function renderJob() {
  const j = S.job;
  if (!j) { $("#jobBox").innerHTML = ""; return; }
  let h = `<div class="job">` + j.steps.map(s =>
    `<div class="jstep"><span class="dot ${s.state}">${s.state === "ok" ? "✓" : s.state === "erro" ? "!" : ""}</span>${esc(s.label)}</div>`).join("");
  const r = j.result || {};
  if (j.state === "ok") {
    const fp = r.flash / (r.flash_kb * 1024) * 100, rp = r.ram / (r.ram_kb * 1024) * 100;
    h += `<div class="summary-grid">
      <div class="stat"><div class="k">Flash usada</div><div class="v">${fmt(r.flash / 1024)} KB <span class="hint">de ${r.flash_kb} KB</span></div><div class="bar"><div style="width:${Math.max(fp, 1)}%"></div></div></div>
      <div class="stat"><div class="k">RAM usada</div><div class="v">${fmt(r.ram / 1024)} KB <span class="hint">de ${r.ram_kb} KB</span></div><div class="bar"><div style="width:${Math.max(rp, 1)}%"></div></div></div></div>`;
    h += j.action === "gravar"
      ? msgBox("ok", `<b>Pronto! A placa já está rodando o C-Script.</b> O LED pisca para mostrar que está vivo. ` +
        `Veja as medidas e as formas de onda no painel ao vivo.`) +
        `<div class="row"><button class="primary" id="btnLive">Abrir o painel ao vivo →</button></div>`
      : msgBox("ok", "<b>Compilou sem erros.</b> Use “Compilar e gravar” para enviar à placa.");
    if (r.warnings && r.warnings.length) h += msgBox("warn", "<b>Avisos do compilador:</b>", r.warnings.join("\n"));
  } else if (j.state === "erro" && j.error) {
    h += msgBox("err", esc(j.error.message), j.error.details);
  } else if (j.state === "rodando") {
    h += `<div class="hint">Trabalhando… ${j.elapsed ?? ""} s</div>`;
  }
  if (r.out) h += `<div class="row" style="margin-top:10px"><button class="link" id="btnFolder" data-path="${esc(r.out)}">Abrir a pasta do código gerado</button></div>`;
  $("#jobBox").innerHTML = h + "</div>";
}

/* -------------------------------------------------------------- eventos */
function bind() {
  bindLive();
  $$(".step").forEach(b => b.addEventListener("click", () => go(+b.dataset.step)));
  $("#btnBrowseModel").onclick = async () => {
    const r = await api("browse", { kind: "plecs", initial: $("#modelPath").value });
    if (r.path) { $("#modelPath").value = r.path; loadModel(r.path); }
  };
  $("#btnLoadModel").onclick = () => loadModel($("#modelPath").value);
  $("#modelPath").addEventListener("keydown", e => { if (e.key === "Enter") loadModel(e.target.value); });
  $("#csList").addEventListener("click", e => {
    const c = e.target.closest(".card"); if (c) selectCs(+c.dataset.cs);
  });
  $("#csDetail").addEventListener("click", e => {
    const t = e.target.closest("[data-tab]");
    if (t) { S.codeTab = t.dataset.tab; renderCsDetail(); }
    if (e.target.id === "goStep2") go(2);
  });
  $("#csDetail").addEventListener("change", e => {
    if (!e.target.classList.contains("param")) return;
    S.params[e.target.dataset.expr] = e.target.value.trim();
    e.target.classList.toggle("bad", !e.target.value.trim());
    markDirty(); scheduleValidate();
  });
  $("#wiring").addEventListener("change", onWiringChange);
  $("#boardSel").onchange = async e => {
    if (await setBoard(e.target.value)) {
      for (const c of [...Object.values(S.inCfg), ...Object.values(S.outCfg)]) c.pino = "";
      markDirty(); renderWiring(); scheduleValidate();
    }
  };
  $("#tsInput").onchange = e => {
    const v = parseFloat(e.target.value);
    S.ts = v > 0 ? v * 1e-6 : null;
    markDirty(); renderWiring(); scheduleValidate();
  };
  $("#optFloat").onchange = e => { S.opts.float = e.target.checked; markDirty(); };
  $("#optStop").onchange = e => { S.opts.stop = e.target.checked; markDirty(); };
  $("#optOut").onchange = e => { S.opts.out = e.target.value.trim(); markDirty(); scheduleValidate(); };
  $("#btnBuild").onclick = () => run("compilar");
  $("#btnFlash").onclick = () => run("gravar");
  $("#jobBox").addEventListener("click", e => {
    if (e.target.id === "btnLive") go(4);
    if (e.target.id === "btnFolder") api("open_folder", { path: e.target.dataset.path }).then(r => r.error && toast(r.error.message));
  });
  $("#btnNew").onclick = () => {
    if (S.dirty && !confirm("Descartar as alterações não salvas?")) return;
    resetAll(); renderModel(); renderWiring(); renderValidation(); go(1);
  };
  $("#btnOpen").onclick = async () => {
    if (S.dirty && !confirm("Descartar as alterações não salvas?")) return;
    const r = await api("browse", { kind: "json", initial: S.projectPath || "" });
    if (r.path) openProject(r.path);
  };
  $("#btnSave").onclick = () => saveProject(false);
  $("#btnSaveAs").onclick = () => saveProject(true);
  document.addEventListener("keydown", e => {
    if (e.ctrlKey && e.key.toLowerCase() === "s") { e.preventDefault(); saveProject(false); }
  });
}

async function init() {
  bind();
  const r = await api("start");
  if (r.error) { $("#modelMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details); return; }
  S.boards = r.boards;
  $("#boardSel").innerHTML = r.boards.map(b => `<option value="${b.id}">${esc(b.name)} — ${esc(b.mcu)}</option>`).join("");
  await setBoard(r.boards[0].id);
  if (r.last_project) {
    $("#modelMsg").innerHTML = msgBox("info", `Último projeto: <button class="link" id="openLast">${esc(r.last_project)}</button>`);
    $("#openLast").onclick = () => openProject(r.last_project);
  } else if (r.last_model) $("#modelPath").value = r.last_model;
  renderWiring(); renderRunSummary(); go(1);
  setInterval(() => api("ping"), 5000); api("ping");
}

window.addEventListener("beforeunload", e => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
init();
