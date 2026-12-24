/* plecs2mcu - interface: estado, passo 1 (blocos), projeto e passo 3 (gravar) */
"use strict";

const TOKEN = new URLSearchParams(location.search).get("t") || "";
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];

const S = {
  boards: [], board: null, blocks: [], sel: -1, pick: null, pickCoder: null, projectPath: null, dirty: false, step: 1,
  inCfg: {}, outCfg: {}, ts: null, brk: defBrk(),
  opts: { float: true, stop: true, out: "", arm: false },
  extra: {},                                 /* campos do projeto que a tela nao edita (ex.: ferramentas) */
  valid: null, validErr: null, job: null, codeTab: null,
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmt(x) { return (+(+x).toPrecision(4)).toLocaleString("pt-BR"); }
/* Campos de numero sao texto: com o Windows em ingles, <input type="number"> engole a virgula
   (0,5 virava 05 = 5). Aceita virgula ou ponto; qualquer outra coisa da NaN. */
function parseNum(t) {
  const s = String(t ?? "").trim().replace("\u2212", "-");
  return /^[+-]?(\d+([.,]\d*)?|[.,]\d+)(e[+-]?\d+)?$/i.test(s) ? Number(s.replace(",", ".")) : NaN;
}
function numText(v) { return v === "" || v === null || v === undefined ? "" : String(v).replace(".", ","); }
function badNum(t) { toast(`"${String(t).trim()}" não é um número. Use, por exemplo, 0,5 ou 0.5.`); }
function msgBox(kind, html, details) {
  return `<div class="msg ${kind}">${html}` +
    (details ? `<details><summary>Detalhes técnicos</summary><pre>${esc(details)}</pre></details>` : "") + "</div>";
}
function toast(t) {
  const el = $("#toast"); el.textContent = t; el.classList.add("show");
  clearTimeout(toast.h); toast.h = setTimeout(() => el.classList.remove("show"), Math.max(2200, t.length * 60));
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

/* ------------------------------------------------------- vida do programa
   Uma resposta fica aberta enquanto esta janela existir; e assim que o programa sabe que ela
   esta aberta. (Um cronometro nao serve: escondida por minutos, o navegador o atrasa para 1 vez
   por minuto, e o programa achava que a janela tinha sido fechada.) */
async function holdOpen() {
  if (navigator.locks) navigator.locks.request("coder_gen", { mode: "shared" }, () => new Promise(() => {}));
  for (let fails = 0; fails < 4;) {
    try {
      const r = await fetch("/api/hold", { method: "POST", headers: { "X-Token": TOKEN }, body: "{}" });
      if (!r.ok) throw new Error(r.status);
      fails = 0;
      const rd = r.body.getReader();
      while (!(await rd.read()).done);
    } catch (e) { /* o programa fechou ou a conexao caiu: tenta de novo */ }
    fails++;
    await new Promise(ok => setTimeout(ok, 400));
  }
  programLost();
}
function programLost() {
  S.lost = true;
  $("#lostBar").style.display = "";
  L.running = false; L.st = null;            /* nada de deixar "ARMADA" e valores velhos na tela */
  renderLive();
}

/* ------------------------------------------------------------ navegacao */
function go(n) {
  S.step = n;
  $$(".page").forEach(p => p.classList.toggle("active", +p.dataset.page === n));
  updateSteps();
  if (n === 4) enterLive();
  else syncCheck();
}

function updateSteps() {
  const st = {
    1: S.blocks.length ? (S.blocks.some(b => b.problems.length) ? "bad" : "done") : "",
    2: S.valid ? "done" : (S.validErr && S.blocks.length ? "bad" : ""),
    3: S.job && S.job.state === "ok" ? "done" : (S.job && S.job.state === "erro" ? "bad" : ""),
    4: L.st && L.st.connected && L.st.info ? "done" : "",
  };
  $$(".step").forEach(b => {
    const n = +b.dataset.step;
    b.className = "step" + (n === S.step ? " active" : "") + (st[n] ? " " + st[n] : "");
  });
  const name = S.projectPath ? S.projectPath.split(/[\\/]/).pop() : "Projeto novo";
  $("#projName").textContent = name + (S.dirty ? " •" : "") + (S.blocks.length ? `  —  ${S.blocks.map(b => b.name).join(" + ")}` : "");
}

/* rodape da barra lateral: menu suspenso com as placas suportadas (montado uma vez) */
function renderBoardList() {
  $("#stepsFoot").innerHTML = `<details class="foot-boards"><summary>Placas suportadas (${S.boards.length})</summary>` +
    S.boards.map(b => `<div class="foot-board">${esc(b.name)}<small>${esc(b.mcu)}, ${b.mhz} MHz</small>` +
      (b.datasheet ? `<a href="${esc(b.datasheet)}" target="_blank" rel="noopener">Datasheet ↗</a>` : "") +
      `</div>`).join("") + `</details>`;
}

function markDirty() { S.dirty = true; updateSteps(); }

/* ---------------------------------------------------------- passo 1: blocos */
function uniqueName(base) {
  let n = base || "bloco", k = 2;
  while (S.blocks.some(b => b.name === n)) n = `${base} ${k++}`;
  return n;
}

/* le a descricao de blocos no servidor (codigo, entradas, saidas, problemas) */
async function describeBlocks(specs) {
  const r = await api("blocks", { blocos: specs, project_path: S.projectPath });
  if (r.error) { toast(r.error.message); return null; }
  return r.blocks.map((b, i) => Object.assign(b, { paramVals: Object.assign({}, specs[i].parametros || b.params_user || {}) }));
}

async function addBlock(spec) {
  const r = await describeBlocks([spec]);
  if (!r) return false;
  const b = r[0];
  b.name = uniqueName(b.name);
  S.blocks.push(b);
  S.sel = S.blocks.length - 1; S.codeTab = null;
  syncCfg(); markDirty();
  renderBlocks(); renderWiring(); scheduleValidate();
  syncCheck();
  return true;
}

function removeBlock(i) {
  const b = S.blocks[i];
  if (!confirm(`Remover o bloco ${b.name}? As ligações dele serão perdidas.`)) return;
  S.blocks.splice(i, 1);
  S.sel = Math.min(S.sel, S.blocks.length - 1);
  syncCfg(); markDirty();
  renderBlocks(); renderWiring(); scheduleValidate();
}

async function reloadBlock(i, quiet = false) {
  const old = S.blocks[i];
  const r = await describeBlocks([Object.assign({ nome: old.name, parametros: old.paramVals }, old.spec)]);
  if (!r) return;
  S.blocks[i] = Object.assign(r[0], { name: old.name });
  syncCfg(); renderBlocks(); renderWiring(); scheduleValidate();
  if (quiet) { S.blocks[i].sync = old.sync; return; }
  toast(`Bloco ${old.name} lido de novo`);
  syncCheck();
}

async function loadModel(path) {
  path = (path || "").trim().replace(/^"|"$/g, "");
  if (!path) { $("#modelMsg").innerHTML = msgBox("err", "Informe o caminho do arquivo .plecs."); return; }
  $("#modelMsg").innerHTML = msgBox("info", "Lendo o modelo…");
  const r = await api("model", { path });
  if (r.error) { S.pick = null; $("#modelMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details); renderPick(); return; }
  S.pick = r;
  $("#modelPath").value = r.path;
  $("#modelMsg").innerHTML = "";
  renderPick();
}

function renderPick() {
  const m = S.pick, box = $("#csPick");
  if (!m) { box.innerHTML = ""; return; }
  box.innerHTML = m.cscripts.map((c, i) => {
    const added = S.blocks.some(b => b.kind === "cscript" && b.spec.modelo === m.path && b.spec.cscript === c.path);
    const info = `${c.inputs.length} entrada(s), ${c.outputs.length} saída(s)` + (c.ts ? `, ${fmt(c.ts * 1e6)} µs` : "");
    return `<div class="pick"><div><b>${esc(c.name)}</b> <span class="hint">${esc(c.path)} — ${info}</span>` +
      (c.problems.length ? `<div class="hint" style="color:var(--err)">${esc(c.problems.join("; "))}</div>` : "") +
      `</div><button data-pick="${i}"${added ? " disabled" : ""}>${added ? "Adicionado" : "Adicionar"}</button></div>`;
  }).join("");
}

async function addCoder() {
  const path = $("#coderPath").value.trim().replace(/^"|"$/g, "");
  if (!path) { $("#coderMsg").innerHTML = msgBox("err", "Informe a pasta gerada pelo PLECS Coder."); return; }
  $("#coderMsg").innerHTML = msgBox("info", "Lendo o código gerado…");
  const r = await api("coder", { path });
  S.pickCoder = null; renderCoderPick();
  if (r.error) { $("#coderMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details); return; }
  if (r.subs.length > 1) {                   /* varios subsistemas na mesma pasta: o usuario escolhe */
    $("#coderMsg").innerHTML = msgBox("info", "Esta pasta tem o código de mais de um subsistema. Adicione os que vão para a placa.");
    S.pickCoder = r; renderCoderPick(); return;
  }
  const base = r.subs[0].base;
  if (hasCoder(base)) {
    $("#coderMsg").innerHTML = msgBox("err", `Já existe um bloco com o código ${esc(base)}. Use "Ler de novo" no bloco para atualizar.`); return;
  }
  $("#coderMsg").innerHTML = "";
  await addBlock({ tipo: "coder", pasta: r.folder, subsistema: base });
}
const hasCoder = base => S.blocks.some(b => b.kind === "coder" && b.info && b.info.base === base);

function renderCoderPick() {
  const r = S.pickCoder;
  $("#coderPick").innerHTML = !r ? "" : r.subs.map((c, i) => {
    const added = hasCoder(c.base);
    const info = `${c.inputs.length} entrada(s), ${c.outputs.length} saída(s)` + (c.ts ? `, ${fmt(c.ts * 1e6)} µs` : "");
    return `<div class="pick"><div><b>${esc(c.base)}</b> <span class="hint">${info}</span>` +
      (c.problems.length ? `<div class="hint" style="color:var(--err)">${esc(c.problems.join("; "))}</div>` : "") +
      `</div><button data-pickc="${i}"${added ? " disabled" : ""}>${added ? "Adicionado" : "Adicionar"}</button></div>`;
  }).join("");
}

const SECTION_NAMES = { Declarations: "Declarações", StartFcn: "Start", OutputFcn: "Output", UpdateFcn: "Update", TerminateFcn: "Terminate", DerivativeFcn: "Derivative" };

function renderBlocks() {
  $("#blockList").innerHTML = S.blocks.map((b, i) => {
    const chips = [
      `<span class="chip ${b.kind === "coder" ? "kind-coder" : "kind-cs"}">${b.kind === "coder" ? "PLECS Coder" : "C-Script"}</span>`,
      `<span class="chip in">${b.inputs.length} entrada${b.inputs.length === 1 ? "" : "s"}</span>`,
      `<span class="chip out">${b.outputs.length} saída${b.outputs.length === 1 ? "" : "s"}</span>`,
      b.ts ? `<span class="chip">${fmt(b.ts * 1e6)} µs · ${fmt(1 / b.ts / 1e3)} kHz</span>` : b.problems.length ? "" : `<span class="chip">período: o do passo 2</span>`,
      syncChip(b),
      ...b.problems.map(p => `<span class="chip bad">${esc(p)}</span>`),
    ].join("");
    return `<div class="card${i === S.sel ? " sel" : ""}" data-blk="${i}"><button class="rm" data-rm="${i}" title="Remover bloco">×</button>` +
      `<h3>${esc(b.name)}</h3><div class="path">${esc(b.label || "")}</div><div class="chips">${chips}</div></div>`;
  }).join("") || `<div class="empty" style="grid-column:1/-1">Nenhum bloco ainda. Adicione um C-Script ou o código do PLECS Coder abaixo.</div>`;
  renderBlockDetail();
  renderPick();
  renderCoderPick();
  updateSteps();
}

function renderBlockDetail() {
  const b = S.blocks[S.sel], box = $("#blockDetail");
  if (!b) { box.innerHTML = ""; return; }
  let h = `<div class="panel"><div class="row">` +
    `<label class="field"><span>Nome do bloco</span><input id="blkName" value="${esc(b.name)}" spellcheck="false"></label>` +
    `<button id="blkReload">Ler de novo</button>` + syncButton(b) +
    `<span class="hint" style="align-self:center">${b.kind === "coder"
      ? "Mudou o circuito? “Atualizar do PLECS” faz o Build e lê o código novo."
      : "Mudou o C-Script no PLECS? Salve o modelo (Ctrl+S): o programa lê de novo sozinho."}</span></div>`;
  if (b.problems.length)
    h += msgBox("err", "<b>Este bloco ainda não pode ir para a placa:</b><ul>" + b.problems.map(p => `<li>${esc(p)}</li>`).join("") + "</ul>");
  if (b.warnings && b.warnings.length) h += msgBox("warn", b.warnings.map(esc).join("<br>"));
  h += syncDetail(b);
  if (b.kind === "coder" && b.info)
    h += `<p class="hint">Pasta: <code>${esc(b.info.folder)}</code> · arquivos: ${esc(b.info.files.join(", "))} · ponto flutuante: ${esc(b.info.float_type)}</p>`;
  const secs = Object.keys(b.code || {});
  if (secs.length) {
    if (!S.codeTab || !b.code[S.codeTab]) S.codeTab = b.code.OutputFcn ? "OutputFcn" : secs.find(s => s.endsWith(".c")) || secs[0];
    h += `<div style="margin-top:10px"><b>Código</b> <span class="hint">(só leitura — edite no PLECS)</span><div class="tabs" style="margin-top:8px">` +
      secs.map(s => `<button data-tab="${esc(s)}" class="${s === S.codeTab ? "on" : ""}">${esc(SECTION_NAMES[s] || s)}</button>`).join("") +
      `</div><pre class="code">${esc(b.code[S.codeTab] || "")}</pre></div>`;
  }
  if (b.params && b.params.length) {
    h += `<div style="margin-top:12px"><b>Parâmetros do bloco</b><table class="params">` + b.params.map((p, k) => {
      if (p.value) return `<tr><td>${k + 1}.</td><td><code>${esc(p.expr)}</code></td><td>= ${esc(p.value.join(", "))}</td></tr>`;
      const v = b.paramVals[p.expr] ?? "";
      return `<tr><td>${k + 1}.</td><td><code>${esc(p.expr)}</code></td><td><input class="param${v === "" && !p.model ? " bad" : ""}" data-expr="${esc(p.expr)}" value="${esc(v)}" placeholder="${p.model ? esc(p.model.join(" ")) : "valor (ex.: 0,01 ou [1 2 3])"}"></td>` +
        `<td class="hint">${p.model ? "valor definido no modelo do PLECS; digite outro se quiser mudar só na placa" : "vem do workspace do PLECS: informe o número"}</td></tr>`;
    }).join("") + "</table></div>";
  }
  box.innerHTML = h + "</div>";
}

function renameBlock(newName) {
  const b = S.blocks[S.sel];
  newName = newName.trim().replace(/[|,]/g, " ");
  if (!newName || newName === b.name) { renderBlockDetail(); return; }
  if (S.blocks.some(x => x !== b && x.name === newName)) { toast("Já existe um bloco com esse nome."); renderBlockDetail(); return; }
  renameKeys(b.name, newName);
  b.name = newName;
  markDirty(); renderBlocks(); renderWiring(); scheduleValidate();
}

/* -------------------------------------------------------------- projeto */
function resetAll() {
  Object.assign(S, { blocks: [], sel: -1, pick: null, pickCoder: null, projectPath: null, dirty: false, inCfg: {},
    outCfg: {}, ts: null, extra: {}, brk: defBrk(), opts: { float: true, stop: true, out: "", arm: false }, valid: null, validErr: null, job: null });
  $("#modelPath").value = ""; $("#modelMsg").innerHTML = ""; $("#coderMsg").innerHTML = ""; $("#jobBox").innerHTML = "";
}

async function setBoard(id) {
  const r = await api("board", { id });
  if (r.error) { toast(r.error.message); return false; }
  S.board = r; applyBoardTexts(); return true;
}

/* textos que dependem da placa (gravador, porta serial, nomes dos pinos) */
const BOARD_TEXT_DEFAULTS = {};
function applyBoardTexts() {
  const ui = (S.board && S.board.ui) || {};
  for (const [id, key] of [["pinMapNote", "pinmap"], ["flashHint", "flash"], ["serialHint", "serial"]]) {
    const el = $("#" + id);
    if (!el) continue;
    if (!(id in BOARD_TEXT_DEFAULTS)) BOARD_TEXT_DEFAULTS[id] = el.textContent;
    el.textContent = ui[key] || BOARD_TEXT_DEFAULTS[id];
  }
  const note = $("#boardNote");
  if (note) note.innerHTML = S.board && !S.board.fpu
    ? msgBox("info", `<b>${esc(S.board.name)} não tem unidade de ponto flutuante (FPU).</b> As contas em float ` +
        "são feitas em software, bem mais lentas. Depois de gravar, confira o <b>tempo de cálculo</b> no painel; " +
        "se estourar, aumente o período da tarefa.")
    : "";
}

async function openProject(path) {
  const r = await api("open_project", { path });
  if (r.error) { toast(r.error.message); $("#modelMsg").innerHTML = msgBox("err", esc(r.error.message), r.error.details); return; }
  const p = r.project;
  resetAll();
  S.projectPath = r.path;
  await setBoard(p.placa || "nucleo_f401re");
  const blocks = await describeBlocks(p.blocos || []);
  if (!blocks) return;
  S.blocks = blocks; S.sel = blocks.length ? 0 : -1;
  applyIo(p);
  S.dirty = false;
  renderBlocks(); renderWiring(); await validate();
  go(S.valid ? 3 : (S.blocks.some(b => b.problems.length) ? 1 : 2));
  const dropped = S.ioDropped || [];
  toast(dropped.length
    ? `Projeto aberto, mas a tela liga cada saída a um só pino. Ficou de fora: ${dropped.join(", ")}. ` +
      "Se salvar, essa ligação some do projeto (pela linha de comando ela continua valendo)."
    : "Projeto aberto");
}

async function saveProject(as) {
  if (!S.blocks.length) { toast("Adicione um bloco antes de salvar."); return false; }
  let path = S.projectPath;
  if (as || !path) {
    const first = S.blocks[0].spec;
    const base = first.modelo ? first.modelo.replace(/\.plecs$/i, "") : (first.pasta || "").replace(/_codegen[\\/]*$/i, "");
    const sug = S.projectPath || (base ? `${base}_${S.board.id}.json` : "");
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
    <div class="stat"><div class="k">Blocos (ordem)</div><div class="v" style="font-size:15px">${esc(v.order.join(" → "))}</div></div>
    <div class="stat"><div class="k">Placa</div><div class="v" style="font-size:15px">${esc(v.board)}</div></div>
    <div class="stat"><div class="k">Período</div><div class="v">${fmt(v.budget_us)} µs</div></div>
    <div class="stat"><div class="k">Frequência da tarefa</div><div class="v">${fmt(v.freq_khz)} kHz</div></div>` +
    v.blocks.filter(b => b.points > 1).map(b => `<div class="stat"><div class="k">Pontos por período (${esc(b.name)})</div>` +
      `<div class="v">${b.points}</div><div class="sub">um a cada ${fmt(v.budget_us / b.points)} µs</div></div>`).join("") + `</div>`;
  h += `<table class="sum">` + v.rows.map(r => r.dir === "link"
    ? `<tr><td><code>${esc(r.src)}</code></td><td class="arrow">→</td><td><code>${esc(r.sig)}</code></td><td class="hint">${esc(r.desc)}</td></tr>`
    : r.dir === "in"
    ? `<tr><td><b>${esc(pinOut(r.pin))}</b> <span class="hint">${r.pin}</span></td><td class="arrow">→</td><td><code>${r.sig}</code></td><td class="hint">${esc(r.desc)}</td></tr>`
    : `<tr><td><code>${r.sig}</code></td><td class="arrow">→</td><td><b>${esc(pinOut(r.pin))}</b> <span class="hint">${r.pin}</span></td><td class="hint">${esc(r.desc)}</td></tr>`).join("") + "</table>";
  if (v.warnings.length) h += msgBox("warn", "<b>Avisos:</b><ul>" + v.warnings.map(w => `<li>${esc(w)}</li>`).join("") + "</ul>");
  if (v.brk) h += msgBox("info", `<b>Break por hardware em ${esc(pinOut(v.brk))}:</b> se a entrada ficar ativa, o ` +
    "timer desliga o PWM do TIM1 na hora e a placa para até reiniciar. Com ela ativa, a placa não arma.");
  else if (v.complementary) h += msgBox("warn", "<b>PWM complementar sem break por hardware.</b> Contra curto ou " +
    "sobrecorrente fica só a proteção por software (até 1 período da tarefa). Veja \"Proteção por hardware\" no passo 2.");
  h += msgBox(v.auto_arm ? "warn" : "info", v.auto_arm
    ? "<b>As saídas ligam sozinhas</b> assim que a placa é energizada (opção avançada do passo 2)."
    : "<b>A placa parte desarmada:</b> saídas em 0 até você clicar em <b>Armar</b> no painel ao vivo. " +
      "Armada pelo painel, ela desarma sozinha se o painel parar de responder" +
      (v.button ? ` ou se o botão da placa (${esc(v.button)}) for apertado.` : "."));
  h += `<div class="hint" style="margin-top:8px">Código gerado em <code>${esc(v.out)}</code></div>`;
  $("#runSummary").innerHTML = h;
}

async function run(action) {
  if (action === "gravar" && !(await syncBeforeFlash())) return;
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
    else {
      $("#btnBuild").disabled = $("#btnFlash").disabled = false; updateSteps();
      /* painel pelo ST-LINK: o servidor solta o cabo para gravar e reconecta depois */
      if (action === "gravar" && typeof startPolling === "function") {
        const st = await api("live");
        if (!st.error) { L.st = st; renderLive(); if (st.connected) startPolling(); }
      }
    }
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
      <div class="stat"><div class="k">RAM usada</div><div class="v">${fmt(r.ram / 1024)} KB <span class="hint">de ${r.ram_kb} KB</span></div><div class="bar"><div style="width:${Math.max(rp, 1)}%"></div></div></div>` +
      ((r.summary && r.summary.fast) || []).map(([n, t]) => `<div class="stat"><div class="k">Circuito ${esc(n)}</div>` +
        `<div class="sub">${esc(t)}</div></div>`).join("") + `</div>`;
    h += j.action === "gravar"
      ? msgBox("ok", "<b>Pronto! Gravou e a placa já ligou.</b> " + (r.summary && r.summary.auto_arm
        ? "As saídas ligam sozinhas (opção avançada do passo 2)."
        : "Ela parte <b>desarmada</b>, com as saídas em 0" + (r.summary && r.summary.led ? " e o LED piscando devagar" : "") +
          ": abra o painel ao vivo e clique em <b>Armar</b>.")) +
        `<div class="row"><button class="primary" id="btnLive">Abrir o painel ao vivo →</button></div>`
      : msgBox("ok", "<b>Compilou sem erros.</b> Use “Compilar e gravar” para enviar à placa.");
    if (r.gcc) h += `<div class="hint">Compilador: GCC ${esc(r.gcc)}</div>`;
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
  $("#csPick").addEventListener("click", e => {
    const b = e.target.closest("[data-pick]"); if (!b || !S.pick) return;
    const c = S.pick.cscripts[+b.dataset.pick];
    addBlock({ tipo: "cscript", modelo: S.pick.path, cscript: c.path });
  });
  $("#coderPick").addEventListener("click", e => {
    const b = e.target.closest("[data-pickc]"); if (!b || !S.pickCoder) return;
    addBlock({ tipo: "coder", pasta: S.pickCoder.folder, subsistema: S.pickCoder.subs[+b.dataset.pickc].base });
  });
  $("#btnBrowseCoder").onclick = async () => {
    const r = await api("browse", { kind: "folder", initial: $("#coderPath").value || $("#modelPath").value });
    if (r.path) { $("#coderPath").value = r.path; addCoder(); }
  };
  $("#btnAddCoder").onclick = addCoder;
  $("#coderPath").addEventListener("keydown", e => { if (e.key === "Enter") addCoder(); });
  $("#goStep2").onclick = () => go(2);
  $("#blockList").addEventListener("click", e => {
    const rm = e.target.closest("[data-rm]");
    if (rm) { removeBlock(+rm.dataset.rm); return; }
    const c = e.target.closest("[data-blk]");
    if (c) { S.sel = +c.dataset.blk; S.codeTab = null; renderBlocks(); }
  });
  $("#blockDetail").addEventListener("click", e => {
    const t = e.target.closest("[data-tab]");
    if (t) { S.codeTab = t.dataset.tab; renderBlockDetail(); }
    if (e.target.id === "blkReload") reloadBlock(S.sel);
  });
  $("#blockDetail").addEventListener("change", e => {
    if (e.target.id === "blkName") { renameBlock(e.target.value); return; }
    if (!e.target.classList.contains("param")) return;
    S.blocks[S.sel].paramVals[e.target.dataset.expr] = e.target.value.trim();
    e.target.classList.toggle("bad", !e.target.value.trim());
    markDirty(); scheduleValidate();
  });
  $("#wiring").addEventListener("change", onWiringChange);
  $("#boardSel").onchange = async e => {
    if (await setBoard(e.target.value)) {
      for (const c of [...Object.values(S.inCfg), ...Object.values(S.outCfg)]) { c.pino = ""; c.pino_n = ""; }
      S.brk.pino = "";
      markDirty(); renderWiring(); scheduleValidate();
    }
  };
  $("#tsInput").onchange = e => {
    const t = e.target.value.trim(), v = parseNum(t);
    if (t !== "" && !(v > 0)) { badNum(t); renderWiring(); return; }      /* volta o valor anterior */
    S.ts = t === "" ? null : v * 1e-6;
    markDirty(); renderWiring(); scheduleValidate();
  };
  $("#optFloat").onchange = e => { S.opts.float = e.target.checked; markDirty(); };
  $("#optStop").onchange = e => { S.opts.stop = e.target.checked; markDirty(); };
  $("#optArm").onchange = e => { S.opts.arm = e.target.checked; markDirty(); scheduleValidate(); };
  $("#optOut").onchange = e => { S.opts.out = e.target.value.trim(); markDirty(); scheduleValidate(); };
  bindSync();
  $("#btnBuild").onclick = () => run("compilar");
  $("#btnFlash").onclick = () => run("gravar");
  $("#jobBox").addEventListener("click", e => {
    if (e.target.id === "btnLive") go(4);
    if (e.target.id === "btnFolder") api("open_folder", { path: e.target.dataset.path }).then(r => r.error && toast(r.error.message));
  });
  $("#btnNew").onclick = () => {
    if (S.dirty && !confirm("Descartar as alterações não salvas?")) return;
    resetAll(); renderBlocks(); renderWiring(); renderValidation(); go(1);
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
  renderBoardList();
  $("#boardSel").innerHTML = r.boards.map(b => `<option value="${b.id}">${esc(b.name)} — ${esc(b.mcu)}</option>`).join("");
  /* placa padrao de um projeto novo: a Nucleo-F401RE (a primeira do acervo) */
  const def = r.boards.find(b => b.id === "nucleo_f401re") || r.boards[0];
  await setBoard(def.id);
  if (r.last_project) {
    $("#modelMsg").innerHTML = msgBox("info", `Último projeto: <button class="link" id="openLast">${esc(r.last_project)}</button>`);
    $("#openLast").onclick = () => openProject(r.last_project);
  }
  if (r.last_model) $("#modelPath").value = r.last_model;
  if (r.last_coder) $("#coderPath").value = r.last_coder;
  renderBlocks(); renderWiring(); renderRunSummary(); go(1);
  api("ping"); holdOpen();
}

window.addEventListener("beforeunload", e => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
init();
