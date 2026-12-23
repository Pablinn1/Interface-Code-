/* Passo 2: placa e ligacoes (entradas/saidas dos blocos -> pinos ou outros blocos) */
"use strict";

const IN_FUNCS = [["nao", "Não usar (fica em 0)"], ["analogica", "Analógica (ADC)"], ["digital", "Digital (0/1)"],
  ["pwm", "PWM de fora (mede duty ou frequência)"], ["bloco", "Saída de outro bloco"]];
const OUT_FUNCS = [["nao", "Não usar"], ["pwm", "PWM (duty)"], ["pwm_complementar", "PWM complementar (braço, com tempo morto)"],
  ["pwm_fase", "PWM com fase (ponte, duty fixo de 50 %)"],
  ["analogica", "Tensão média (PWM + RC)"], ["digital", "Digital (liga/desliga)"]];
const PWM_FNS = ["pwm", "pwm_complementar", "pwm_fase", "analogica"];
const hasN = c => c.funcao === "pwm_complementar" || c.funcao === "pwm_fase";     /* pode ter pino N */
/* campos iguais em todas as saidas com fase: elas dividem o mesmo timer */
const PHASE_SHARED = ["freq", "freq_sig", "fmin", "fmax", "dead"];
/* idem nas entradas que medem o mesmo pino (duty numa, frequencia na outra) */
const MEAS_SHARED = ["freq_min", "freq_varia", "invertido", "resistor"];
const isMeas = c => !!c && c.funcao === "pwm";

function defIn() { return { funcao: "nao", pino: "", escala: 1, offset: 0, invertido: false, resistor: "nenhum", origem: "", lim_lo: "", lim_hi: "",
  medir: "duty", freq_min: "", freq_varia: false }; }
function defOut() { return { funcao: "nao", pino: "", pino_n: "", dead: 1, lo: "", hi: "", freq: 20000, portadora: "", limiar: 0.5, sincronizar: "",
  freq_sig: "", fmin: "", fmax: "" }; }
function defBrk() { return { pino: "", ativo: "baixo", resistor: "" }; }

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
  for (const c of Object.values(outC)) if (c.freq_sig && !outKeys.has(c.freq_sig)) c.freq_sig = "";
  S.inCfg = inC; S.outCfg = outC;
}

/* renomear bloco: as chaves "velho.x" viram "novo.x" */
function renameKeys(oldName, newName) {
  const ren = k => k.startsWith(oldName + ".") ? newName + k.slice(oldName.length) : k;
  const remap = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [ren(k), v]));
  S.inCfg = remap(S.inCfg); S.outCfg = remap(S.outCfg);
  for (const c of Object.values(S.inCfg)) if (c.origem) c.origem = ren(c.origem);
  for (const c of Object.values(S.outCfg)) if (c.freq_sig) c.freq_sig = ren(c.freq_sig);
}

function pinLabel(p) { return p.button ? `B1 · ${p.pin} (botão azul)` : p.conn ? `${p.conn} · ${p.pin}` : `${p.pin} (lateral)`; }

function pinsFor(dir, fn) {
  if (!S.board) return [];
  return S.board.pins.filter(p => {
    if (p.reserved) return false;
    if (dir === "in" && fn === "analogica") return p.adc !== null && p.adc !== undefined;
    if (dir === "in" && fn === "pwm") return !!p.pwm_in;
    if (dir === "out" && fn === "pwm_complementar") return p.pwm && (p.pwm_n || []).length && p.pwm_timer !== S.board.task_timer;
    if (dir === "out" && PWM_FNS.includes(fn)) return p.pwm && p.pwm_timer !== S.board.task_timer;
    return !(dir === "out" && p.button);
  });
}

function usedPins() {
  const m = {};
  for (const [k, c] of Object.entries(S.inCfg)) if (c.funcao !== "nao" && c.funcao !== "bloco" && c.pino)
    m[c.pino] = { who: (m[c.pino] ? m[c.pino].who + ", " : "") + dispOfKey(k), key: k, dir: "in" };
  for (const [k, c] of Object.entries(S.outCfg)) {
    if (c.funcao === "nao") continue;
    if (c.pino) m[c.pino] = { who: dispOfKey(k), key: k, dir: "out" };
    if (hasN(c) && c.pino_n) m[c.pino_n] = { who: dispOfKey(k) + " (N)", key: k, dir: "out", n: true };
  }
  if (S.brk && S.brk.pino) m[S.brk.pino] = { who: "break", key: "#brk", dir: "in" };
  return m;
}

function pinExtra(p, dir, fn) {
  const uart = p.uart ? ` — ${p.uart}: usar desliga a serial (painel só pelo ST-LINK)` : "";
  if (dir === "in" && fn === "analogica") return ` — ADC canal ${p.adc}` + uart;
  if (dir === "in" && fn === "pwm") return ` — ${p.pwm_in}` + (p.pwm_in_free ? " (não tira nenhuma saída PWM)"
    : ` (tira as saídas PWM do ${p.pwm_in.split(" ")[0]})`) + uart;
  if (dir === "out" && fn === "pwm_complementar") return ` — ${p.pwm} (N em ${p.pwm_n.join(" ou ")})` + uart;
  if (dir === "out" && fn === "pwm_fase") return ` — ${p.pwm}${(p.pwm_n || []).length ? ` (N em ${p.pwm_n.join(" ou ")})` : ""}` + uart;
  if (dir === "out" && PWM_FNS.includes(fn)) return ` — ${p.pwm}` + uart;
  return (p.led ? " — LED da placa" : p.button ? " — deixa de desarmar a placa" : "") + uart;
}

/* pinos que podem ser a saida complementar (CHxN) do pino escolhido */
function nPinsOf(pin) {
  const p = S.board && S.board.pins.find(x => x.pin === pin);
  return p ? p.pwm_n || [] : [];
}

function nPinSelect(key, c, used) {
  const opts = nPinsOf(c.pino), optional = c.funcao === "pwm_fase";
  if (!c.pino) return `<span class="note">Escolha primeiro o pino principal (CHx).</span>`;
  if (optional && !opts.length) return "";
  let h = `<label class="field"><span>Pino complementar (N)</span><select class="pin${optional || (c.pino_n && opts.includes(c.pino_n)) ? "" : " bad"}" ` +
    `data-dir="out" data-sig="${esc(key)}" data-k="pino_n"><option value="">${optional ? "Sem complementar" : "— escolha —"}</option>`;
  for (const n of opts) {
    const u = used[n], busy = u && u.key !== key;
    const p = S.board.pins.find(x => x.pin === n) || { pin: n };
    h += `<option value="${n}"${c.pino_n === n ? " selected" : ""}${busy ? " disabled" : ""}>` +
      esc(pinLabel(p) + (p.n_of ? ` — ${p.n_of}` : "") + (busy ? ` — em uso por ${u.who}` : "")) + "</option>";
  }
  return h + "</select></label>";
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
    const busy = u && u.key !== key && !(dir === "in" && isMeas(cfg) && isMeas(S.inCfg[u.key]));   /* duty e frequencia: mesmo pino */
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

function numField(dir, key, k, label, val, ph = "") {
  return `<label class="field"><span>${label}</span><input type="text" inputmode="decimal" autocomplete="off" data-num="1" data-dir="${dir}" ` +
    `data-sig="${esc(key)}" data-k="${k}" value="${esc(numText(val))}" placeholder="${esc(numText(ph))}"></label>`;
}

function inOpts(key, c) {
  if (c.funcao === "analogica") {
    return numField("in", key, "escala", "Escala", c.escala) + numField("in", key, "offset", "Offset", c.offset) +
      numField("in", key, "lim_lo", "Proteção: para abaixo de", c.lim_lo, "sem limite") +
      numField("in", key, "lim_hi", "Proteção: para acima de", c.lim_hi, "sem limite") +
      `<span class="note">O bloco recebe <b>tensão × escala + offset</b>. Faixa do pino: 0 a ${S.board.vref} V.` +
      ` Com a placa armada, um valor fora da proteção (já em unidades reais) desliga tudo até reiniciar.</span>`;
  }
  if (c.funcao === "pwm") {
    const sel = (k, list, val) => `<select data-dir="in" data-sig="${esc(key)}" data-k="${k}">` + list.map(([v, l]) =>
      `<option value="${v}"${val === v ? " selected" : ""}>${l}</option>`).join("") + "</select>";
    return `<label class="field"><span>Medir</span>` + sel("medir", [["duty", "Duty (0 a 1)"], ["frequencia", "Frequência (Hz)"]], c.medir) + "</label>" +
      numField("in", key, "freq_min", "Menor frequência (Hz)", c.freq_min, 2000) +
      `<label class="field"><span>Resistor interno</span>` + sel("resistor", [["nenhum", "Nenhum"], ["pull-up", "Pull-up"], ["pull-down", "Pull-down"]], c.resistor) + "</label>" +
      `<label class="check"><input type="checkbox" data-dir="in" data-sig="${esc(key)}" data-k="invertido"${c.invertido ? " checked" : ""}> Invertido (conta o tempo em 0 V)</label>` +
      `<label class="check"><input type="checkbox" data-dir="in" data-sig="${esc(key)}" data-k="freq_varia"${c.freq_varia ? " checked" : ""}> A frequência do PWM muda (ex.: LLC)</label>` +
      `<span class="note">Lê o PWM de outro controlador, período por período: não use filtro RC. O sinal tem de ser de 0 a ${S.board.vref} V, ` +
      `com o GND das duas placas ligado. Sem PWM no pino, o duty vira 0 ou 1, conforme o nível. Abaixo da menor frequência ele conta como parado.</span>`;
  }
  if (c.funcao === "digital") {
    const btn = (S.board.pins.find(p => p.pin === c.pino) || {}).button;
    return `<label class="field"><span>Resistor interno</span><select data-dir="in" data-sig="${esc(key)}" data-k="resistor">` +
      [["nenhum", "Nenhum"], ["pull-up", "Pull-up"], ["pull-down", "Pull-down"]].map(([v, l]) =>
        `<option value="${v}"${c.resistor === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      `<label class="check"><input type="checkbox" data-dir="in" data-sig="${esc(key)}" data-k="invertido"${c.invertido ? " checked" : ""}> Invertido</label>` +
      (btn ? `<span class="note">Solto lê 1 e apertado lê 0 (a placa já tem o resistor). Marque <b>Invertido</b> para apertado = 1.</span>` : "");
  }
  if (c.funcao === "bloco")
    return `<span class="note">Recebe o valor calculado por outro bloco no mesmo período (sem passar por pino).</span>`;
  return "";
}

/* frequencia fixa ou vinda de uma saida de bloco (Hz), com a faixa permitida */
function freqOpts(key, c) {
  const sigs = allSigs("out").filter(s => s.key !== key);
  let h = `<label class="field"><span>Frequência</span><select data-dir="out" data-sig="${esc(key)}" data-k="freq_sig">` +
    `<option value="">Fixa</option>` + sigs.map(s =>
      `<option value="${esc(s.key)}"${c.freq_sig === s.key ? " selected" : ""}>Pelo código: ${esc(s.disp)}</option>`).join("") + "</select></label>";
  if (!c.freq_sig) return h + numField("out", key, "freq", "Valor (Hz)", c.freq, 20000);
  return h + numField("out", key, "fmin", "Mínima permitida (Hz)", c.fmin, "obrigatório") +
    numField("out", key, "fmax", "Máxima permitida (Hz)", c.fmax, "obrigatório") +
    numField("out", key, "freq", "Ao armar (Hz)", c.freq, 20000);
}

function freqNote(c) {
  return c.freq_sig ? " <b>Frequência pelo código:</b> o bloco dá o valor em Hz; fora da faixa, a placa usa o limite mais " +
    "próximo. A frequência <i>ao armar</i> vale até o primeiro cálculo." : "";
}

function outOpts(key, c, used) {
  if (c.funcao === "pwm_fase") {
    return nPinSelect(key, c, used) +
      (c.pino_n ? numField("out", key, "dead", "Tempo morto (µs)", c.dead, "obrigatório") : "") + freqOpts(key, c) +
      `<span class="note">O sinal é a <b>fase em graus</b>: maior = mais atrasada. Vale a diferença entre as saídas com fase, ` +
      `de 0 a 180°, então use pelo menos duas, no mesmo timer (no TIM1, com pino N, tempo morto e break). O duty é sempre 50 %. ` +
      `Ao armar, todas começam em fase.${freqNote(c)}</span>`;
  }
  if (PWM_FNS.includes(c.funcao)) {
    const an = c.funcao === "analogica", comp = c.funcao === "pwm_complementar";
    const dhi = an ? S.board.vref : 1, dport = an ? "dente" : "triangular";
    const compHtml = comp ? nPinSelect(key, c, used) +
      numField("out", key, "dead", "Tempo morto (µs)", c.dead, "obrigatório") +
      `<span class="note">Pino principal = chave de cima (duty pedido); pino N = chave de baixo, com o tempo morto ` +
      `entre as duas. MOSFET: em geral 0,2–1 µs; IGBT: 1–3 µs (máx. ${fmt(S.board.dead_max_us)} µs). ` +
      `Armada com duty 0, a de baixo fica ligada; desarmada, as duas desligadas.</span>` : "";
    return compHtml + numField("out", key, "lo", "Valor p/ 0 %", c.lo, 0) + numField("out", key, "hi", "Valor p/ 100 %", c.hi, dhi) +
      freqOpts(key, c) +
      `<label class="field"><span>Portadora</span><select data-dir="out" data-sig="${esc(key)}" data-k="portadora">` +
      [["", `Padrão (${dport})`], ["triangular", "Triangular"], ["dente", "Dente de serra"]].map(([v, l]) =>
        `<option value="${v}"${c.portadora === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>" +
      (c.freq_sig ? "" : `<label class="field"><span>ADC sincronizado</span><select data-dir="out" data-sig="${esc(key)}" data-k="sincronizar">` +
      [["", "Não"], ["vale", "Vale (pulso ligado)"], ["pico", "Pico (pulso desligado)"]].map(([v, l]) =>
        `<option value="${v}"${(c.sincronizar || "") === v ? " selected" : ""}>${l}</option>`).join("") + "</select></label>") +
      `<span class="note">${an ? "Coloque um filtro RC no pino (ex.: 10 kΩ + 1 µF) para ver a tensão média."
        : "duty = (valor − mín) / (máx − mín), limitado a 0..100 %."}` +
      (c.sincronizar ? ` <b>ADC sincronizado:</b> as entradas analógicas são lidas sempre no ${c.sincronizar === "vale"
        ? "meio do pulso ligado" : "meio do pulso desligado"}, longe do chaveamento. Precisa de portadora triangular ` +
        "e de um período da tarefa múltiplo do período do PWM." : "") + freqNote(c) +
      (c.freq_sig ? " Com ela variando não há ADC sincronizado: filtre a medida." : "") + `</span>`;
  }
  if (c.funcao === "digital") return numField("out", key, "limiar", "Liga acima de", c.limiar, 0.5);
  return "";
}

/* saida sem pino que manda na frequencia de outra */
function freqUser(key) {
  const of = Object.entries(S.outCfg).filter(([, c]) => PWM_FNS.includes(c.funcao) && c.freq_sig === key).map(([k]) => esc(dispOfKey(k)));
  return of.length ? `Frequência (Hz) do PWM de <b>${of.join(", ")}</b>.` : "";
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
        h += `<td colspan="2" class="unused">${dir === "in" ? "O bloco recebe 0 nesta entrada." : freqUser(key) || "Calculada e visível no painel ao vivo, mas não vai a nenhum pino."}</td></tr>`;
        continue;
      }
      const where = dir === "in" && c.funcao === "bloco" ? srcSelect(key, c) : pinSelect(dir, key, c, used);
      h += `<td>${where}</td><td><div class="opts">${dir === "in" ? inOpts(key, c) : outOpts(key, c, used)}</div></td></tr>`;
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
      : `<span class="mcu st">${p.reserved ? "reservado" : p.uart ? "serial" : (p.led ? "LED" : "livre")}</span>`;
    return `<div class="pinbox ${cls}" title="${esc(p.reserved || (u ? u.who : p.uart || ""))}"><b>${p.conn}</b> <span class="mcu">${p.pin}</span>${tag}</div>`;
  }).join("");
}

/* ---- protecao por hardware: entrada de break do TIM1 */
function tim1Pins() { return S.board.pins.filter(p => p.pwm_timer === "TIM1").map(p => p.conn || p.pin); }
function usesTim1() {
  return Object.values(S.outCfg).some(c => PWM_FNS.includes(c.funcao) && c.pino &&
    (S.board.pins.find(p => p.pin === c.pino) || {}).pwm_timer === "TIM1");
}

function renderBreak() {
  const pins = S.board.pins.filter(p => p.brk && !p.reserved);
  $("#brkSec").style.display = pins.length ? "" : "none";
  if (!pins.length) return;
  const b = S.brk, used = usedPins();
  const sel = (k, list, val) => `<select data-dir="brk" data-k="${k}">` +
    list.map(([v, l]) => `<option value="${v}"${val === v ? " selected" : ""}>${esc(l)}</option>`).join("") + "</select>";
  let h = `<div class="opts"><label class="field"><span>Pino de break</span>` +
    sel("pino", [["", "Não usar"], ...pins.map(p => {
      const u = used[p.pin], busy = u && u.key !== "#brk";
      return [p.pin, pinLabel(p) + ` — ${p.brk}` + (busy ? ` — em uso por ${u.who}` : "")];
    })], b.pino) + "</label>";
  if (b.pino) {
    h += `<label class="field"><span>Falha quando o pino está em</span>` +
      sel("ativo", [["baixo", "Nível baixo (0 V = falha)"], ["alto", "Nível alto (3,3 V = falha)"]], b.ativo) + "</label>" +
      `<label class="field"><span>Resistor interno</span>` +
      sel("resistor", [["", `Padrão (${b.ativo === "alto" ? "pull-down" : "pull-up"})`], ["pull-up", "Pull-up"],
        ["pull-down", "Pull-down"], ["nenhum", "Nenhum"]], b.resistor) + "</label>";
  }
  h += "</div>";
  let note = "Ligue aqui a saída de falha do driver (FAULT) ou um comparador de sobrecorrente. Quando a entrada fica " +
    "ativa, o próprio timer desliga as saídas do TIM1 na hora, sem depender do programa, e a placa para até reiniciar. " +
    "Com a entrada ativa a placa não arma. Não há filtro interno: se o sinal for ruidoso, ponha um RC.";
  if (b.pino) {
    const res = b.resistor || (b.ativo === "alto" ? "pull-down" : "pull-up");
    const failsafe = (b.ativo === "baixo" && res === "pull-down") || (b.ativo === "alto" && res === "pull-up");
    note += failsafe ? " Com este resistor, um fio solto conta como falha (a placa não arma)."
      : " Com este resistor, um fio solto <b>não</b> dispara o break: confira a ligação.";
    if (!usesTim1()) note += ` <b>Precisa de uma saída PWM no TIM1</b> (pinos ${tim1Pins().join(", ")}).`;
  }
  $("#brkBox").innerHTML = h + `<span class="note">${note}</span>`;
}

function pointsOf(ts, step) {                /* igual a _points do gerador */
  const n = Math.round(ts / step);
  return n >= 1 && n <= 100 && Math.abs(ts - n * step) <= 1e-6 * ts ? n : 0;
}

function defaultTs() {
  const coder = S.blocks.filter(b => b.kind === "coder" && b.ts), slow = Math.max(0, ...S.blocks.map(b => b.ts || 0));
  /* circuito com passo menor que o do controle: vale o do controle, e o circuito roda varias vezes nele */
  if (coder.length && coder.every(b => pointsOf(slow, b.ts))) return slow;
  return coder.length ? coder[0].ts : slow || null;
}

function renderWiring() {
  const ok = !!(S.blocks.length && S.board);
  $("#needModel").style.display = ok ? "none" : "";
  $("#wiring").style.display = ok ? "" : "none";
  if (!ok) return;
  $("#boardSel").value = S.board.id;
  const tsDef = defaultTs();
  $("#tsInput").placeholder = tsDef ? numText(+(tsDef * 1e6).toPrecision(6)) : "obrigatório";
  $("#tsInput").value = S.ts ? numText(+(S.ts * 1e6).toPrecision(6)) : "";
  const ts = S.ts || tsDef;
  $("#tsInfo").innerHTML = ts ? `= ${fmt(1 / ts / 1e3)} kHz${S.ts ? "" : " (do bloco)"}` : "";
  renderIoTable("in");
  renderIoTable("out");
  renderBreak();
  renderPinMap();
  $("#optFloat").checked = S.opts.float;
  $("#optStop").checked = S.opts.stop;
  $("#optArm").checked = !!S.opts.arm;
  $("#optOut").value = S.opts.out;
}

function onWiringChange(e) {
  const el = e.target;
  const dir = el.dataset.dir, key = el.dataset.sig, k = el.dataset.k;
  if (dir === "brk" && k) {
    S.brk[k] = el.value;
    markDirty(); renderWiring(); scheduleValidate();
    return;
  }
  if (!dir || !key) return;
  const cfg = (dir === "in" ? S.inCfg : S.outCfg)[key];
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.dataset.num) {
    v = el.value.trim() === "" ? "" : parseNum(el.value);
    if (Number.isNaN(v)) { badNum(el.value); renderWiring(); return; }     /* volta o valor anterior */
  }
  cfg[k] = v;
  if (k === "funcao" && v !== "nao" && v !== "bloco" && cfg.pino && !pinsFor(dir, v).some(p => p.pin === cfg.pino)) cfg.pino = "";
  if (dir === "in" && isMeas(cfg)) {
    /* pino solto deve ler duty 0 */
    if (k === "funcao" && cfg.resistor === "nenhum") cfg.resistor = cfg.invertido ? "pull-up" : "pull-down";
    if (k === "invertido" && cfg.resistor === (v ? "pull-down" : "pull-up")) cfg.resistor = v ? "pull-up" : "pull-down";
    const same = Object.entries(S.inCfg).filter(([o, c]) => o !== key && isMeas(c) && c.pino && c.pino === cfg.pino).map(([, c]) => c);
    if (k === "pino" && same.length) for (const f of MEAS_SHARED) cfg[f] = same[0][f];
    else for (const c of same) for (const f of MEAS_SHARED) c[f] = cfg[f];
    if (k === "pino" && same.length && same[0].medir === cfg.medir) cfg.medir = cfg.medir === "duty" ? "frequencia" : "duty";
  }
  if (dir === "out" && k === "freq_sig" && v) cfg.sincronizar = "";      /* o ADC sincronizado pede frequencia fixa */
  if (dir === "out" && hasN(cfg)) {
    /* pino N: o primeiro livre que serve para o pino principal escolhido (com fase, pode ficar sem) */
    const opts = nPinsOf(cfg.pino);
    if (!opts.includes(cfg.pino_n) && (cfg.funcao === "pwm_complementar" || k !== "pino_n")) {
      const used = usedPins();
      cfg.pino_n = opts.find(n => !used[n] || used[n].key === key) || "";
    }
    if (k === "funcao" && cfg.dead === "") cfg.dead = 1;
  }
  if (dir === "out" && cfg.funcao === "pwm_fase") {
    const others = Object.entries(S.outCfg).filter(([o, c]) => o !== key && c.funcao === "pwm_fase").map(([, c]) => c);
    if (k === "funcao" && others.length) for (const f of PHASE_SHARED) cfg[f] = others[0][f];
    else if (PHASE_SHARED.includes(k)) for (const c of others) c[k] = cfg[k];
  }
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

/* campos que a tela edita; os outros (ex.: "ferramentas") passam intactos ao gravar e salvar */
const UI_KEYS = ["placa", "blocos", "entradas", "saidas", "break", "periodo", "forcar_float",
  "parar_se_estourar", "armar_ao_ligar", "saida", "modelo", "cscript", "parametros"];

function buildProject() {
  const proj = Object.assign({}, S.extra, { placa: S.board.id, blocos: [], entradas: [], saidas: [] });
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
      else {
        e.invertido = !!c.invertido; e.resistor = c.resistor;
        if (c.funcao === "pwm") { e.medir = c.medir; if (c.freq_min !== "") e.freq_min = c.freq_min; if (c.freq_varia) e.freq_varia = true; }
      }
    }
    proj.entradas.push(e);
  }
  for (const s of allSigs("out")) {
    const c = S.outCfg[s.key];
    if (!c || c.funcao === "nao") continue;
    const o = { sinal: s.key, funcao: c.funcao, pino: c.pino ? pinOut(c.pino) : "" };
    if (c.funcao === "digital") o.limiar = c.limiar === "" ? 0.5 : c.limiar;
    else {
      const phase = c.funcao === "pwm_fase";
      if (c.funcao === "pwm_complementar" || (phase && c.pino_n)) {
        o.pino_n = c.pino_n ? pinOut(c.pino_n) : "";
        o.tempo_morto = c.dead === "" ? "" : +(c.dead * 1e-6).toPrecision(12);   /* tela em µs, arquivo em s */
      }
      if (!phase && (c.lo !== "" || c.hi !== "")) {
        const an = c.funcao === "analogica";
        o.faixa = [c.lo === "" ? 0 : c.lo, c.hi === "" ? (an ? S.board.vref : 1) : c.hi];
      }
      o.freq_pwm = c.freq === "" ? 20000 : c.freq;
      if (c.freq_sig) {
        o.freq_sinal = c.freq_sig;
        o.faixa_freq = [c.fmin === "" ? null : c.fmin, c.fmax === "" ? null : c.fmax];
      }
      if (c.portadora && !phase) o.portadora = c.portadora;
      if (c.sincronizar && !phase && !c.freq_sig) o.sincronizar = c.sincronizar;
    }
    proj.saidas.push(o);
  }
  if (S.brk && S.brk.pino) {
    proj.break = { pino: pinOut(S.brk.pino), ativo: S.brk.ativo || "baixo" };
    if (S.brk.resistor) proj.break.resistor = S.brk.resistor;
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
      escala: e.escala ?? 1, offset: e.offset ?? 0, invertido: !!e.invertido,
      resistor: e.resistor || (e.funcao !== "pwm" ? "nenhum" : e.invertido ? "pull-up" : "pull-down"),
      medir: e.medir || "duty", freq_min: e.freq_min ?? "", freq_varia: !!e.freq_varia,
      lim_lo: e.limite && e.limite[0] !== null ? e.limite[0] : "", lim_hi: e.limite && e.limite[1] !== null ? e.limite[1] : "" });
  }
  const seen = {}, dropped = [];
  for (const o of proj.saidas || []) {
    const c = S.outCfg[o.sinal]; if (!c) continue;
    /* a tela guarda um pino por saida; um segundo pino do mesmo sinal seria perdido ao salvar */
    if (seen[o.sinal]) { dropped.push(`${o.sinal} → ${o.pino}`); continue; }
    seen[o.sinal] = true;
    const f = o.faixa || ["", ""];
    const dt = o.tempo_morto;
    Object.assign(c, { funcao: o.funcao || "pwm", pino: pinIn(o.pino), lo: f[0], hi: f[1],
      freq: o.freq_pwm ?? 20000, portadora: o.portadora || "", limiar: o.limiar ?? 0.5,
      sincronizar: o.sincronizar || "", pino_n: pinIn(o.pino_n), freq_sig: o.freq_sinal || "",
      fmin: (o.faixa_freq || [])[0] ?? "", fmax: (o.faixa_freq || [])[1] ?? "",
      dead: dt !== undefined && dt !== null && dt !== "" ? +(dt * 1e6).toPrecision(6)
        : (o.funcao === "pwm_complementar" || (o.funcao === "pwm_fase" && o.pino_n) ? "" : 1) });
  }
  const br = proj.break;
  S.brk = br && br.pino ? { pino: pinIn(br.pino), ativo: br.ativo || "baixo", resistor: br.resistor || "" } : defBrk();
  S.ioDropped = dropped;
  S.extra = Object.fromEntries(Object.entries(proj).filter(([k]) => !UI_KEYS.includes(k)));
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
  for (const s of allSigs("out")) {
    const c = S.outCfg[s.key];
    if (c.funcao !== "nao" && !c.pino) missing.push(s.disp);
    else if (c.funcao === "pwm_complementar" && !c.pino_n) missing.push(`${s.disp} (pino N)`);
  }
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
      `a cada ${fmt(v.budget_us)} µs (${fmt(v.freq_khz)} kHz), com ${n} ligaç${n === 1 ? "ão" : "ões"}.` +
      v.blocks.filter(b => b.points > 1).map(b => ` O circuito <b>${esc(b.name)}</b> é calculado <b>${b.points} vezes</b> ` +
        `em cada período (um ponto a cada ${fmt(v.budget_us / b.points)} µs).`).join(""));
    if (v.warnings.length) h += msgBox("warn", "<b>Avisos:</b><ul>" + v.warnings.map(w => `<li>${esc(w)}</li>`).join("") + "</ul>");
    box.innerHTML = h;
  } else box.innerHTML = "";
  updateSteps();
  renderRunSummary();
}
