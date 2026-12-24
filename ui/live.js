/* Passo 4: painel ao vivo (telemetria + osciloscopio pela serial ou pelo cabo SWD do ST-LINK) */
"use strict";

/* paleta categorica validada (ordem fixa; a cor segue o sinal, nunca a posicao) */
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const DECIMS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];

const L = {
  st: null, polling: false, running: false, armedAt: 0, scope: null, seq: 0,
  hidden: {}, hoverX: null, lastWinKey: "", progKey: "", hist: [], levelAuto: true,
  lost: null, reviving: false, connecting: false, portPick: null,
};

function fmtT(s) {
  const a = Math.abs(s);
  if (a === 0) return "0";
  if (a < 1e-3) return fmt(s * 1e6) + " µs";
  if (a < 1) return fmt(s * 1e3) + " ms";
  return fmt(s) + " s";
}
/* sinal NaN/infinito chega como null (JSON): Number.isFinite nao o confunde com 0 */
function fmtV(v) {
  if (!Number.isFinite(v)) return "—";
  const a = Math.abs(v);
  if (a !== 0 && (a < 1e-3 || a >= 1e5)) return v.toExponential(3).replace(".", ",");
  return (+v.toPrecision(5)).toLocaleString("pt-BR", { maximumFractionDigits: 6 });
}

/* ------------------------------------------------------------ portas */
const portName = p => p === "STLINK" ? "ST-LINK" : p;

async function refreshPorts() {
  const r = await api("ports");
  if (r.error) return null;
  $("#portSel").innerHTML = r.ports.map(p =>
    `<option value="${esc(p.port)}">${esc(p.port === "SIMULADOR" || p.swd ? p.desc : `${p.port} — ${p.desc}`)}${p.stlink ? "  ✓ ST-LINK" : ""}</option>`).join("");
  /* sem porta COM de ST-LINK (ex.: Blue Pill com ST-LINK V2 avulso): pelo cabo de gravacao */
  /* a porta que caiu, a conectada, a escolhida aqui ou a ultima usada. Nunca "a que estava na
     lista": sem a placa a lista pula para outra, e la ficaria quando a placa voltasse */
  const want = [L.lost, r.connected, L.portPick, r.last].find(x => x && r.ports.some(p => p.port === x));
  const pick = r.ports.find(p => p.port === want) || r.ports.find(p => p.stlink) ||
    r.ports.find(p => p.swd) || r.ports[0];
  if (pick) $("#portSel").value = pick.port;
  return r;
}

async function searchPorts() {                  /* botao ↻: sempre responde alguma coisa */
  const r = await refreshPorts();
  if (!r) return;
  const st = r.ports.filter(p => p.stlink).map(p => p.port);
  toast(L.st && L.st.connected ? `Já conectado em ${portName(L.st.port)}.`
    : st.length ? `Placa encontrada em ${st.join(", ")}.` + (L.lost ? " Reconectando…" : " Clique em Conectar.")
    : "Nenhuma placa com porta COM encontrada. Confira o cabo USB.");
}

/* devolve null se conectou, ou o erro */
async function connectTo(port) {
  if (L.connecting) return { message: "Já há uma conexão em andamento." };
  L.connecting = true;
  try {
    /* o simulador imita o projeto; pelo ST-LINK o servidor precisa saber a placa */
    const sim = (port === "SIMULADOR" && S.blocks.length) || port === "STLINK"
      ? { project: buildProject(), project_path: S.projectPath } : {};
    const r = await api("connect", { port, ...sim });
    if (r.error) return r.error;
    L.st = r; L.scope = null; L.seq = 0; L.lastWinKey = ""; L.hist = []; L.levelAuto = true;
    L.running = false; L.lost = null;
    return null;
  } finally { L.connecting = false; }
}

/* A conexao caiu sem ninguem pedir (cabo solto, placa sem energia): espera a porta voltar e
   reconecta. So o painel volta: a placa volta desarmada e quem arma e o usuario. */
async function revive() {
  if (L.reviving) return;
  L.reviving = true;
  while (L.lost && !S.lost) {
    await new Promise(ok => setTimeout(ok, L.lost === "STLINK" ? 3000 : 1000));
    if (!L.lost || S.lost || L.connecting) continue;
    const r = await api("ports"), port = L.lost;
    if (r.error || !port || !r.ports.some(p => p.port === port)) continue;
    const err = await connectTo(port);          /* a porta aparece antes de a placa ficar pronta: insiste */
    if (err) continue;
    await refreshPorts();
    toast(`Placa de volta em ${portName(port)}. Arme de novo se quiser continuar.`);
    renderLive();
    startPolling();
  }
  L.reviving = false;
}

async function toggleConnect() {
  if (L.connecting) return;
  const lost = L.lost;
  L.lost = null;
  if (L.st && L.st.connected) {
    stopScope(true);
    L.st = await api("disconnect");
  } else {
    const port = $("#portSel").value;
    $("#connState").className = "pill wait";
    $("#connState").textContent = port === "STLINK" ? "conectando pelo ST-LINK…" : "conectando…";
    const err = await connectTo(port);
    if (err && lost === port) {                 /* ainda sem cabo: continua esperando */
      L.lost = lost; renderLive(); revive();
      toast("A placa ainda não voltou. Assim que o cabo for ligado, o painel reconecta sozinho.");
      return;
    }
    if (err) { L.st = null; renderLive(); $("#liveMsg").innerHTML = msgBox("err", esc(err.message), err.details); return; }
  }
  renderLive();
  startPolling();
}

function startPolling() {
  if (L.polling) return;
  L.polling = true;
  const tick = async () => {
    if (S.lost || !(L.st && L.st.connected)) {
      L.polling = false;
      if (!S.lost && L.st && L.st.link_error && L.st.port) { L.lost = L.st.port; L.running = false; renderLive(); revive(); }
      return;
    }
    const r = await api("live");
    if (!r.error) {
      L.st = r;
      noteTele(r.tele);
      if (L.running && L.fineSeen !== undefined && r.fine_refused > L.fineSeen) {
        L.fineSeen = r.fine_refused; L.running = false;
        const coarse = [...$("#scWin").options].find(o => +o.value >= 1);
        if (coarse) $("#scWin").value = coarse.value;
        toast("Não sobra tempo no período para gravar todos os pontos: voltei para uma amostra por período.");
      }
      if (r.scope_seq !== L.seq) await fetchScope();
      /* captura pedida que se perdeu (byte perdido na serial, placa reiniciada): pede de novo */
      else if (L.running && !r.armed && L.st === r && Date.now() - L.armedAt > 1500) await armScope();
      autoForce();
      renderLive();
    }
    setTimeout(tick, 300);
  };
  tick();
}

/* ------------------------------------------------------------- telas */
function renderLive() {
  const st = L.st, on = !!(st && st.connected);
  updateSteps();
  $("#btnConnect").textContent = on ? "Desconectar" : "Conectar";
  $("#btnConnect").className = on ? "" : "primary";
  $("#portSel").disabled = on;
  const pill = $("#connState");
  if (!on) { pill.className = "pill" + (st && st.link_error ? " err" : ""); pill.textContent = L.lost ? `esperando a placa voltar em ${portName(L.lost)}…` : st && st.link_error ? "conexão perdida" : "desconectado"; }
  else if (st.silent) { pill.className = "pill wait"; pill.textContent = `${portName(st.port)}: sem dados da placa`; }
  else { pill.className = "pill ok"; pill.textContent = `conectado ${st.port === "STLINK" ? "pelo" : "em"} ${portName(st.port)}`; }

  let msg = "";
  if (L.lost) msg += msgBox("warn", `<b>Perdi o contato com a placa</b> (cabo USB solto ou placa sem energia). ` +
      `Ligue o cabo de novo: o painel reconecta sozinho em ${esc(portName(L.lost))}, com a placa desarmada.`, st && st.link_error);
  else if (st && st.link_error) msg += msgBox("err", esc(st.link_error));
  if (on && st.legacy) msg += msgBox("warn", "<b>A placa está com um firmware antigo,</b> que não tem o painel. Grave de novo no passo 3 e reconecte.");
  else if (on && st.silent && !st.info) msg += msgBox("warn", "Nenhum dado chegando. " + (st.port === "STLINK"
      ? "O ST-LINK está falando com a placa, mas o programa não responde: ele pode estar travado ou com um cálculo maior que o período."
      : (S.board && S.board.ui && S.board.ui.port_hint) || "Confira se esta é a porta do ST-LINK e se a placa foi gravada por esta versão.") +
      " Aperte o botão RESET da placa se precisar.");
  if (on && st.info && S.valid && st.info.model !== S.valid.label && st.port !== "SIMULADOR")
    msg += msgBox("info", `A placa está rodando <b>${esc(st.info.model)}</b>, que não é o projeto aberto agora (${esc(S.valid.label)}). Grave no passo 3 se quiser atualizar.`);
  if (on && st.tele && st.tele.stopped)
    msg += msgBox("err", `<b>Saídas desligadas por segurança:</b> ${esc(st.stop_reason || "?")}. Corrija a causa e clique em <b>Reiniciar placa</b> (ou aperte RESET).`);
  $("#liveMsg").innerHTML = msg;

  $("#liveBody").style.display = on && st.info ? "" : "none";
  if (!(on && st.info)) return;
  renderArm();
  renderStats();
  renderScopeControls();
  renderScopeState();
  renderScopeStats();
  renderReport();
  renderParams();
  $("#liveLog").textContent = (st.log || []).join("\n") || "(nenhuma)";
}

/* ------------------------------------------------- parametros ao vivo */
function renderParams() {
  const ps = L.st.params || [];
  $("#paramBox").style.display = ps.length ? "" : "none";
  if (!ps.length) return;
  const key = ps.map(p => p.name).join(",");
  const tb = $("#paramTable");
  if (tb.dataset.key !== key) {              /* so recria quando muda a lista (mantem o que foi digitado) */
    tb.dataset.key = key;
    tb.innerHTML = "<tr><th>Parâmetro</th><th>Valor na placa</th><th>Novo valor</th><th></th></tr>" +
      ps.map((p, i) => `<tr><td><code>${esc(p.name)}</code></td><td class="pv" data-i="${i}"></td>` +
        `<td><input type="text" inputmode="decimal" autocomplete="off" class="pin" data-i="${i}" style="width:120px"></td>` +
        `<td><button class="pset" data-i="${i}">Aplicar</button></td></tr>`).join("");
  }
  ps.forEach((p, i) => {
    const td = tb.querySelector(`.pv[data-i="${i}"]`);
    if (td) td.textContent = p.value === null ? "—" : fmtV(p.value);
  });
}

async function applyParam(i) {
  const inp = $("#paramTable").querySelector(`.pin[data-i="${i}"]`);
  if (!inp) return;
  if (inp.value.trim() === "") { toast("Digite um número."); return; }
  const v = parseNum(inp.value);
  if (!isFinite(v)) { badNum(inp.value); return; }
  const r = await api("param", { index: i, value: v });
  if (r.error) { toast(r.error.message); return; }
  inp.value = "";
  L.hist = []; L.scopeAt = 0;                /* os sinais vao mudar: a faixa antiga nao vale mais */
  toast(`${L.st.params[i].name} = ${fmtV(v)} enviado à placa`);
}

/* ------------------------------------------------ armar / desarmar */
function renderArm() {
  const t = L.st.tele, bar = $("#armBar");
  if (!t || t.out === null || t.out === undefined) { bar.innerHTML = ""; bar.className = "armbar"; bar.dataset.key = ""; return; }  /* firmware antigo */
  let cls, state, why, btn;
  if (L.st.silent) {                             /* nada de "ARMADA" com dados velhos */
    cls = "off"; state = "? Sem resposta";
    why = `Último estado recebido: ${t.stopped ? "parada por falha" : t.out ? "ARMADA" : "desarmada"}. ` +
      "Armada pelo painel, a placa se desarma sozinha depois de 1 s sem ele.";
    btn = t.out ? `<button class="big danger" data-act="disarm">Desarmar</button>` : "";
  } else if (t.stopped) {
    cls = "fault"; state = "✖ PARADA POR FALHA"; why = "Saídas desligadas até reiniciar a placa.";
    btn = `<button class="big" data-act="reboot">Reiniciar placa</button>`;
  } else if (t.out) {
    cls = "on"; state = "⚡ ARMADA"; why = "Saídas ligadas, blocos rodando.";
    btn = `<button class="big danger" data-act="disarm">Desarmar</button>`;
  } else {
    cls = "off"; state = "○ Desarmada";
    const r = t.disarm_reason || "";
    why = "Saídas em 0; as entradas continuam sendo lidas." + (r.startsWith("nao armou")
      ? ` Não armou: ${r.replace(/^nao armou:\s*/, "")}.` : r ? ` Último desarme: ${r}.` : "");
    btn = `<button class="big primary" data-act="arm">Armar</button>`;
  }
  const key = cls + "|" + why;
  if (bar.dataset.key === key) return;           /* nao recria o botao a cada leitura */
  bar.dataset.key = key;
  bar.className = "armbar " + cls;
  bar.innerHTML = `<span class="state">${state}</span><span class="why">${esc(why)}</span>${btn}`;
}

async function armAction(act) {
  if (act === "arm" && !confirm("Ligar as saídas da placa?\n\nOs blocos recomeçam do estado inicial. " +
      "Se o painel parar de responder por 1 s, a placa desarma sozinha.")) return;
  const r = await api(act);
  if (r.error) { toast(r.error.message); return; }
  toast(act === "arm" ? "Armando…" : act === "disarm" ? "Saídas desarmadas" : "Reiniciando a placa…");
}

function renderStats() {
  const t = L.st.tele, info = L.st.info;
  if (!t) { $("#liveStats").innerHTML = ""; return; }
  const tsUs = info.ts * 1e6;
  const tiles = [
    ["Tarefa", t.stopped ? "✖ PARADA" : "● Rodando", t.stopped ? "saídas desligadas" : `há ${fmtT(t.count * info.ts)}`, t.stopped],
    ["Cálculo dos blocos", fmt(t.calc) + " µs", `máx ${fmt(t.calc_max)} µs (${fmt(t.calc_max / tsUs * 100)} % do período)`, false],
    ["Ocupação máxima", fmt(t.occ) + " %", `do período de ${fmt(tsUs)} µs`, t.occ > 80],
    ["Estouros de tempo", String(t.overruns), t.overruns ? "o cálculo não coube no período" : "nenhum", t.overruns > 0],
  ];
  $("#liveStats").innerHTML = tiles.map(([k, v, sub, bad]) =>
    `<div class="stat${bad ? " alarm" : ""}"><div class="k">${k}</div><div class="v">${esc(v)}</div><div class="sub">${esc(sub)}</div></div>`).join("") +
    `<div class="stat"><div class="k">Máximos</div><div class="v" style="font-size:14px;margin-top:6px"><button id="btnResetMax">Zerar máximos</button></div></div>`;
}

function chNames() {
  const info = L.st.info;
  return info.names.slice(0, info.ch);
}

function renderScopeControls() {
  const info = L.st.info, names = chNames();
  const key = `${info.model}|${info.ts}|${info.n}|${names.join(",")}`;
  if (key === L.lastWinKey) return;          /* so recria quando muda a placa/firmware */
  L.lastWinKey = key;
  /* outro programa na placa: janela e nivel voltam ao padrao; o gatilho segue o sinal pelo nome */
  const changed = key !== L.progKey;
  L.progKey = key;
  if (changed) { L.hist = []; L.levelAuto = true; }
  const curWin = changed ? "" : $("#scWin").value;
  /* circuito com varios pontos por periodo: a primeira janela mostra todos eles (valor < 1 periodo) */
  const wins = [...(info.points > 1 ? [1 / info.points] : []), ...DECIMS];
  $("#scWin").innerHTML = wins.map(d =>
    `<option value="${d}">${fmtT(info.n * d * info.ts)}  (amostra a cada ${fmtT(+(d * info.ts).toPrecision(6))}${d < 1 ? ", dentro do período" : ""})</option>`).join("");
  const def = DECIMS.find(d => info.n * d * info.ts >= 0.04) || 1;   /* ~40 ms: alguns ciclos de 50/60 Hz */
  $("#scWin").value = wins.includes(+curWin) ? curWin : def;
  const opt = $("#scTrig").selectedOptions[0];
  const curTrig = !opt ? "" : opt.value === "-1" ? "-1" : String(names.indexOf(opt.textContent));
  $("#scTrig").innerHTML = `<option value="-1">Livre (sem gatilho)</option>` +
    names.map((n, k) => `<option value="${k}">${esc(n)}</option>`).join("");
  const keepTrig = curTrig !== "" && (curTrig !== "-1" || opt.value === "-1");
  $("#scTrig").value = keepTrig ? curTrig : (names.length ? "0" : "-1");
  $("#scLegend").innerHTML = names.map((n, k) =>
    `<label><input type="checkbox" data-ch="${k}"${L.hidden[n] ? "" : " checked"}><span class="sw" style="background:${SERIES[k % 8]}"></span>${esc(n)}</label>`).join("");
  drawScope();
}

function renderScopeState() {
  const el = $("#scState");
  $("#scRun").textContent = L.running ? "■ Parar" : "▶ Iniciar";
  $("#scRun").className = L.running ? "" : "primary";
  $("#scForce").disabled = !L.st.armed;
  /* esperando uma captura: o grafico ainda e o da anterior, e exporta-la agora enganaria */
  $("#scCsv").disabled = !L.scope || (L.running && L.st.armed && $("#scMode").value === "unico");
  if (L.st.armed) { el.className = "pill wait"; el.textContent = +$("#scTrig").value >= 0 ? "aguardando disparo…" + waitReason() : "capturando…"; }
  else if (L.running) { el.className = "pill ok"; el.textContent = "recebendo"; }
  else { el.className = "pill"; el.textContent = L.scope ? `parado · captura das ${scopeTime().toLocaleTimeString("pt-BR")}` : ""; }
  if (L.scope && L.scopeForced) {
    el.className = "pill wait";
    el.textContent += (el.textContent ? " · " : "") + "última captura sem gatilho (forçada)";
  }
}

/* ---- nivel do gatilho: acompanha o sinal escolhido ate o usuario digitar um */
function noteTele(t) {                      /* ultimos ~10 s de telemetria, para saber a faixa dos sinais */
  if (!t) return;
  if (t.out !== L.histOut) { L.hist = []; L.histOut = t.out; }       /* armou ou desarmou: os sinais mudam */
  if (t.count === L.histCount) return;
  L.histCount = t.count;
  L.hist.push(t.values);
  if (L.hist.length > 40) L.hist.shift();
}
function sigRange(k) {
  let mn = Infinity, mx = -Infinity;
  const see = v => { if (Number.isFinite(v)) { mn = Math.min(mn, v); mx = Math.max(mx, v); } };
  for (const v of L.hist) see(v[k]);
  if (L.scope && L.scope.data[k] && Date.now() - L.scopeAt < 15000) L.scope.data[k].forEach(see);
  return mn <= mx ? { mn, mx } : null;
}
function levelToMiddle(k) {                 /* false = sinal parado ou ainda sem medidas */
  const r = sigRange(k);
  if (!r || !(r.mx > r.mn)) return false;
  const lv = parseNum($("#scLevel").value), w = r.mx - r.mn;
  if (!(lv > r.mn + 0.2 * w && lv < r.mx - 0.2 * w))                  /* ja esta no meio: nao fica mexendo */
    $("#scLevel").value = numText(+((r.mn + r.mx) / 2).toPrecision(3));
  return true;
}
function onTrigChange() {
  const k = +$("#scTrig").value, r = k >= 0 ? sigRange(k) : null, lv = parseNum($("#scLevel").value);
  if (r && r.mx > r.mn && !(lv > r.mn && lv < r.mx)) { L.levelAuto = true; levelToMiddle(k); }
}
function waitReason() {                     /* por que o gatilho ainda nao disparou */
  const k = +$("#scTrig").value;
  if (k < 0 || L.forced || Date.now() - L.armedAt < 2000) return "";
  const r = sigRange(k), lv = parseNum($("#scLevel").value), n = chNames()[k];
  if (!r || !Number.isFinite(lv)) return "";
  if (r.mx === r.mn) return ` ${n} está parado em ${fmtV(r.mn)}`;
  const up = $("#scEdge").value === "subida";
  if (up ? lv <= r.mn || lv > r.mx : lv < r.mn || lv >= r.mx) return ` o nível ${numText(lv)} está fora do sinal: ${n} vai de ${fmtV(r.mn)} a ${fmtV(r.mx)}`;
  return "";
}

/* ------------------------------------------------------- osciloscopio */
async function armScope() {
  L.armedAt = Date.now();
  if (L.levelAuto && +$("#scTrig").value >= 0) levelToMiddle(+$("#scTrig").value);
  const info = L.st.info, trig = +$("#scTrig").value, level = parseNum($("#scLevel").value);
  if (trig >= 0 && !isFinite(level)) { badNum($("#scLevel").value); stopScope(); return; }
  const win = +$("#scWin").value, fine = win < 1;
  L.fineSeen = L.st.fine_refused;
  const r = await api("scope_arm", {
    decim: fine ? 1 : win, fine, trig_ch: trig, level: isFinite(level) ? level : 0,
    edge: $("#scEdge").value, pre: trig >= 0 ? Math.round(info.n * 0.2) : 0,
  });
  if (r.error) { toast(r.error.message); L.running = false; return; }
  L.trigText = trig >= 0 ? `${chNames()[trig]}, ${$("#scEdge").value === "subida" ? "subindo" : "descendo"} por ${numText(level)}` : "";
  L.armedAt = Date.now();
  L.forced = false;
  L.st.armed = true;
}

function stopScope(silent) {
  L.running = false;
  if (L.st && L.st.connected && L.st.armed) api("scope_cancel");
  if (L.st) L.st.armed = false;
  if (!silent) renderLive();
}

/* Continuo = automatico: sem disparo por muito tempo, forca (como um osciloscopio em AUTO).
   Uma captura = espera o gatilho o tempo que for (o botao Forcar disparo continua valendo). */
function autoForce() {
  if (!L.running || !L.st.armed) return;
  const winS = +$("#scWin").value * L.st.info.n * L.st.info.ts;
  const age = Date.now() - L.armedAt, tForce = Math.max(1500, 3000 * winS + 1200);
  const waits = $("#scMode").value === "unico" && +$("#scTrig").value >= 0 && !L.forced;
  if (+$("#scTrig").value >= 0 && !L.forced && !waits && age > tForce) { api("scope_force"); L.forced = true; }
  /* captura perdida na serial (ou comando nao chegou): arma de novo */
  if (age > tForce + 1000 * winS + (waits ? 30000 : 4000)) armScope();
}

async function fetchScope() {
  const d = await api("scope_data");
  if (d.error) return;                          /* tenta de novo na proxima leitura */
  L.seq = d.seq || L.st.scope_seq;
  if (!d.seq) {                                 /* a placa recebeu outro programa */
    if (L.scope) toast("A placa recebeu outro programa: a captura anterior foi descartada.");
    L.scope = null; L.running = false; L.hist = []; L.st.armed = false;
    drawScope();
    return;
  }
  L.scope = d;
  L.scopeAt = Date.now();
  L.scopeTrig = L.trigText || "";
  L.scopeForced = L.forced && d.pre > 0;        /* t = 0 nao e um cruzamento do gatilho */
  drawScope();
  await cmpRun();
  if (L.running && $("#scMode").value === "cont") await armScope();
  else L.running = false;
}

function chStats(arr) {
  let mn = Infinity, mx = -Infinity, sum = 0, sq = 0, n = 0;
  for (const v of arr) { if (!Number.isFinite(v)) continue; mn = Math.min(mn, v); mx = Math.max(mx, v); sum += v; sq += v * v; n++; }
  return n ? { mn, mx, avg: sum / n, rms: Math.sqrt(sq / n), pp: mx - mn } : null;
}

function renderScopeStats() {
  const names = chNames(), t = L.st.tele;
  const nu = L.st.info.nu;
  let h = `<tr><th>Sinal</th><th>Agora</th><th>Média</th><th>Mínimo</th><th>Máximo</th><th>Pico a pico</th><th>RMS</th></tr>`;
  L.st.info.names.forEach((n, k) => {
    const now = t && t.values[k] !== undefined ? fmtV(t.values[k]) : "—";
    const s = L.scope && k < L.scope.ch ? chStats(L.scope.data[k]) : null;
    const sw = k < names.length ? `<span class="sw" style="background:${SERIES[k % 8]}"></span> ` : "";
    h += `<tr><td>${sw}<code>${esc(n)}</code> <span class="hint">${k < nu ? "entrada" : "saída"}</span></td><td>${now}</td>` +
      (s ? `<td>${fmtV(s.avg)}</td><td>${fmtV(s.mn)}</td><td>${fmtV(s.mx)}</td><td>${fmtV(s.pp)}</td><td>${fmtV(s.rms)}</td>`
         : `<td colspan="5" class="hint" style="text-align:center">${k < names.length ? "inicie uma captura" : "fora do osciloscópio (máx. 8 sinais)"}</td>`) + "</tr>";
  });
  $("#scStats").innerHTML = h;
}

function niceStep(range, target) {
  const raw = range / target, p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= raw) return m * p;
  return 10 * p;
}

function scopeGeom() {
  const cv = $("#scope"), d = L.scope;
  const W = cv.clientWidth, H = cv.clientHeight;
  const pad = { l: 64, r: 14, t: 12, b: 30 };
  const vis = d ? d.data.map((a, k) => k).filter(k => !L.hidden[chNames()[k]]) : [];
  let lo = Infinity, hi = -Infinity;
  const see = v => { if (Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } };
  for (const k of vis) { d.data[k].forEach(see); cmpRange(k, see); }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (hi - lo < 1e-9) { lo -= 0.5; hi += 0.5; }
  const m = (hi - lo) * 0.08; lo -= m; hi += m;
  const t0 = d ? -d.pre * d.dt : 0, t1 = d ? (d.n - 1 - d.pre) * d.dt : 1;
  return { cv, W, H, pad, vis, lo, hi, t0, t1,
    x: t => pad.l + (t - t0) / (t1 - t0) * (W - pad.l - pad.r),
    y: v => pad.t + (hi - v) / (hi - lo) * (H - pad.t - pad.b) };
}

function drawScope() {
  const g = scopeGeom(), d = L.scope, cv = g.cv;
  const dpr = L.dpr || window.devicePixelRatio || 1;
  cv.width = g.W * dpr; cv.height = g.H * dpr;
  const c = cv.getContext("2d");
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, g.W, g.H);
  c.font = "12px Segoe UI, sans-serif";
  if (!d) {
    c.fillStyle = "#66707d"; c.textAlign = "center";
    c.fillText("Escolha a janela e o gatilho e clique em Iniciar.", g.W / 2, g.H / 2);
    return;
  }
  /* grade e eixos (recessivos) */
  const ys = niceStep(g.hi - g.lo, 6), xs = niceStep(g.t1 - g.t0, 8);
  c.strokeStyle = "#eef1f4"; c.lineWidth = 1; c.fillStyle = "#66707d";
  c.textAlign = "right"; c.textBaseline = "middle";
  for (let v = Math.ceil(g.lo / ys) * ys; v <= g.hi; v += ys) {
    const y = Math.round(g.y(v)) + 0.5;
    c.beginPath(); c.moveTo(g.pad.l, y); c.lineTo(g.W - g.pad.r, y); c.stroke();
    c.fillText(fmtV(+v.toPrecision(6)), g.pad.l - 8, y);
  }
  c.textAlign = "center"; c.textBaseline = "top";
  for (let t = Math.ceil(g.t0 / xs) * xs; t <= g.t1 + 1e-12; t += xs) {
    const x = Math.round(g.x(t)) + 0.5;
    c.beginPath(); c.moveTo(x, g.pad.t); c.lineTo(x, g.H - g.pad.b); c.stroke();
    c.fillText(fmtT(+t.toPrecision(6)), x, g.H - g.pad.b + 8);
  }
  c.strokeStyle = "#c9d1db";
  c.strokeRect(g.pad.l + 0.5, g.pad.t + 0.5, g.W - g.pad.l - g.pad.r - 1, g.H - g.pad.t - g.pad.b - 1);
  /* gatilho: instante (t = 0) e nivel */
  const trig = +$("#scTrig").value;
  if (d.pre > 0) {
    c.setLineDash([4, 4]); c.strokeStyle = "#8a94a1";
    const x = Math.round(g.x(0)) + 0.5;
    c.beginPath(); c.moveTo(x, g.pad.t); c.lineTo(x, g.H - g.pad.b); c.stroke();
    const lv = parseNum($("#scLevel").value);
    if (trig >= 0 && isFinite(lv) && lv > g.lo && lv < g.hi) {
      const y = Math.round(g.y(lv)) + 0.5;
      c.beginPath(); c.moveTo(g.pad.l, y); c.lineTo(g.W - g.pad.r, y); c.stroke();
      c.fillStyle = "#66707d"; c.textAlign = "left"; c.textBaseline = "bottom";
      c.fillText("gatilho", g.pad.l + 6, y - 2);
    }
    c.setLineDash([]);
  }
  /* sinais */
  c.save();
  c.beginPath(); c.rect(g.pad.l, g.pad.t, g.W - g.pad.l - g.pad.r, g.H - g.pad.t - g.pad.b); c.clip();
  cmpDraw(c, g);                                /* a curva do PLECS, por baixo */
  c.lineWidth = 2; c.lineJoin = "round";
  for (const k of g.vis) {
    c.strokeStyle = SERIES[k % 8];
    c.beginPath();
    let pen = false;                 /* amostra invalida: interrompe a linha */
    d.data[k].forEach((v, i) => {
      if (!Number.isFinite(v)) { pen = false; return; }
      const x = g.x((i - d.pre) * d.dt), y = g.y(v);
      pen ? c.lineTo(x, y) : c.moveTo(x, y);
      pen = true;
    });
    c.stroke();
  }
  c.restore();
  /* cursor */
  if (L.hoverX !== null && g.vis.length) {
    const i = Math.max(0, Math.min(d.n - 1, Math.round((g.t0 + (L.hoverX - g.pad.l) / (g.W - g.pad.l - g.pad.r) * (g.t1 - g.t0)) / d.dt + d.pre)));
    const x = g.x((i - d.pre) * d.dt);
    c.strokeStyle = "#1d2530"; c.lineWidth = 1;
    c.beginPath(); c.moveTo(Math.round(x) + 0.5, g.pad.t); c.lineTo(Math.round(x) + 0.5, g.H - g.pad.b); c.stroke();
    for (const k of g.vis) {
      if (!Number.isFinite(d.data[k][i])) continue;
      c.fillStyle = SERIES[k % 8]; c.strokeStyle = "#fff"; c.lineWidth = 2;
      c.beginPath(); c.arc(x, g.y(d.data[k][i]), 4.5, 0, 7); c.fill(); c.stroke();
    }
    const tip = $("#scTip");
    tip.innerHTML = `<div class="hint">t = ${fmtT((i - d.pre) * d.dt)}</div>` + g.vis.map(k =>
      `<div class="r"><span class="sw" style="background:${SERIES[k % 8]}"></span><b>${esc(chNames()[k])}</b> ${fmtV(d.data[k][i])}${cmpTip(k, i)}</div>`).join("");
    tip.style.display = "block";
    const tw = tip.offsetWidth;
    tip.style.left = (x + 14 + tw > g.W ? x - 14 - tw : x + 14) + "px";
    tip.style.top = (g.pad.t + 6) + "px";
  } else $("#scTip").style.display = "none";
}

const scopeTime = () => new Date(L.scope.at * 1000);

function exportCsv(extra = [], file = "") {       /* extra: colunas a mais (curvas do PLECS) */
  const d = L.scope; if (!d) return;
  const names = d.names;                        /* os da hora da captura, nao os da placa agora */
  let out = ["t_s", ...names, ...extra.map(e => e.name.replace(/[;"\r\n]/g, " "))].join(";") + "\r\n";
  for (let i = 0; i < d.n; i++)
    out += [((i - d.pre) * d.dt).toPrecision(7), ...names.map((n, k) => Number.isFinite(d.data[k][i]) ? d.data[k][i].toPrecision(7) : ""),
      ...extra.map(e => Number.isFinite(e.data[i]) ? e.data[i].toPrecision(9) : "")].join(";").replace(/\./g, ",") + "\r\n";
  /* nome = hora (local) da captura: exportar duas vezes a mesma fica evidente */
  saveBlob(new Blob([out], { type: "text/csv" }), file || `captura_${cmpStamp()}.csv`);
}

function bindLive() {
  $("#btnPorts").onclick = searchPorts;
  $("#portSel").addEventListener("change", () => { L.portPick = $("#portSel").value; L.lost = null; renderLive(); });
  $("#btnConnect").onclick = toggleConnect;
  $("#armBar").addEventListener("click", e => { const a = e.target.dataset.act; if (a) armAction(a); });
  $("#liveStats").addEventListener("click", e => { if (e.target.id === "btnResetMax") api("reset_max").then(() => toast("Máximos zerados")); });
  $("#scRun").onclick = async () => {
    if (L.running) { stopScope(); return; }
    L.running = true; await armScope(); renderLive();
  };
  $("#scForce").onclick = () => { L.forced = true; api("scope_force"); };
  $("#scCsv").onclick = () => exportCsv();
  bindCmp();
  $("#paramTable").addEventListener("click", e => { if (e.target.classList.contains("pset")) applyParam(+e.target.dataset.i); });
  $("#paramTable").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.classList.contains("pin")) applyParam(+e.target.dataset.i); });
  $("#scLevel").addEventListener("input", () => { L.levelAuto = false; });
  $("#scTrig").addEventListener("change", onTrigChange);               /* antes do rearme, abaixo */
  $("#scMid").onclick = () => {
    const k = +$("#scTrig").value;
    if (k < 0) { toast("Escolha um sinal em Gatilho."); return; }
    L.levelAuto = true;
    const lv = $("#scLevel"), old = lv.value; lv.value = "";            /* sempre recalcula */
    if (!levelToMiddle(k)) { lv.value = old; toast(`${chNames()[k]} está parado: arme a placa ou espere o sinal variar.`); return; }
    drawScope();
    if (L.running) armScope();
  };
  /* mudar janela/gatilho com captura em andamento: rearma com os novos ajustes */
  for (const id of ["#scWin", "#scTrig", "#scLevel", "#scEdge"])
    $(id).addEventListener("change", () => { drawScope(); if (L.running) armScope(); });
  $("#scLegend").addEventListener("change", e => {
    const k = +e.target.dataset.ch; L.hidden[chNames()[k]] = !e.target.checked; drawScope();
  });
  const cv = $("#scope");
  cv.addEventListener("mousemove", e => { L.hoverX = e.offsetX; drawScope(); });
  cv.addEventListener("mouseleave", () => { L.hoverX = null; drawScope(); });
  window.addEventListener("resize", () => { if (S.step === 4) drawScope(); });
}

async function enterLive() {
  await refreshPorts();
  renderLive();
  drawScope();
  await cmpProject();
}
