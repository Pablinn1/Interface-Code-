"""Teste dos exemplos do botão "Novo" (p2m/examples.py). Uso: python docs/teste_exemplos.py"""
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from p2m.coder_reader import read_coder_folder  # noqa: E402
from p2m.edition import WORKSPACE  # noqa: E402
from p2m.examples import CARD, copy_example, list_examples, read_guide  # noqa: E402
from p2m.generator import ConfigError, make_plan  # noqa: E402
from p2m.plecs_sync import Seen, code_state  # noqa: E402

OK, SRC = [], ROOT / "Simple Tests"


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


with tempfile.TemporaryDirectory() as tmp:
    ws = Path(tmp) / "Documentos" / WORKSPACE.name
    ex = list_examples(SRC, ws)
    check("todas as pastas com projeto tem exemplo.json",
          {e["id"] for e in ex} == {p.parent.name for p in SRC.glob("*/*.plecs")} and len(ex) >= 4)
    check("em ordem e sem copia ainda", [e["order"] for e in ex] == sorted(e["order"] for e in ex) and not any(e["copy"] for e in ex))
    for e in ex:
        n = e["id"]
        proj = copy_example(SRC, n, ws)
        j = json.loads(proj.read_text(encoding="utf-8"))
        paths = [b.get("modelo") or b.get("pasta") for b in j["blocos"]]
        check(f"{n}: caminhos relativos", not any(Path(p).is_absolute() or ".." in p for p in paths))
        plan = make_plan(j, proj.parent)                 # tudo ligado, pinos livres, periodo certo
        used = [b.coder.folder if b.coder else (proj.parent / s["modelo"]) for b, s in zip(plan.blocks, j["blocos"])]
        check(f"{n}: usa a copia, nao o original", all(ws in Path(p).resolve().parents for p in map(str, used)) or
              all(str(ws.resolve()) in str(Path(p).resolve()) for p in used))
        for b in plan.blocks:
            if b.coder:
                check(f"{n}: codigo em dia", not code_state(read_coder_folder(b.coder.folder, b.coder.base), Seen(Path(tmp) / "v.json"))["old"])
        g = read_guide(proj)
        check(f"{n}: tem guia", g["example"] and len(g["text"]) > 500)
        check(f"{n}: o guia cita os pinos do projeto", all(re.search(rf"\b{io['pino']}\b", g["text"])
              for io in j["entradas"] + j["saidas"] if io.get("pino")))
        check(f"{n}: textos do cartao", 20 < len(e["text"]) < 200 and 5 < len(e["needs"]) < 90 and len(e["title"]) < 60)

    first = ex[0]["id"]
    mine = ws / first / ex[0]["project"]
    mine.write_text(mine.read_text(encoding="utf-8").replace("0.6", "0.7"), encoding="utf-8")
    again = copy_example(SRC, first, ws)
    check("copia nova nao mexe na antiga", again.parent.name == f"{first} (2)" and "0.7" in mine.read_text(encoding="utf-8")
          and "0.7" not in again.read_text(encoding="utf-8"))
    check("lembra da copia", list_examples(SRC, ws)[0]["copy"] in (str(mine), str(again)))
    check("nome de fora da lista", fails(copy_example, SRC, "..", ws) and fails(copy_example, SRC, "../docs", ws) and fails(copy_example, SRC, "", ws))
    check("sem lixo de compilacao", not list(ws.rglob("build_*")))
    bad = Path(tmp) / "ex"
    (bad / "a").mkdir(parents=True)
    (bad / "a" / CARD).write_text("{", encoding="utf-8")
    check("exemplo estragado nao derruba a lista", list_examples(bad, ws) == [])
    check("projeto sem guia", read_guide(bad / "a" / "x.json") == dict(text="", example=False))

print(f"{sum(OK)} de {len(OK)} certos")
sys.exit(0 if all(OK) else 1)
