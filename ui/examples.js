/* "Novo": projeto vazio ou um exemplo pronto; e o guia (README da pasta do projeto) ao lado */
"use strict";

const G = { path: null, text: "", example: false, open: false };

/* ------------------------------------------------ novo projeto */
async function openNew() {
  if (S.dirty && !confirm("Descartar as alterações não salvas?")) return;
  const r = await api("examples"), dlg = $("#newDlg");
  $("#newList").innerHTML = `<div class="ex"><h3>Projeto vazio</h3><p>Para ligar os seus próprios blocos.</p><div class="row"><button data-new="">Começar vazio</button></div></div>` +
    (r.error ? msgBox("err", esc(r.error.message), r.error.details) : r.examples.map(e =>
      `<div class="ex"><h3>${esc(e.title)}</h3><p>${esc(e.text)}</p><p class="hint"><b>Precisa de:</b> ${esc(e.needs)}.</p><div class="row">` +
      (e.copy ? `<button class="primary" data-open="${esc(e.copy)}">Continuar a minha cópia</button><button data-new="${esc(e.id)}">Cópia nova</button>`
        : `<button class="primary" data-new="${esc(e.id)}">Começar por este</button>`) + `</div></div>`).join(""));
  if (!dlg.open) dlg.showModal();
}
async function pickNew(e) {
  const b = e.target.closest("button");
  if (e.target === $("#newDlg") || (b && b.id === "newClose")) { $("#newDlg").close(); return; }   /* clicou fora */
  if (!b) return;
  if (b.dataset.open !== undefined) { $("#newDlg").close(); await openProject(b.dataset.open); showGuide(true); return; }
  if (b.dataset.new === undefined) return;
  if (b.dataset.new === "") { $("#newDlg").close(); emptyProject(); return; }
  b.disabled = true;
  const r = await api("example_copy", { id: b.dataset.new });
  $("#newDlg").close();
  if (r.error) { toast(r.error.message); return; }
  await openProject(r.path);
  toast("Exemplo aberto numa cópia sua: pode mudar à vontade.");
  showGuide(true);
}
function emptyProject() { resetAll(); loadGuide(); renderBlocks(); renderWiring(); renderValidation(); go(1); }

/* ------------------------------------------------ guia */
async function loadGuide() {
  const path = S.projectPath;
  const r = path ? await api("guide", { path }) : { text: "" };
  if (path !== S.projectPath) return;
  Object.assign(G, { path, text: r.error ? "" : r.text, example: !!r.example });
  if (!G.text) G.open = false;
  renderGuide();
}
function showGuide(on) { G.open = on && !!G.text; renderGuide(); }
function renderGuide() {
  $("#btnGuide").style.display = G.text ? "" : "none";
  $("#btnGuide").setAttribute("aria-expanded", G.open);
  const was = $("#guide").style.display;
  $("#guide").style.display = G.open ? "" : "none";
  if (G.open) {
    $("#guideNote").innerHTML = (G.example ? "Esta é uma <b>cópia sua</b> do exemplo: pode mudar à vontade. " : "") +
      `<div class="row"><button data-guide="plecs">Abrir o modelo no PLECS</button><button data-guide="folder">Abrir a pasta</button></div>`;
    $("#guideText").innerHTML = mdHtml(G.text);
  }
  if (was !== $("#guide").style.display && S.step === 4) drawScope();         /* a largura do grafico mudou */
}
async function openModel(path = "") {
  const r = await api("open_model", { project: buildProject(), project_path: S.projectPath, path });
  toast(r.error ? r.error.message : "Abrindo no PLECS…");
}

/* ------------------------------------------------ markdown (so o que os guias usam); o texto e sempre escapado */
function mdInline(t) {
  const codes = [];
  return esc(t).replace(/`([^`]+)`/g, (_, c) => `\u0001${codes.push(c) - 1}\u0002`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, a, u) => /^https?:\/\//.test(u) ? `<a href="${u}" target="_blank" rel="noopener">${a}</a>` : a)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<i>$2</i>")
    .replace(/\u0001(\d+)\u0002/g, (_, i) => `<code>${codes[i]}</code>`);
}
function mdHtml(text) {
  const lines = String(text).replace(/\r/g, "").split("\n");
  const item = /^(\s*)([-*]|\d+\.)\s+(.*)$/, cells = l => l.trim().replace(/^\||\|$/g, "").split("|").map(c => mdInline(c.trim()));
  let h = "", i = 0;
  while (i < lines.length) {
    const l = lines[i], head = /^(#{1,6})\s+(.*)$/.exec(l), li = item.exec(l);
    if (!l.trim()) { i++; continue; }
    if (/^\s*```/.test(l)) {
      const code = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i++; h += `<pre>${esc(code.join("\n"))}</pre>`;
    } else if (head) { h += `<h${Math.min(6, head[1].length + 1)}>${mdInline(head[2])}</h${Math.min(6, head[1].length + 1)}>`; i++; }
    else if (/^\s*\|/.test(l) && /^\s*\|[\s:|-]+\|?\s*$/.test(lines[i + 1] || "")) {
      h += `<table><tr>${cells(l).map(c => `<th>${c}</th>`).join("")}</tr>`;
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) h += `<tr>${cells(lines[i]).map(c => `<td>${c}</td>`).join("")}</tr>`;
      h += "</table>";
    } else if (/^\s*>/.test(l)) {
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      h += `<blockquote>${mdHtml(q.join("\n"))}</blockquote>`;
    } else if (li) {
      const pad = li[1].length, ord = /\d/.test(li[2]);
      h += ord ? `<ol start="${parseInt(li[2])}">` : "<ul>";
      while (i < lines.length) {
        const m = item.exec(lines[i]);
        if (!m || m[1].length !== pad || /\d/.test(m[2]) !== ord) break;
        const body = [m[3]], inner = pad + m[2].length + 1; i++;
        /* o que vem recuado, ou logo abaixo sem linha em branco, continua o item */
        while (i < lines.length && (!lines[i].trim() || /^\s*/.exec(lines[i])[0].length >= inner)) {
          if (!lines[i].trim() && !(lines[i + 1] && /^\s*/.exec(lines[i + 1])[0].length >= inner)) break;
          body.push(lines[i++].slice(inner));
        }
        const one = body.every(x => x.trim() && !item.test(x) && !/^\s*[|>]/.test(x));
        h += `<li>${one ? mdInline(body.join(" ")) : mdHtml(body.join("\n"))}</li>`;
        while (i < lines.length && !lines[i].trim() && item.test(lines[i + 1] || "") && item.exec(lines[i + 1])[1].length === pad) i++;
      }
      h += ord ? "</ol>" : "</ul>";
    } else {
      const p = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(\||>|```)|^#{1,6}\s/.test(lines[i]) && !(p.length && item.test(lines[i]))) p.push(lines[i++].trim());
      if (!p.length) p.push(lines[i++]);                 /* tabela sem a linha de tracos, por exemplo */
      h += `<p>${mdInline(p.join(" "))}</p>`;
    }
  }
  return h;
}

function bindExamples() {
  $("#btnNew").onclick = openNew;
  $("#newDlg").addEventListener("click", pickNew);
  $("#btnGuide").onclick = () => showGuide(!G.open);
  $("#guideClose").onclick = () => showGuide(false);
  $("#guide").addEventListener("click", e => {
    const a = e.target.dataset.guide;
    if (a === "plecs") openModel();
    if (a === "folder") api("project_folder", { path: S.projectPath }).then(r => r.error && toast(r.error.message));
  });
  document.addEventListener("click", e => { if (e.target.id === "linkExamples") openNew(); });
}
