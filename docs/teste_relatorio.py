"""Teste do relatório do teste (p2m/report.py), sem placa nem PLECS. Uso: python docs/teste_relatorio.py [pdf]"""
import base64
import json
import re
import shutil
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import p2m.report as report  # noqa: E402
from p2m.generator import ConfigError, make_plan  # noqa: E402
from p2m.plecs_cmp import Ref, compare, read_csv  # noqa: E402
from p2m.report import build_html, num, pack_project, save_report, tim  # noqa: E402

OK = []
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 60).decode()


def check(name, cond):
    OK.append(bool(cond))
    if not cond:
        print("ERRO:", name)


def fails(f, *a):
    try:
        f(*a)
    except ConfigError:
        return True
    return False


class Tags(HTMLParser):
    """Confere se toda marca aberta fecha na ordem certa."""

    def __init__(self, text):
        super().__init__()
        self.open, self.bad = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag not in ("meta", "img", "br"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.bad.append(tag)


check("numeros", [num(x) for x in (0, 0.012, 5, 1234.5, 3.3e-6, 4.8e-9, 2.5e8, None, float("nan"), -0.5)] ==
      ["0", "0,012", "5", "1234,5", "0,0000033", "4,8e-9", "2,5e8", "—", "—", "-0,5"])
check("tempos", [tim(x) for x in (0, 40e-6, 0.0225, 1.5, -0.025)] == ["0", "40 µs", "22,5 ms", "1,5 s", "-25 ms"])

with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "meu projeto"
    shutil.copytree(ROOT / "Simple Tests" / "BUCK_PI", pdir)
    proj = json.loads((pdir / "Bancada3_PI_Buck.json").read_text(encoding="utf-8"))
    plan = make_plan(proj, pdir)
    names = ["CTRL.y0.0", "PLANTA.vo", "<x>"]
    n, ts = 100, plan.ts
    sig = [[0.4 + 0.001 * (k % 40) for k in range(n)], [5 - (k > 50) * 1.7 for k in range(n)], [1.0] * n]
    cap = dict(seq=1, n=n, ch=3, dt=ts, pre=20, data=sig, names=names, model=plan.label, at=time.time(), params=[], tele={})
    t = [k * ts for k in range(-30, 200)]
    val = lambda c, k: sig[c][min(max(k, 0), n - 1)]
    ref = Ref(["Duty", "vo", "um"], [x + 30 * ts for x in t], [[val(c, k) + 0.002 * (c == 1) for k in range(-30, 200)] for c in range(3)],
              source="Modelo · Scope", sigs=["d", "vo", "um"])
    cmp = compare(cap, ref, ts)
    d = dict(title='Teste <b>1</b> / "a": *?', author="A & B", notes="linha 1\n<script>x</script>", cap=cap, info={}, plan=plan, cmp=cmp,
             tele=dict(calc=4.3, calc_max=4.7, occ=16.5, overruns=0), hidden=["<x>"], trigger="CTRL.y0.0, subindo por 0,42", chart=PNG, figure=PNG,
             params=[dict(name="CTRL.Kp", value=0.012, flash=0.01, live=True)], pins={"PA8": "D7"}, warnings=["cuidado"], version="abc1234",
             simulator=False, sources=[dict(name="CTRL", kind="cscript", file="m.plecs", code="resumo 1", text={"OutputFcn": "if (a < b) x = 1;"})])
    page = build_html(d)
    tags = Tags(page)
    check("html bem formado", not tags.bad and not tags.open)
    check("textos escapados", "<script>" not in page and "&lt;script&gt;" in page and "<x>" not in page and "a &lt; b" in page)
    check("o que importa esta la", all(x in page for x in ("0,002", "<b>D7</b> (PA8)", "<b>0,012</b>", "Nucleo-F401RE", "subindo por 0,42",
                                                          "abc1234", "cuidado", "16,5 %", "A &amp; B")))
    check("simulador avisa", "não de uma placa" in build_html(dict(d, simulator=True)) and "não de uma placa" not in page)
    alone = build_html(dict(d, cmp=None))
    check("sem PLECS", "Como foi comparado" not in alone and "Sinais medidos" in alone and not Tags(alone).bad)

    pdf = report.to_pdf
    report.to_pdf = pdf if "pdf" in sys.argv else lambda a, b: False
    r = save_report(d, proj, pdir)
    f = Path(r["folder"])
    check("pasta do teste", f.parent == pdir / "relatorios" and {p.name for p in f.iterdir()} >= {"relatorio.html", "grafico.png", "dados.csv", "projeto"})
    check("nome da pasta sem simbolos", not re.search(r'[<>:"/\\|?*]', f.name) and "Teste" in f.name)
    check("pdf", (r["pdf"] is not None and Path(r["pdf"]).read_bytes()[:4] == b"%PDF") if "pdf" in sys.argv else r["pdf"] is None)
    again = Path(save_report(d, proj, pdir)["folder"])
    check("salvar duas vezes nao sobrescreve", again != f and again.is_dir())
    back = read_csv((f / "dados.csv").read_text(encoding="utf-8-sig"))
    check("os dados voltam iguais", abs(back.t[0] + 20 * ts) < 1e-12 and max(abs(a - b) for a, b in zip(back.v[1], sig[1])) < 1e-6 and len(back.v) == 6)
    copy = json.loads((f / "projeto" / "projeto.json").read_text(encoding="utf-8"))
    check("a copia do projeto funciona sozinha", make_plan(copy, f / "projeto").label == plan.label and
          not any(Path(b.get("modelo") or b["pasta"]).is_absolute() for b in copy["blocos"]) and (f / "projeto" / "Bancada3_PI_Buck.plecs").is_file())
    check("grafico estragado", fails(save_report, dict(d, chart="aaaa"), proj, pdir) and fails(save_report, dict(d, figure="!"), proj, pdir))
    other = Path(tmp) / "outra"
    shutil.copytree(pdir, other, ignore=shutil.ignore_patterns("relatorios"))
    two = dict(proj, blocos=[proj["blocos"][0], dict(proj["blocos"][0], nome="B", modelo=str(other / "Bancada3_PI_Buck.plecs"))])
    pj = json.loads(pack_project(two, pdir, Path(tmp) / "p2").read_text(encoding="utf-8"))
    check("dois modelos de mesmo nome", len({b["modelo"] for b in pj["blocos"]}) == 2 and all((Path(tmp) / "p2" / b["modelo"]).is_file() for b in pj["blocos"]))
check("versao do programa", re.fullmatch(r"[0-9a-f]{7}", report.version(ROOT)) or not (ROOT / ".git").exists())

print(f"{sum(OK)} de {len(OK)} certos")
sys.exit(0 if all(OK) else 1)
