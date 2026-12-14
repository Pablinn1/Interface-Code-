/* Passo 2: placa e ligacoes (entradas/saidas dos blocos -> pinos ou outros blocos) */
"use strict";

const IN_FUNCS = [["nao", "Não usar (fica em 0)"], ["analogica", "Analógica (ADC)"], ["digital", "Digital (0/1)"],
  ["bloco", "Saída de outro bloco"]];
const OUT_FUNCS = [["nao", "Não usar"], ["pwm", "PWM (duty)"], ["analogica", "Tensão média (PWM + RC)"], ["digital", "Digital (liga/desliga)"]];

function defIn() { return { funcao: "nao", pino: "", escala: 1, offset: 0, invertido: false, resistor: "nenhum", origem: "", lim_lo: "", lim_hi: "" }; }
function defOut() { return { funcao: "nao", pino: "", lo: "", hi: "", freq: 20000, portadora: "", limiar: 0.5, sincronizar: "" }; }

/* ---- sinais de todos os blocos: chave unica "bloco.sinal" */
function sigKey(b, local) { return `${b.name}.${local}`; }
function sigDisp(b, local) { return S.blocks.length > 1 ? `${b.name}.${local}` : local; }
function allSigs(dir) {
  const out = [];
  for (const b of S.blocks)
    for (const l of (dir === "in" ? b.inputs : b.outputs)) out.push({ key: sigKey(b, l), disp: sigDisp(b, l), block: b, local: l });
  return out;
}
function dispOfKey(key) {
  const s = [...allSigs("in"), ...allSigs("out")].find(x => x.key === key);
  return s ? s.disp : key;
}

/* cria/apaga configuracoes conforme os blocos atuais */
function syncCfg() {
  const ins = allSigs("in"), outs = allSigs("out");
  const inC = {}, outC = {};
  for (const s of ins) inC[s.key] = S.inCfg[s.key] || defIn();
  for (const s of outs) outC[s.key] = S.outCfg[s.key] || defOut();
  const outKeys = new Set(outs.map(s => s.key));
  for (const c of Object.values(inC)) if (c.funcao === "bloco" && c.origem && !outKeys.has(c.origem)) { c.origem = ""; }
  S.inCfg = inC; S.outCfg = outC;
}

/* renomear bloco: as chaves "velho.x" viram "novo.x" */
function renameKeys(oldName, newName) {
  const ren = k => k.startsWith(oldName + ".") ? newName + k.slice(oldName.length) : k;
  const remap = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [ren(k), v]));
  S.inCfg = remap(S.inCfg); S.outCfg = remap(S.outCfg);
  for (const c of Object.values(S.inCfg)) if (c.origem) c.origem = ren(c.origem);
}

function pinLabel(p) { return p.conn ? `${p.conn} · ${p.pin}` : `${p.pin} (lateral)`; }

function pinsFor(dir, fn) {
  if (!S.board) return [];
  return S.board.pins.filter(p => {
    if (p.reserved) return false;
    if (dir === "in" && fn === "analogica") return p.adc !== null && p.adc !== undefined;
    if (dir === "out" && (fn === "pwm" || fn === "analogica")) return p.pwm && p.pwm_timer !== S.board.task_timer;
    return true;
  });
}

function usedPins() {
  const m = {};
  for (const [k, c] of Object.entries(S.inCfg)) if (c.funcao !== "nao" && c.funcao !== "bloco" && c.pino) m[c.pino] = { who: dispOfKey(k), key: k, dir: "in" };
  for (const [k, c] of Object.entries(S.outCfg)) if (c.funcao !== "nao" && c.pino) m[c.pino] = { who: dispOfKey(k), key: k, dir: "out" };
  return m;
}

function pinExtra(p, dir, fn) {
  if (dir === "in" && fn === "analogica") return ` — ADC canal ${p.adc}`;
  if (dir === "out" && (fn === "pwm" || fn === "analogica")) return ` — ${p.pwm}`;
  return p.led ? " — LED da placa" : "";
}

function fnSelect(dir, key, cfg) {
  const list = dir === "in" ? IN_FUNCS : OUT_FUNCS;
  return `<select class="fn" data-dir="${dir}" data-sig="${esc(key)}" data-k="funcao">` +
    list.map(([v, l]) => `<option value="${v}"${cfg.funcao === v ? " selected" : ""}>${l}</option>`).join("") + "</select>";
}

function pinSelect(dir, key, cfg, used) {
  const pins = pinsFor(dir, cfg.funcao);
  const valid = !cfg.pino || pins.some(p => p.pin === cfg.pino);
  let h = `<select class="pin${cfg.pino && valid ? "" : " bad"}" data-dir="${dir}" data-sig="${esc(key)}" data-k="pino">`;
  h += `<option value="">— escolha o pino —</option>`;
  if (cfg.pino && !valid) h += `<option value="${cfg.pino}" selected>${cfg.pino} (não serve para esta função)</option>`;
  for (const p of pins) {
    const u = used[p.pin];
    const busy = u && u.key !== key;
    h += `<option value="${p.pin}"${cfg.pino === p.pin ? " selected" : ""}${busy ? " disabled" : ""}>` +
      esc(pinLabel(p) + pinExtra(p, dir, cfg.funcao) + (busy ? ` — em uso por ${u.who}` : "")) + "</option>";
  }
  return h + "</select>";
}

function srcSelect(key, cfg) {
  const outs = allSigs("out");
  let h = `<select class="src${cfg.origem ? "" : " bad"}" data-dir="in" data-sig="${esc(key)}" data-k="origem">` +
    `<option value="">— escolha a saída —</option>`;
  for (const s of outs) {
    const own = key.startsWith(s.block.name + ".");
    h += `<option value="${esc(s.key)}"${cfg.origem === s.key ? " selected" : ""}>${esc(s.disp)}${own ? " (do próprio bloco: passo anterior)" : ""}</option>`;
  }
  return h + "</select>";
}

function numField(dir, key, k, label, val, ph = "", step = "any") {
  return `<label class="field"><span>${label}</span><input type="number" step="${step}" data-dir="${dir}" ` +
    `data-sig="${esc(key)}" data-k="${k}" value="${val === "" || val === undefined ? "" : val}" placeholder="${ph}"></label>`;
}

function inOpts(key, c) {
  if (c.funcao === "analogica") {
    return numField("in", key, "escala", "Escala", c.escala) + numField("in", key, "offset", "Offset", c.offset) +
      numField("in", key, "lim_lo", "Proteção: para abaixo de", c.lim_lo, "sem limite") +
      numField("in", key, "lim_hi", "Proteção: para acima de", c.lim_hi, "sem limite") +
      `<span class="note">O bloco recebe <b>tensão × escala + offset</b>. Faixa do pino: 0 a ${S.board.vref} V.` +
      ` Com a placa armada, um valor fora da proteção (já em unidades reais) desliga tudo até reiniciar.</span>`;
  }
  if (c.funcao === "digital") {
    return `<label class="field"><span>Resistor interno</span><select data-dir="in" data-sig="${esc(key)}" data-k="resistor">` +
      [["nenhum", "Nenhum"], ["pull-up", "Pull-up"], ["pull-down", "Pull-down"]].map(([v, l]) =>
        `<option value="${v}"${c.resistor === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<label class="check"><input type="checkbox" data-dir="in" data-sig="${esc(key)}" data-k="invertido"${c.invertido ? " checked" : ""}> Invertido</label>`;
  }
  if (c.funcao === "bloco")
    return `<span class="note">Recebe o valor calculado por outro bloco no mesmo período (sem passar por pino).</span>`;
  return "";
}

function outOpts(key, c) {
  if (c.funcao === "pwm" || c.funcao === "analogica") {
    const an = c.funcao === "analogica";
    const dhi = an ? S.board.vref : 1, dport = an ? "dente" : "triangular";
    return numField("out", key, "lo", "Valor p/ 0 %", c.lo, 0) + numField("out", key, "hi", "Valor p/ 100 %", c.hi, dhi) +
      numField("out", key, "freq", "Frequência (Hz)", c.freq, 20000, "1") +
      `<label class="field"><span>Portadora</span><select data-dir="out" data-sig="${esc(key)}" data-k="portadora">` +
      [["", `Padrão (${dport})`], ["triangular", "Triangular"], ["dente", "Dente de serra"]].map(([v, l]) =>
        `<option value="${v}"${c.portadora === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<label class="field"><span>ADC sincronizado</span><select data-dir="out" data-sig="${esc(key)}" data-k="sincronizar">` +
      [["", "Não"], ["vale", "Vale (pulso ligado)"], ["pico", "Pico (pulso desligado)"]].map(([v, l]) =>
        `<option value="${v}"${(c.sincronizar || "") === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<span class="note">${an ? "Coloque um filtro RC no pino (ex.: 10 kΩ + 1 µF) para ver a tensão média."
        : "duty = (valor − mín) / (máx − mín), limitado a 0..100 %."}` +
      (c.sincronizar ? ` <b>ADC sincronizado:</b> as entradas analógicas são lidas sempre no ${c.sincronizar === "vale"
        ? "meio do pulso ligado" : "meio do pulso desligado"}, longe do chaveamento. Precisa de portadora triangular ` +
        "e de um período da tarefa múltiplo do período do PWM." : "") +
      `</span>`;
  }
  if (c.funcao === "digital") return numField("out", key, "limiar", "Liga acima de", c.limiar, 0.5);
  return "";
}

function renderIoTable(dir) {
  const cfgs = dir === "in" ? S.inCfg : S.outCfg;
  const used = usedPins();
  const t = $(dir === "in" ? "#inTable" : "#outTable");
  const multi = S.blocks.length > 1;
  let h = `<tr><th>Sinal</th><th>Função</th><th>${dir === "in" ? "Pino / origem" : "Pino"}</th><th>Ajustes</th></tr>`;
  let rows = 0;
  for (const b of S.blocks) {
    const list = dir === "in" ? b.inputs : b.outputs;
    if (multi) h += `<tr class="grp"><td colspan="4">${esc(b.name)} <span class="hint">(${b.kind === "coder" ? "PLECS Coder" : "C-Script"})</span>${list.length ? "" : " — sem " + (dir === "in" ? "entradas" : "saídas")}</td></tr>`;
    for (const l of list) {
      const key = sigKey(b, l), c = cfgs[key]; rows++;
      h += `<tr><td class="sig ${dir}">${esc(l)}</td><td>${fnSelect(dir, key, c)}</td>`;
      if (c.funcao === "nao") {
        h += `<td colspan="2" class="unused">${dir === "in" ? "O bloco recebe 0 nesta entrada." : "Calculada e visível no painel ao vivo, mas não vai a nenhum pino."}</td></tr>`;
        continue;
      }
      const where = dir === "in" && c.funcao === "bloco" ? srcSelect(key, c) : pinSelect(dir, key, c, used);
      h += `<td>${where}</td><td><div class="opts">${dir === "in" ? inOpts(key, c) : outOpts(key, c)}</div></td></tr>`;
    }
  }
  if (!rows && !multi) h = `<tr><td class="unused">Este bloco não tem ${dir === "in" ? "entradas" : "saídas"}.</td></tr>`;
  t.innerHTML = h;
}

function renderPinMap() {
  const used = usedPins();
  const pins = S.board.pins.filter(p => p.conn);
  $("#pinMap").innerHTML = pins.map(p => {
    const u = used[p.pin];
    const cls = u ? u.dir : (p.reserved ? "res" : "");
    const tag = u ? `<span class="who">${esc(u.dir === "in" ? "→ " + u.who : u.who + " →")}</span>`
      : `<span class="mcu st">${p.reserved ? "reservado" : (p.led ? "LED" : "livre")}</span>`;
    return `<div class="pinbox ${cls}" title="${esc(p.reserved || (u ? u.who : ""))}"><b>${p.conn}</b> <span class="mcu">${p.pin}</span>${tag}</div>`;
  }).join("");
}

function defaultTs() {
  const coder = S.blocks.find(b => b.kind === "coder" && b.ts);
  return coder ? coder.ts : (S.blocks.find(b => b.ts) || {}).ts || null;
}

function renderWiring() {
  const ok = !!(S.blocks.length && S.board);
  $("#needModel").style.display = ok ? "none" : "";
  $("#wiring").style.display = ok ? "" : "none";
  if (!ok) return;
  $("#boardSel").value = S.board.id;
  const tsDef = defaultTs();
  $("#tsInput").placeholder = tsDef ? String(+(tsDef * 1e6).toPrecision(6)) : "obrigatório";
  $("#tsInput").value = S.ts ? +(S.ts * 1e6).toPrecision(6) : "";
  const ts = S.ts || tsDef;
  $("#tsInfo").innerHTML = ts ? `= ${fmt(1 / ts / 1e3)} kHz${S.ts ? "" : " (do bloco)"}` : "";
  renderIoTable("in");
  renderIoTable("out");
  renderPinMap();
  $("#optFloat").checked = S.opts.float;
  $("#optStop").checked = S.opts.stop;
  $("#optArm").checked = !!S.opts.arm;
  $("#optOut").value = S.opts.out;
}

function onWiringChange(e) {
  const el = e.target;
  const dir = el.dataset.dir, key = el.dataset.sig, k = el.dataset.k;
  if (!dir || !key) return;
  const cfg = (dir === "in" ? S.inCfg : S.outCfg)[key];
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.type === "number") v = el.value === "" ? "" : Number(el.value);
  cfg[k] = v;
  if (k === "funcao" && v !== "nao" && v !== "bloco" && cfg.pino && !pinsFor(dir, v).some(p => p.pin === cfg.pino)) cfg.pino = "";
  markDirty();
  renderWiring();
  scheduleValidate();
}

function pinOut(pin) {
  const p = S.board.pins.find(x => x.pin === pin);
  return p && p.conn ? p.conn : pin;
}

function pinIn(name) {
  if (!name || !S.board) return "";
  const n = String(name).toUpperCase();
  const p = S.board.pins.find(x => x.conn === n || x.pin === n);
  return p ? p.pin : n;
}

function buildProject() {
  const proj = { placa: S.board.id, blocos: [], entradas: [], saidas: [] };
  for (const b of S.blocks) {
    const spec = Object.assign({ nome: b.name }, b.spec);
    if (b.kind === "cscript") {
      const par = {};
      for (const [k, v] of Object.entries(b.paramVals || {})) if (v !== "") par[k] = v;
      if (Object.keys(par).length) spec.parametros = par;
    }
    proj.blocos.push(spec);
  }
  for (const s of allSigs("in")) {
    const c = S.inCfg[s.key];
    if (!c || c.funcao === "nao") continue;
    const e = { sinal: s.key, funcao: c.funcao };
    if (c.funcao === "bloco") e.origem = c.origem;
    else {
      e.pino = c.pino ? pinOut(c.pino) : "";
      if (c.funcao === "analogica") {
        e.escala = c.escala === "" ? 1 : c.escala; e.offset = c.offset === "" ? 0 : c.offset;
        if (c.lim_lo !== "" || c.lim_hi !== "")
          e.limite = [c.lim_lo === "" ? null : c.lim_lo, c.lim_hi === "" ? null : c.lim_hi];
      }
      else { e.invertido = !!c.invertido; e.resistor = c.resistor; }
    }
    proj.entradas.push(e);
  }
  for (const s of allSigs("out")) {
    const c = S.outCfg[s.key];
    if (!c || c.funcao === "nao") continue;
    const o = { sinal: s.key, funcao: c.funcao, pino: c.pino ? pinOut(c.pino) : "" };
    if (c.funcao === "digital") o.limiar = c.limiar === "" ? 0.5 : c.limiar;
    else {
      if (c.lo !== "" || c.hi !== "") {
        const an = c.funcao === "analogica";
        o.faixa = [c.lo === "" ? 0 : c.lo, c.hi === "" ? (an ? S.board.vref : 1) : c.hi];
      }
      o.freq_pwm = c.freq === "" ? 20000 : c.freq;
      if (c.portadora) o.portadora = c.portadora;
      if (c.sincronizar) o.sincronizar = c.sincronizar;
    }
    proj.saidas.push(o);
  }
  if (S.ts) proj.periodo = S.ts;
  proj.forcar_float = S.opts.float;
  proj.parar_se_estourar = S.opts.stop;
  if (S.opts.arm) proj.armar_ao_ligar = true;
  if (S.opts.out) proj.saida = S.opts.out;
  return proj;
}

/* preenche a configuracao a partir de um projeto salvo (formato em blocos) */
function applyIo(proj) {
  syncCfg();
  for (const e of proj.entradas || []) {
    const c = S.inCfg[e.sinal]; if (!c) continue;
    Object.assign(c, { funcao: e.funcao || "analogica", pino: pinIn(e.pino), origem: e.origem || "",
      escala: e.escala ?? 1, offset: e.offset ?? 0, invertido: !!e.invertido, resistor: e.resistor || "nenhum",
      lim_lo: e.limite && e.limite[0] !== null ? e.limite[0] : "", lim_hi: e.limite && e.limite[1] !== null ? e.limite[1] : "" });
  }
  const seen = {}, dropped = [];
  for (const o of proj.saidas || []) {
    const c = S.outCfg[o.sinal]; if (!c) continue;
    /* a tela guarda um pino por saida; um segundo pino do mesmo sinal seria perdido ao salvar */
    if (seen[o.sinal]) { dropped.push(`${o.sinal} → ${o.pino}`); continue; }
    seen[o.sinal] = true;
    const f = o.faixa || ["", ""];
    Object.assign(c, { funcao: o.funcao || "pwm", pino: pinIn(o.pino), lo: f[0], hi: f[1],
      freq: o.freq_pwm ?? 20000, portadora: o.portadora || "", limiar: o.limiar ?? 0.5,
      sincronizar: o.sincronizar || "" });
  }
  S.ioDropped = dropped;
  S.ts = proj.periodo || null;
  S.opts = { float: proj.forcar_float !== false, stop: proj.parar_se_estourar !== false, out: proj.saida || "",
    arm: !!proj.armar_ao_ligar };
}

/* ---------------------------------------------------------- validacao */
let validateTimer = null, validateSeq = 0;
function scheduleValidate() {
  clearTimeout(validateTimer);
  validateTimer = setTimeout(validate, 250);
}

async function validate() {
  if (!S.blocks.length || !S.board) { S.valid = null; S.validErr = null; renderValidation(); return; }
  const seq = ++validateSeq;
  const bad = S.blocks.filter(b => b.problems.length);
  if (bad.length) {
    S.valid = null;
    S.validErr = { message: `Resolva os problemas do bloco ${bad.map(b => b.name).join(", ")} no passo 1.`, details: "" };
    renderValidation(); return;
  }
  const missing = [];
  for (const s of allSigs("in")) {
    const c = S.inCfg[s.key];
    if (c.funcao === "bloco" ? !c.origem : (c.funcao !== "nao" && !c.pino)) missing.push(s.disp);
  }
  for (const s of allSigs("out")) { const c = S.outCfg[s.key]; if (c.funcao !== "nao" && !c.pino) missing.push(s.disp); }
  if (missing.length) {
    S.valid = null; S.validErr = { message: `Escolha o pino ou a origem de: ${missing.join(", ")}.`, details: "" };
    renderValidation(); return;
  }
  const r = await api("validate", { project: buildProject(), project_path: S.projectPath });
  if (seq !== validateSeq) return;
  if (r.error) { S.valid = null; S.validErr = r.error; }
  else { S.valid = r; S.validErr = null; }
  renderValidation();
}

function renderValidation() {
  const box = $("#validation");
  if (S.validErr) box.innerHTML = msgBox("err", "<b>Precisa de ajuste:</b> " + esc(S.validErr.message), S.validErr.details);
  else if (S.valid) {
    const v = S.valid, n = v.rows.length;
    let h = msgBox("ok", `<b>Tudo certo.</b> ${v.blocks.length > 1 ? `Os blocos rodam na ordem ${esc(v.order.join(" → "))}` : "O bloco roda"} ` +
      `a cada ${fmt(v.budget_us)} µs (${fmt(v.freq_khz)} kHz), com ${n} ligaç${n === 1 ? "ão" : "ões"}.`);
    if (v.warnings.length) h += msgBox("warn", "<b>Avisos:</b><ul>" + v.warnings.map(w => `<li>${esc(w)}</li>`).join("") + "</ul>");
    box.innerHTML = h;
  } else box.innerHTML = "";
  updateSteps();
  renderRunSummary();
}
