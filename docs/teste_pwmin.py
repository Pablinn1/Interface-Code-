"""Confere no PC a entrada que mede um PWM de fora, sem placa.

  python docs/teste_pwmin.py [compilador C do PC]

Roda runtime/p2m_pwmin.h contra um modelo do timer (teste_pwmin.c), com duty, frequencia, 0 % e
100 % sorteados e bordas caindo no meio da leitura. O valor lido tem de ser sempre o de um dos ultimos
periodos. Sem os cuidados do firmware (so dividir os registradores) o teste tem de acusar erro: e a
prova de que ele enxerga o defeito. Serve gcc, clang ou o lcc64 que vem com o MATLAB.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Uma parada que se repete igual 4 vezes seguidas e identica a um PWM mais lento: erra e volta. Com duty, 0 %,
# 100 % e duracoes sorteados a cada poucos periodos (bem pior que um controle de verdade) acontece as vezes.
AMBIGUOUS = 4
CASES = [  # nome, opcoes, erros aceitos (None: tem de falhar) (contagens a 84 MHz: 3360 = 40 us)
    ("igual_a_tarefa", {"PER": 3360, "STEP": 3360}, AMBIGUOUS),
    ("quase_igual", {"PER": 3347, "STEP": 3360}, AMBIGUOUS),
    ("PWM_mais_rapido", {"PER": 840, "STEP": 3360}, AMBIGUOUS),
    ("PWM_mais_lento", {"PER": 8400, "STEP": 1680}, AMBIGUOUS),
    ("triangular", {"PER": 3360, "STEP": 3360, "CENTER": 1}, AMBIGUOUS),
    ("triangular_quase", {"PER": 3347, "STEP": 3360, "CENTER": 1}, AMBIGUOUS),
    ("triangular_rapido", {"PER": 840, "STEP": 3360, "CENTER": 1}, AMBIGUOUS),
    ("triangular_lento", {"PER": 8400, "STEP": 1680, "CENTER": 1}, AMBIGUOUS),
    ("canal_2", {"PER": 3351, "STEP": 3360, "CH": 2}, AMBIGUOUS),
    ("invertido", {"PER": 3351, "STEP": 3360, "INV": 1}, AMBIGUOUS),
    ("timer_32_bits", {"PER": 3351, "STEP": 3360, "TOP": "4000000u"}, AMBIGUOUS),
    ("tarefa_lenta", {"PER": 3351, "STEP": 84000}, 200),    # entra e sai de 0/100 % varias vezes entre duas leituras
    ("tarefa_lenta_32_bits", {"PER": 3351, "STEP": 84000, "TOP": "336000u"}, 200),
    ("frequencia_variavel", {"PER": 3351, "STEP": 3360, "FVAR": 1}, AMBIGUOUS),
    ("salto_de_frequencia", {"PER": 3351, "STEP": 3360, "JUMP": 1, "STEADY": 1}, AMBIGUOUS),
    ("salto_triangular", {"PER": 3351, "STEP": 3360, "JUMP": 1, "STEADY": 1, "CENTER": 1}, AMBIGUOUS),
    ("salto_variavel", {"PER": 3351, "STEP": 3360, "JUMP": 1, "STEADY": 1, "FVAR": 1}, AMBIGUOUS),
    ("so_duty", {"PER": 3351, "STEP": 3360, "STEADY": 1}, AMBIGUOUS),
    ("sem_os_cuidados", {"PER": 3351, "STEP": 3360, "INGENUO": 1}, None),
]


def find_cc():
    if len(sys.argv) > 1:
        return sys.argv[1]
    for c in ("gcc", "clang", "cc"):
        if shutil.which(c):
            return shutil.which(c)
    for c in sorted(Path("C:/Program Files/MATLAB").glob("R*/sys/lcc64/lcc64/bin/lcc64.exe")):
        return str(c)
    sys.exit("Nao achei um compilador C para o PC (gcc, clang ou o lcc64 do MATLAB).")


def run_case(cc: str, work: Path, case) -> tuple[bool, str]:
    name, opts, limit = case
    run = lambda cmd: subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                                     text=True, errors="replace", timeout=300)
    src, exe = work / f"{name}.c", work / f"{name}.exe"
    head = "".join(f"#define {k} {v}\n" for k, v in {"SEED": 7, "NIT": 400000, **opts}.items())
    src.write_text(head + f'#define NAME "{name}"\n' + (work / "teste_pwmin.c").read_text(encoding="utf-8"),
                   encoding="utf-8")
    if "lcc64" in Path(cc).name:
        base = Path(cc).parent.parent
        r = run([cc, f"-I{(base / 'include64').as_posix()}", f"-Fo{name}.obj", src.name])
        r2 = run([str(Path(cc).with_name("lcclnk64.exe")), f"-L{(base / 'lib64').as_posix()}", "-o", exe.name,
                  f"{name}.obj"])
        log = r.stdout + r.stderr + r2.stdout + r2.stderr
    else:
        r = run([cc, "-O2", "-o", str(exe), src.name, "-lm"])
        log = r.stdout + r.stderr
    if not exe.exists():
        return False, f"{name}: nao compilou\n{log}"
    out = run([str(exe)]).stdout.strip()
    g = re.search(r"valores errados (\d+)", out)
    ok = bool(g) and (int(g[1]) > 1000 if limit is None else int(g[1]) <= limit)
    return ok, out + ("   (sem os cuidados: erro esperado)" if limit is None else f"   (aceita ate {limit})" if limit else "")


def main():
    cc = find_cc()
    with tempfile.TemporaryDirectory() as t:
        work = Path(t)
        shutil.copy(ROOT / "runtime" / "p2m_pwmin.h", work)
        shutil.copy(Path(__file__).with_name("teste_pwmin.c"), work)
        with ThreadPoolExecutor(4) as ex:
            res = list(ex.map(lambda c: run_case(cc, work, c), CASES))
    for ok, text in res:
        print(f"  [{'ok' if ok else '!!'}] {text}")
    bad = sum(not ok for ok, _ in res)
    print("\nTudo certo." if not bad else f"\n{bad} caso(s) com resultado inesperado.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
