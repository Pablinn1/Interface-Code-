"""Relatório de um teste: uma pasta com tudo o que é preciso para mostrar e para repetir.

  relatorio.pdf / relatorio.html   data, condições, ligações, parâmetros, gráfico e diferenças para o PLECS
  grafico.png                      a figura, com legenda
  dados.csv                        as amostras da placa (e as da simulação, se houver)
  projeto/                         cópia do projeto, dos modelos do PLECS e do código gerado
"""
from __future__ import annotations

import base64
import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .edition import NAME
from .generator import ConfigError, Plan, project_path
from .service import plan_summary

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]   # as da tela
KINDS = {"cscript": "C-Script", "coder": "PLECS Coder"}
SECTIONS = {"Declarations": "Declarações", "StartFcn": "Start", "OutputFcn": "Output", "UpdateFcn": "Update",
            "TerminateFcn": "Terminate"}

CSS = """
@page { size: A4; margin: 16mm 15mm 18mm; }
* { box-sizing: border-box; }
body { font: 10.5pt/1.5 "Segoe UI", Arial, sans-serif; color: #1d2530; max-width: 180mm; margin: 0 auto; padding: 10mm 0; }
@media print { body { padding: 0; } }
h1 { font-size: 19pt; margin: 0 0 2pt; line-height: 1.25; }
h2 { font-size: 13pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #d5dbe3; break-after: avoid; }
h3 { font-size: 11pt; margin: 12pt 0 4pt; break-after: avoid; }
p { margin: 4pt 0 7pt; }
.sub { color: #5b6673; margin: 0 0 10pt; }
.key { background: #eef4fc; border-left: 4px solid #1565c0; padding: 8pt 11pt; margin: 10pt 0; break-inside: avoid; }
.warn { background: #fff3df; border-left: 4px solid #c77700; padding: 8pt 11pt; margin: 10pt 0; break-inside: avoid; }
table { width: 100%; border-collapse: collapse; margin: 5pt 0 9pt; font-size: 9.5pt; }
th { text-align: left; color: #5b6673; font-weight: 600; border-bottom: 1.5px solid #b9c3cf; padding: 4pt 7pt 4pt 0; }
td { border-bottom: 1px solid #e3e8ee; padding: 4pt 7pt 4pt 0; vertical-align: top; }
tr { break-inside: avoid; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
code { font-family: Consolas, monospace; font-size: .93em; background: #eef1f5; padding: 0 3px; border-radius: 3px; }
figure { margin: 8pt 0; break-inside: avoid; }
figure img { width: 100%; display: block; }
figcaption { color: #5b6673; font-size: 9pt; margin-top: 4pt; }
.sw { display: inline-block; width: 20px; height: 9px; vertical-align: 0; margin-right: 6px; border-top: 0; position: relative; }
.sw i { position: absolute; left: 0; right: 0; top: 3px; height: 2.5px; background: currentColor; }
.sw.p::before { content: ""; position: absolute; inset: 0; background: currentColor; opacity: .3; }
pre { font: 8pt/1.4 Consolas, monospace; background: #f4f6f8; border: 1px solid #e3e8ee; padding: 6pt 8pt; white-space: pre-wrap; overflow-wrap: anywhere; margin: 3pt 0 8pt; }
.s { white-space: nowrap; }
.sec { font-weight: 600; margin-bottom: 0; break-after: avoid; }
.annex { break-before: page; }
footer { margin-top: 16pt; color: #5b6673; font-size: 8.5pt; border-top: 1px solid #d5dbe3; padding-top: 5pt; }
"""

e = lambda s: html.escape(str(s if s is not None else ""))


def num(v, digits: int = 5) -> str:
    """Número como se escreve aqui: vírgula, sem notação científica enquanto der para ler."""
    if v is None or not math.isfinite(v):
        return "—"
    if v == 0:
        return "0"
    a = abs(v)
    if a < 1e-7 or a >= 1e7:
        m, x = f"{v:.{digits - 1}e}".split("e")
        return f"{m.rstrip('0').rstrip('.')}e{int(x)}".replace(".", ",")
    s = f"{v:.{max(0, digits - 1 - math.floor(math.log10(a)))}f}"
    return (s.rstrip("0").rstrip(".") if "." in s else s).replace(".", ",")


def tim(s: float) -> str:
    a = abs(s)
    return "0" if a == 0 else f"{num(s * 1e6)} µs" if a < 9.995e-4 else f"{num(s * 1e3)} ms" if a < 0.9995 else f"{num(s)} s"


def pct(row: dict) -> str:
    if not row.get("span"):
        return "—"
    p = row["max"] / row["span"] * 100
    return "menos de 0,01 %" if p < 0.01 else f"{num(p, 2)} %"


def version(root: Path) -> str:
    """Commit do programa que fez o teste, se ele veio do GitHub."""
    try:
        head = (root / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            f = root / ".git" / head[5:]
            head = f.read_text().strip() if f.is_file() else next(
                ln.split()[0] for ln in (root / ".git" / "packed-refs").read_text().splitlines() if ln.endswith(head[5:]))
        return head[:7] if re.fullmatch(r"[0-9a-f]{40}", head) else ""
    except (OSError, StopIteration):
        return ""


# --------------------------------------------------------------- texto

def _table(head: list, rows: list, right: tuple = ()) -> str:
    """Tabela; as células já vêm em HTML. right: colunas de números."""
    cell = lambda t, k, v: f"<{t}{' class=n' if k in right else ''}>{v}</{t}>"
    return "<table><tr>" + "".join(cell("th", k, h) for k, h in enumerate(head)) + "</tr>" + "".join(
        "<tr>" + "".join(cell("td", k, v) for k, v in enumerate(r)) + "</tr>" for r in rows) + "</table>"


def _swatch(ch: int, both: bool) -> str:
    return f'<span class="sw{" p" if both else ""}" style="color:{SERIES[ch % 8]}"><i></i></span>'


def headline(cmp: dict, names: list) -> str:
    """O resultado numa frase: o sinal que mais se afastou, em relação ao quanto ele varia."""
    rows = [r for r in cmp["rows"] if r["curve"] is not None]
    if not rows:
        return "Nenhum sinal da captura foi ligado a uma curva do PLECS."
    w = max(rows, key=lambda r: (r["max"] / r["span"] if r["span"] else 0, r["max"]))
    what = (f"A maior diferença entre a placa e o PLECS foi de <b>{num(w['max'], 2)}</b> em <code>{e(names[w['ch']])}</code>"
            if len(rows) > 1 else f"<code>{e(names[w['ch']])}</code> se afastou do PLECS no máximo <b>{num(w['max'], 2)}</b>")
    return what + (f", {pct(w)} do quanto o sinal variou" if w["span"] else "") + \
        f". Foram comparadas {w['used']} amostras" + (f" de {len(rows)} sinais" if len(rows) > 1 else "") + "."


def build_html(d: dict) -> str:
    """Monta o relatório. `d`: ver save_report."""
    cap, info, tele, plan, cmp = d["cap"], d["info"], d["tele"] or {}, d["plan"], d["cmp"]
    names, s, sim = cap["names"], plan_summary(plan), d["simulator"]
    when = time.strftime("%d/%m/%Y às %H:%M:%S", time.localtime(cap["at"]))
    o = [f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>{e(d['title'])}</title><style>{CSS}</style></head><body>",
         f"<h1>{e(d['title'])}</h1><p class='sub'>Captura de {when}" + (f" · {e(d['author'])}" if d["author"] else "") + "</p>"]
    if sim:
        o.append("<div class='warn'><b>Dados do simulador, não de uma placa.</b> Os sinais foram inventados pelo programa para "
                 "testar a tela.</div>")
    if cmp:
        o.append(f"<div class='key'>{headline(cmp, names)}</div>")
    for w in d["warnings"]:
        o.append(f"<div class='warn'>{e(w)}</div>")
    if d["notes"]:
        o.append("<h2>Observações</h2>" + "".join(f"<p>{e(p)}</p>" for p in re.split(r"\n\s*\n|\n", d["notes"].strip()) if p.strip()))

    o.append("<h2>Resultado</h2><figure>" + f"<img alt='Gráfico da captura' src='data:image/png;base64,{d['chart']}'>" +
             "<figcaption>" + ("Linha fina: placa. Faixa clara da mesma cor: PLECS. " if cmp else "Sinais medidos na placa. ") +
             (f"O zero do tempo é o disparo do gatilho em {e(d['trigger'])}." if d["trigger"] else "Captura sem gatilho.") + "</figcaption></figure>")
    shown = [k for k in range(cap["ch"]) if names[k] not in d["hidden"]]
    if cmp:
        o.append(_table(["Sinal da placa", "Curva do PLECS", "Maior diferença", "em", "Típica (RMS)", "Maior, em % da variação"], [
            [f"<span class='s'>{_swatch(r['ch'], r['curve'] is not None)}<code>{e(names[r['ch']])}</code></span>"] + (
                ["<i>só na placa</i>", "", "", "", ""] if r["curve"] is None else
                [e(cmp["curves"][r["curve"]]) + (" <i>(par escolhido à mão)</i>" if r["fixed"] else ""), num(r["max"], 2),
                 tim(r["at"]) if r["max"] else "—", num(r["rms"], 2), pct(r)])
            for r in cmp["rows"]], (2, 3, 4, 5)))
        o.append("<p class='sub'>As diferenças estão na unidade de cada sinal.</p>")
    stats = []
    for k in range(cap["ch"]):
        v = [x for x in cap["data"][k] if math.isfinite(x)]
        if v:
            stats.append([f"<span class='s'>{_swatch(k, False)}<code>{e(names[k])}</code></span>" + ("" if k in shown else " <i>(fora do gráfico)</i>"),
                          num(sum(v) / len(v)), num(min(v)), num(max(v)), num(max(v) - min(v))])
    o.append("<h3>Sinais medidos</h3>" + _table(["Sinal", "Média", "Mínimo", "Máximo", "Pico a pico"], stats, (1, 2, 3, 4)))

    if cmp:
        hand = "" if cmp["auto"] else " (escolhido à mão)"
        o.append("<h2>Como foi comparado</h2>" + _table(["Item", "Valor"], [
            ["Curva", e(cmp["source"])], ["Simulação", f"de {tim(cmp['start'])} a {tim(cmp['end'])}"],
            ["Instante do t = 0 da captura", f"{num(cmp['offset'] * 1e3, 7)} ms da simulação{hand}"]]) +
            "".join(f"<p>{e(n)}</p>" for n in cmp["notes"]) +
            "<p>O instante zero da placa não tem relação com o da simulação: a captura foi deslizada sobre a curva até onde a "
            f"diferença é menor, de {e(cmp['unit'])} em {e(cmp['unit'])}, com o mesmo deslocamento para todos os sinais. Um atraso "
            "igual em todos eles não apareceria aqui; um sinal atrasado em relação aos outros, sim.</p>")

    b = plan.board
    fine = cap["dt"] < plan.ts * 0.999
    cond = [["Placa", e("Simulador (sem placa)" if sim else f"{b['name']} ({b.get('mcu', '')}, {b['sysclk_mhz']} MHz)")],
            ["Período da tarefa", f"{tim(plan.ts)} ({num(1 / plan.ts / 1e3)} kHz)"],
            ["Blocos, na ordem em que rodam", e(" → ".join(s["order"]))]]
    cond += [[f"Pontos por período de {e(x['name'])}", str(x["points"])] for x in s["blocks"] if x["points"] > 1]
    if tele and not sim:
        cond += [["Cálculo dos blocos", f"{num(tele['calc'], 4)} µs (máximo {num(tele['calc_max'], 4)} µs)"],
                 ["Ocupação máxima do período", f"{num(tele['occ'], 4)} %"], ["Estouros de tempo", str(tele["overruns"])]]
    cond += [["Captura", f"{cap['n']} amostras, uma a cada {tim(cap['dt'])}" + (" (dentro do período)" if fine else "")]]
    o.append("<h2>Condições do teste</h2>" + _table(["Item", "Valor"], cond))
    pin = lambda p: f"<b>{e(d['pins'].get(p) or p)}</b>" + (f" ({e(p)})" if d["pins"].get(p) else "")     # D7 (PA8)
    o.append("<h2>Ligações</h2>" + _table(["De", "Para", "Como"], [
        [f"<code>{e(r['src'])}</code>", f"<code>{e(r['sig'])}</code>", e(r["desc"])] if r["dir"] == "link" else
        [f"pino {pin(r['pin'])}", f"<code>{e(r['sig'])}</code>", e(r["desc"])] if r["dir"] == "in" else
        [f"<code>{e(r['sig'])}</code>", f"pino {pin(r['pin'])}", e(r["desc"])] for r in s["rows"]]))
    if d["params"]:
        o.append("<h2>Parâmetros</h2>" + _table(["Parâmetro", "Na placa, na hora da captura", "No projeto"], [
            [f"<code>{e(p['name'])}</code>", ("<b>%s</b>" if p["live"] else "%s") % num(p["value"], 6), num(p["flash"], 6)] for p in d["params"]], (1, 2)) +
            ("<p>Em negrito, os diferentes do projeto: mudados pelo painel, por exemplo.</p>" if any(p["live"] for p in d["params"]) else ""))
    o.append("<h2>Arquivos</h2>" + _table(["Bloco", "Tipo", "De onde veio", "Código"], [
        [f"<b>{e(x['name'])}</b>", KINDS[x["kind"]], f"<code>{e(x['file'])}</code>", e(x["code"])] for x in d["sources"]]) +
        "<p>A pasta <code>projeto</code>, ao lado deste relatório, tem o projeto, os modelos do PLECS e o código gerado, como "
        "estavam ao salvar. As amostras estão em <code>dados.csv</code>.</p>")
    cs = [x for x in d["sources"] if x["text"]]
    if cs:
        o.append("<h2 class='annex'>Anexo: código dos C-Scripts</h2>")
        for x in cs:
            o.append(f"<h3>{e(x['name'])}</h3>" + "".join(f"<p class='sec'>{SECTIONS.get(k, k)}</p><pre>{e(v.strip())}</pre>" for k, v in x["text"].items()))
    v = f", versão {e(d['version'])}" if d["version"] else ""
    o.append(f"<footer>Gerado pelo {NAME}{v}, em {time.strftime('%d/%m/%Y às %H:%M')}. "
             "Programa desenvolvido por Yan Pablo.</footer></body></html>")
    return "\n".join(o)


# --------------------------------------------------------------- arquivos

def _csv(cap: dict, cmp: dict | None) -> str:
    """O mesmo formato do botão Exportar CSV: ponto e vírgula, vírgula decimal."""
    ref = [r for r in cmp["rows"] if r["curve"] is not None] if cmp else []
    clean = lambda t: re.sub(r'[;"\r\n]', " ", t)
    fix = lambda v, n: "" if v is None or not math.isfinite(v) else f"{v:.{n}g}".replace(".", ",")
    out = [";".join(["t_s", *map(clean, cap["names"]), *(clean("PLECS " + cmp["curves"][r["curve"]]) for r in ref)])]
    for i in range(cap["n"]):
        out.append(";".join([fix((i - cap["pre"]) * cap["dt"], 9), *(fix(a[i], 8) for a in cap["data"]), *(fix(r["ref"][i], 10) for r in ref)]))
    return "\r\n".join(out) + "\r\n"


def pack_project(proj: dict, pdir: Path, dst: Path) -> Path:
    """Copia o projeto, os modelos e o código gerado para `dst`, com caminhos relativos."""
    dst.mkdir(parents=True)
    out, seen = json.loads(json.dumps(proj)), {}

    def bring(src: Path) -> str:
        src = src.resolve()
        if src not in seen:
            name, k = src.name, 1
            while name in seen.values():                 # dois modelos de mesmo nome, em pastas diferentes
                k += 1
                name = f"{src.stem.removesuffix('_codegen')}_{k}" + ("_codegen" if src.name.endswith("_codegen") else src.suffix)
            seen[src] = name
            if src.is_dir():
                shutil.copytree(src, dst / name, ignore=shutil.ignore_patterns("build_*"))
            else:
                shutil.copy2(src, dst / name)
        return seen[src]

    for b in out["blocos"]:
        if b.get("modelo"):
            b["modelo"] = bring(project_path(pdir, b["modelo"]))
        if b.get("pasta"):
            folder = project_path(pdir, b["pasta"])
            model = folder.with_name(folder.name.removesuffix("_codegen") + ".plecs")
            if model.is_file():
                bring(model)
            b["pasta"] = bring(folder)
    out.pop("saida", None)
    f = dst / "projeto.json"
    f.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return f


def find_browser() -> str | None:
    edge = [Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe"
            for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    return next((str(p) for p in edge if p.is_file()), None) or shutil.which("msedge") or shutil.which("chrome")


def to_pdf(src: Path, dst: Path) -> bool:
    """O Edge que já vem no Windows imprime a página em PDF, sem abrir janela. False: não deu; fica só o HTML."""
    exe = find_browser()
    if not exe:
        return False
    with tempfile.TemporaryDirectory(prefix="plecs2mcu_", ignore_cleanup_errors=True) as tmp:
        try:
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp}", "--no-pdf-header-footer",
                            f"--print-to-pdf={dst}", src.resolve().as_uri()], capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            return False
    return dst.is_file() and dst.stat().st_size > 1000


def save_report(d: dict, proj: dict, pdir: Path) -> dict:
    """Cria a pasta do teste em <projeto>/relatorios. Devolve os caminhos.

    d: title, author, notes, cap, info, tele, plan, cmp (ou None), params [{name, value, flash, live}], hidden, trigger,
    chart e figure (PNG em base64), pins {pino: nome no conector}, sources [{name, kind, file, code, text}], warnings, version, simulator.
    """
    plan: Plan = d["plan"]
    slug = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', " ", d["title"]).strip(" .")[:50].strip(" .") or "teste"
    base = pdir / "relatorios" / f"{time.strftime('%Y-%m-%d %Hh%Mm%S', time.localtime(d['cap']['at']))} {slug}"
    folder, k = base, 1
    while folder.exists():
        k += 1
        folder = base.with_name(f"{base.name} ({k})")
    try:
        png = {n: base64.b64decode(d[n], validate=True) for n in ("chart", "figure")}
        if any(not v.startswith(b"\x89PNG") for v in png.values()):
            raise ValueError
    except (ValueError, KeyError):
        raise ConfigError("O gráfico não chegou inteiro. Tente salvar de novo.")
    try:
        folder.mkdir(parents=True)
        page = folder / "relatorio.html"
        page.write_text(build_html(d), encoding="utf-8")
        (folder / "grafico.png").write_bytes(png["figure"])
        (folder / "dados.csv").write_bytes(_csv(d["cap"], d["cmp"]).encode("utf-8-sig"))
        pack_project(proj, pdir, folder / "projeto")
    except (OSError, shutil.Error) as x:
        raise ConfigError(f"Não consegui salvar o relatório em {folder}.\n\nDetalhes tecnicos:\n{x}")
    pdf = folder / "relatorio.pdf"
    ok = to_pdf(page, pdf)
    return dict(folder=str(folder), html=str(page), pdf=str(pdf) if ok else None, label=plan.label)
