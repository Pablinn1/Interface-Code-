/* Codigo em dia com o modelo do PLECS: avisos, "Atualizar do PLECS" e releitura sozinha (p2m/plecs_sync.py) */
"use strict";

const Y = { busy: false, msg: "", token: 0, key: "" };

const syncOld = () => S.blocks.filter(b => b.sync && b.sync.old);
const syncUnsaved = () => S.blocks.filter(b => b.sync && b.sync.unsaved);
const syncSoon = () => S.blocks.filter(b => b.sync && !b.sync.old && b.sync.soon);
const soonText = b => `o modelo foi salvo ${b.sync.soon} s depois do Build. Se você mudou o circuito nesse intervalo, atualize o código; senão, está tudo certo.`;
const listText = a => a.length > 1 ? `${a.slice(0, -1).join(", ")} e ${a[a.length - 1]}` : a[0] || "";
/* "24 Dec 2026 13:22:37" (como o PLECS escreve) -> "24/12/2026 13:22" */
function buildDate(t) {
  const m = /^(\d+) (\w{3})\w* (\d{4}) (\d+:\d+)/.exec(t || ""), k = m ? "JanFebMarAprMayJunJulAugSepOctNovDec".indexOf(m[2]) / 3 : -1;
  return k >= 0 ? `${m[1].padStart(2, "0")}/${String(k + 1).padStart(2, "0")}/${m[3]} às ${m[4]}` : t || "";
}

/* ------------------------------------------------ conferir */
async function syncCheck() {
  if (!S.blocks.length || !S.board || Y.busy || S.lost) return;
  const token = ++Y.token, asked = [...S.blocks];
  const r = await api("sync", { project: buildProject(), project_path: S.projectPath });
  if (r.error || token !== Y.token || Y.busy) return;
  const reread = [];
  r.blocks.forEach((st, i) => {
    const b = asked[i];
    if (!S.blocks.includes(b)) return;
    if (b.sync && b.sync.stamp && st.stamp && b.sync.stamp !== st.stamp) reread.push(b);
    b.sync = st;
  });
  /* o mesmo .plecs guarda varios blocos: so avisa dos que mudaram mesmo */
  const face = b => JSON.stringify([b.code, b.inputs, b.outputs, b.params, b.ts, b.problems]), changed = [];
  for (const b of reread) {
    const i = S.blocks.indexOf(b), was = face(b);
    await reloadBlock(i, true);
    if (S.blocks[i] && face(S.blocks[i]) !== was) changed.push(b.name);
  }
  if (changed.length) toast(`${listText(changed)} mudou no PLECS: o programa leu de novo.`);
  syncRender();
}
function syncRender(force = false) {
  const key = JSON.stringify([Y.busy, Y.msg, S.blocks.map(b => [b.name, b.sync && [b.sync.old, b.sync.unsaved, b.sync.why, b.sync.when, b.sync.soon]])]);
  if (key === Y.key && !force) return;
  Y.key = key;
  const typing = document.activeElement && document.activeElement.tagName === "INPUT" && $("#blockDetail").contains(document.activeElement);
  if (!typing) renderBlocks();
  const old = syncOld(), uns = syncUnsaved();
  $("#syncBox").innerHTML = syncMsg() +
    (old.length ? msgBox("warn", `<b>${esc(listText(old.map(b => b.name)))} pode estar com o código antigo:</b> ${esc(old[0].sync.why)}. ` +
      `Se você gravar agora, a placa recebe o circuito de antes.<div class="row" style="margin-top:8px"><button class="primary" data-sync="all"${Y.busy ? " disabled" : ""}>` +
      `${Y.busy ? "Gerando no PLECS…" : "Atualizar do PLECS"}</button></div>`) : "") +
    (uns.length ? msgBox("warn", `<b>${esc(listText(uns.map(b => b.name)))} tem mudanças não salvas no PLECS.</b> A placa recebe o que está no arquivo: ` +
      "salve o modelo no PLECS (Ctrl+S) antes de gravar.") : "") +
    syncSoon().map(b => `<p class="hint">${esc(b.name)}: ${esc(soonText(b))}</p>`).join("");
}
const syncMsg = () => Y.msg;

/* ------------------------------------------------ pedacos do passo 1 (chamados por app.js) */
function syncChip(b) {
  return !b.sync ? "" : b.sync.old ? `<span class="chip warn">código antigo?</span>` : b.sync.unsaved ? `<span class="chip warn">não salvo no PLECS</span>` : "";
}
function syncButton(b) {
  return b.kind !== "coder" ? "" : `<button data-sync="one"${b.sync && b.sync.old ? ' class="primary"' : ""}${Y.busy ? " disabled" : ""} ` +
    `title="O PLECS faz o Build deste subsistema, do jeito que o modelo está na tela dele">${Y.busy ? "Gerando no PLECS…" : "Atualizar do PLECS"}</button>`;
}
function syncDetail(b) {
  if (!b.sync) return "";
  return (b.kind === "coder" ? syncMsg() : "") +
    (b.sync.old ? msgBox("warn", `<b>O código pode estar antigo:</b> ${esc(b.sync.why)}. Clique em <b>Atualizar do PLECS</b>.`) : "") +
    (b.sync.unsaved ? msgBox("warn", "<b>O C-Script que está no PLECS é diferente do arquivo.</b> Salve o modelo no PLECS (Ctrl+S): o programa lê sozinho.") : "") +
    (b.sync.when ? `<p class="hint">Código gerado pelo PLECS em ${esc(buildDate(b.sync.when))}${b.sync.soon && !b.sync.old ? "; " + esc(soonText(b)) : "."}</p>` : "");
}

/* ------------------------------------------------ gerar de novo */
async function syncBuild(names) {
  if (Y.busy || !names.length) return;
  Y.busy = true; Y.msg = ""; Y.token++; syncRender();
  const slow = setTimeout(() => {
    Y.msg = msgBox("warn", "<b>O PLECS ainda não terminou.</b> Se o Build costuma ser rápido, veja se o PLECS está com uma janela aberta esperando uma resposta sua.");
    syncRender();
  }, 8000);
  const r = await api("plecs_build", { project: buildProject(), project_path: S.projectPath, names });
  clearTimeout(slow);
  Y.busy = false;
  Y.msg = r.error ? msgBox("err", esc(r.error.message), r.error.details) : "";
  for (const n of names) {                              /* mesmo com erro: um deles pode ter dado certo */
    const i = S.blocks.findIndex(b => b.name === n);
    if (i >= 0) { await reloadBlock(i, true); S.blocks[i].sync = null; }
  }
  await syncCheck();
  syncRender(true);
  if (!r.error) toast(r.done.map(d => `${d.name}: código gerado de novo em ${fmt(Math.max(0.1, +d.seconds.toFixed(1)))} s${d.changed ? "" : ", igual ao de antes"}`).join(" · "));
}

/* antes de gravar: nao deixa passar codigo velho sem a pessoa saber */
async function syncBeforeFlash() {
  await syncCheck();
  const old = syncOld(), uns = syncUnsaved();
  if (!old.length && !uns.length) return true;
  return confirm((old.length ? `${listText(old.map(b => b.name))} pode estar com o código antigo: ${old[0].sync.why}.\n` +
    "Para corrigir, cancele e clique em “Atualizar do PLECS”.\n\n" : "") +
    (uns.length ? `${listText(uns.map(b => b.name))} tem mudanças não salvas no PLECS.\nPara corrigir, cancele e salve o modelo lá (Ctrl+S).\n\n` : "") +
    "Gravar assim mesmo?");
}

function bindSync() {
  document.addEventListener("click", e => {
    const a = e.target.dataset && e.target.dataset.sync;
    if (a === "all") syncBuild(syncOld().map(b => b.name));
    if (a === "one") syncBuild([S.blocks[S.sel].name]);
  });
  window.addEventListener("focus", () => { if (S.step !== 4) syncCheck(); });       /* voltou do PLECS */
}
