/* Passo 2: placa e ligacoes (entradas/saidas do C-Script -> pinos) */
"use strict";

const IN_FUNCS = [["nao", "Não usar (fica em 0)"], ["analogica", "Analógica (ADC)"], ["digital", "Digital (0/1)"]];
const OUT_FUNCS = [["nao", "Não usar"], ["pwm", "PWM (duty)"], ["analogica", "Tensão média (PWM + RC)"], ["digital", "Digital (liga/desliga)"]];

function defIn() { return { funcao: "nao", pino: "", escala: 1, offset: 0, invertido: false, resistor: "nenhum" }; }
function defOut() { return { funcao: "nao", pino: "", lo: "", hi: "", freq: 20000, portadora: "", limiar: 0.5 }; }

function pinLabel(p) {
  let s = p.conn ? `${p.conn} · ${p.pin}` : `${p.pin} (lateral)`;
  return s;
}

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
  for (const [n, c] of Object.entries(S.inCfg)) if (c.funcao !== "nao" && c.pino) m[c.pino] = { who: n, dir: "in" };
  for (const [n, c] of Object.entries(S.outCfg)) if (c.funcao !== "nao" && c.pino) m[c.pino] = { who: n, dir: "out" };
  return m;
}

function pinExtra(p, dir, fn) {
  if (dir === "in" && fn === "analogica") return ` — ADC canal ${p.adc}`;
  if (dir === "out" && (fn === "pwm" || fn === "analogica")) return ` — ${p.pwm}`;
  return p.led ? " — LED da placa" : "";
}

function fnSelect(dir, name, cfg) {
  const list = dir === "in" ? IN_FUNCS : OUT_FUNCS;
  return `<select class="fn" data-dir="${dir}" data-sig="${name}" data-k="funcao">` +
    list.map(([v, l]) => `<option value="${v}"${cfg.funcao === v ? " selected" : ""}>${l}</option>`).join("") + "</select>";
}

function pinSelect(dir, name, cfg, used) {
  const pins = pinsFor(dir, cfg.funcao);
  const valid = !cfg.pino || pins.some(p => p.pin === cfg.pino);
  let h = `<select class="pin${cfg.pino && valid ? "" : " bad"}" data-dir="${dir}" data-sig="${name}" data-k="pino">`;
  h += `<option value="">— escolha o pino —</option>`;
  if (cfg.pino && !valid) h += `<option value="${cfg.pino}" selected>${cfg.pino} (não serve para esta função)</option>`;
  for (const p of pins) {
    const u = used[p.pin];
    const busy = u && u.who !== name;
    h += `<option value="${p.pin}"${cfg.pino === p.pin ? " selected" : ""}${busy ? " disabled" : ""}>` +
      esc(pinLabel(p) + pinExtra(p, dir, cfg.funcao) + (busy ? ` — em uso por ${u.who}` : "")) + "</option>";
  }
  return h + "</select>";
}

function numField(dir, name, k, label, val, ph = "", step = "any") {
  return `<label class="field"><span>${label}</span><input type="number" step="${step}" data-dir="${dir}" ` +
    `data-sig="${name}" data-k="${k}" value="${val === "" || val === undefined ? "" : val}" placeholder="${ph}"></label>`;
}

function inOpts(name, c) {
  if (c.funcao === "analogica") {
    const v = S.board.vref;
    return numField("in", name, "escala", "Escala", c.escala) + numField("in", name, "offset", "Offset", c.offset) +
      `<span class="note">O C-Script recebe <b>tensão × escala + offset</b>. Faixa do pino: 0 a ${v} V.</span>`;
  }
  if (c.funcao === "digital") {
    return `<label class="field"><span>Resistor interno</span><select data-dir="in" data-sig="${name}" data-k="resistor">` +
      [["nenhum", "Nenhum"], ["pull-up", "Pull-up"], ["pull-down", "Pull-down"]].map(([v, l]) =>
        `<option value="${v}"${c.resistor === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<label class="check"><input type="checkbox" data-dir="in" data-sig="${name}" data-k="invertido"${c.invertido ? " checked" : ""}> Invertido</label>`;
  }
  return "";
}

function outOpts(name, c) {
  if (c.funcao === "pwm" || c.funcao === "analogica") {
    const an = c.funcao === "analogica";
    const dlo = 0, dhi = an ? S.board.vref : 1;
    const dport = an ? "dente" : "triangular";
    return numField("out", name, "lo", "Valor p/ 0 %", c.lo, dlo) + numField("out", name, "hi", "Valor p/ 100 %", c.hi, dhi) +
      numField("out", name, "freq", "Frequência (Hz)", c.freq, 20000, "1") +
      `<label class="field"><span>Portadora</span><select data-dir="out" data-sig="${name}" data-k="portadora">` +
      [["", `Padrão (${dport})`], ["triangular", "Triangular"], ["dente", "Dente de serra"]].map(([v, l]) =>
        `<option value="${v}"${c.portadora === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<span class="note">${an ? "Coloque um filtro RC no pino (ex.: 10 kΩ + 1 µF) para ver a tensão média."
        : "duty = (valor − mín) / (máx − mín), limitado a 0..100 %."}</span>`;
  }
  if (c.funcao === "digital")
    return numField("out", name, "limiar", "Liga acima de", c.limiar, 0.5);
  return "";
}

function renderIoTable(dir) {
  const sigs = dir === "in" ? S.cs.inputs : S.cs.outputs;
  const cfgs = dir === "in" ? S.inCfg : S.outCfg;
  const used = usedPins();
  const t = $(dir === "in" ? "#inTable" : "#outTable");
  if (!sigs.length) { t.innerHTML = `<tr><td class="unused">Este C-Script não tem ${dir === "in" ? "entradas" : "saídas"}.</td></tr>`; return; }
  let h = `<tr><th>Sinal</th><th>Função</th><th>Pino</th><th>Ajustes</th></tr>`;
  for (const s of sigs) {
    const c = cfgs[s.name];
    h += `<tr><td class="sig ${dir}">${s.name}</td><td>${fnSelect(dir, s.name, c)}</td>`;
    if (c.funcao === "nao") {
      h += `<td colspan="2" class="unused">${dir === "in" ? "O C-Script recebe 0 nesta entrada." : "Saída calculada mas não enviada a nenhum pino."}</td></tr>`;
      continue;
    }
    h += `<td>${pinSelect(dir, s.name, c, used)}</td><td><div class="opts">${dir === "in" ? inOpts(s.name, c) : outOpts(s.name, c)}</div></td></tr>`;
  }
  t.innerHTML = h;
}

function renderPinMap() {
  const used = usedPins();
  const pins = S.board.pins.filter(p => p.conn);
  $("#pinMap").innerHTML = pins.map(p => {
    const u = used[p.pin];
    const cls = u ? u.dir : (p.reserved ? "res" : "");
    const tag = u ? `<span class="who">${u.dir === "in" ? "→ " + u.who : u.who + " →"}</span>`
      : `<span class="mcu st">${p.reserved ? "reservado" : (p.led ? "LED" : "livre")}</span>`;
    return `<div class="pinbox ${cls}" title="${esc(p.reserved || "")}"><b>${p.conn}</b> <span class="mcu">${p.pin}</span>${tag}</div>`;
  }).join("");
}

function renderWiring() {
  const ok = !!(S.cs && S.board);
  $("#needModel").style.display = ok ? "none" : "";
  $("#wiring").style.display = ok ? "" : "none";
  if (!ok) return;
  $("#boardSel").value = S.board.id;
  const tsDef = S.cs.ts ? S.cs.ts * 1e6 : "";
  $("#tsInput").placeholder = tsDef ? String(+tsDef.toPrecision(6)) : "obrigatório";
  $("#tsInput").value = S.ts ? +(S.ts * 1e6).toPrecision(6) : "";
  const ts = S.ts || S.cs.ts;
  $("#tsInfo").innerHTML = ts ? `= ${fmt(1 / ts / 1e3)} kHz${S.ts ? "" : " (Sample time do bloco)"}` : "";
  renderIoTable("in");
  renderIoTable("out");
  renderPinMap();
  $("#optFloat").checked = S.opts.float;
  $("#optStop").checked = S.opts.stop;
  $("#optOut").value = S.opts.out;
  $("#optOut").placeholder = S.model ? `build_${S.model.name}_${S.board.id}` : "";
}

function onWiringChange(e) {
  const el = e.target;
  const dir = el.dataset.dir, sig = el.dataset.sig, k = el.dataset.k;
  if (!dir || !sig) return;
  const cfg = (dir === "in" ? S.inCfg : S.outCfg)[sig];
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.type === "number") v = el.value === "" ? "" : Number(el.value);
  cfg[k] = v;
  if (k === "funcao" && v !== "nao" && cfg.pino && !pinsFor(dir, v).some(p => p.pin === cfg.pino)) cfg.pino = "";
  markDirty();
  renderWiring();
  scheduleValidate();
}

function sigSpec(sigs, name) {
  const s = sigs.find(x => x.name === name);
  const width = sigs.filter(x => x.terminal === s.terminal).length;
  return width === 1 ? s.terminal : [s.terminal, s.index];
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
  const proj = { modelo: S.model.path, cscript: S.cs.path, placa: S.board.id, entradas: [], saidas: [] };
  for (const s of S.cs.inputs) {
    const c = S.inCfg[s.name];
    if (c.funcao === "nao") continue;
    const e = { sinal: sigSpec(S.cs.inputs, s.name), funcao: c.funcao, pino: c.pino ? pinOut(c.pino) : "" };
    if (c.funcao === "analogica") { e.escala = c.escala === "" ? 1 : c.escala; e.offset = c.offset === "" ? 0 : c.offset; }
    else { e.invertido = !!c.invertido; e.resistor = c.resistor; }
    proj.entradas.push(e);
  }
  for (const s of S.cs.outputs) {
    const c = S.outCfg[s.name];
    if (c.funcao === "nao") continue;
    const o = { sinal: sigSpec(S.cs.outputs, s.name), funcao: c.funcao, pino: c.pino ? pinOut(c.pino) : "" };
    if (c.funcao === "digital") o.limiar = c.limiar === "" ? 0.5 : c.limiar;
    else {
      if (c.lo !== "" || c.hi !== "") {
        const an = c.funcao === "analogica";
        o.faixa = [c.lo === "" ? 0 : c.lo, c.hi === "" ? (an ? S.board.vref : 1) : c.hi];
      }
      o.freq_pwm = c.freq === "" ? 20000 : c.freq;
      if (c.portadora) o.portadora = c.portadora;
    }
    proj.saidas.push(o);
  }
  const par = {};
  for (const [k, v] of Object.entries(S.params)) if (v !== "") par[k] = v;
  if (Object.keys(par).length) proj.parametros = par;
  if (S.ts) proj.periodo = S.ts;
  proj.forcar_float = S.opts.float;
  proj.parar_se_estourar = S.opts.stop;
  if (S.opts.out) proj.saida = S.opts.out;
  return proj;
}

/* preenche a configuracao a partir de um projeto salvo */
function applyIo(proj) {
  const find = (sigs, spec) => {
    const [t, i] = Array.isArray(spec) ? spec : [spec ?? 0, 0];
    const s = sigs.find(x => x.terminal === t && x.index === i);
    return s && s.name;
  };
  for (const e of proj.entradas || []) {
    const n = find(S.cs.inputs, e.sinal); if (!n) continue;
    Object.assign(S.inCfg[n], { funcao: e.funcao || "analogica", pino: pinIn(e.pino),
      escala: e.escala ?? 1, offset: e.offset ?? 0, invertido: !!e.invertido, resistor: e.resistor || "nenhum" });
  }
  for (const o of proj.saidas || []) {
    const n = find(S.cs.outputs, o.sinal); if (!n) continue;
    const f = o.faixa || ["", ""];
    Object.assign(S.outCfg[n], { funcao: o.funcao || "pwm", pino: pinIn(o.pino), lo: f[0], hi: f[1],
      freq: o.freq_pwm ?? 20000, portadora: o.portadora || "", limiar: o.limiar ?? 0.5 });
  }
  S.params = Object.assign({}, proj.parametros || {});
  S.ts = proj.periodo || null;
  S.opts = { float: proj.forcar_float !== false, stop: proj.parar_se_estourar !== false, out: proj.saida || "" };
}

/* ---------------------------------------------------------- validacao */
let validateTimer = null, validateSeq = 0;
function scheduleValidate() {
  clearTimeout(validateTimer);
  validateTimer = setTimeout(validate, 250);
}

async function validate() {
  if (!S.cs || !S.board) { S.valid = null; S.validErr = null; renderValidation(); return; }
  const seq = ++validateSeq;
  const missing = [];
  for (const [n, c] of Object.entries(S.inCfg)) if (c.funcao !== "nao" && !c.pino) missing.push(n);
  for (const [n, c] of Object.entries(S.outCfg)) if (c.funcao !== "nao" && !c.pino) missing.push(n);
  if (missing.length) {
    S.valid = null; S.validErr = { message: `Escolha o pino de: ${missing.join(", ")}.`, details: "" };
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
    const v = S.valid;
    let h = msgBox("ok", `<b>Tudo certo.</b> O C-Script vai rodar a cada ${fmt(v.budget_us)} µs (${fmt(v.freq_khz)} kHz) ` +
      `com ${v.rows.length} ligaç${v.rows.length === 1 ? "ão" : "ões"}.`);
    if (v.warnings.length) h += msgBox("warn", "<b>Avisos:</b><ul>" + v.warnings.map(w => `<li>${esc(w)}</li>`).join("") + "</ul>");
    box.innerHTML = h;
  } else box.innerHTML = "";
  updateSteps();
  renderRunSummary();
}
