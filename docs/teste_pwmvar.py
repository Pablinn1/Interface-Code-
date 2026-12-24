"""Confere no PC a troca de frequencia, duty e fase do PWM, sem placa.

  python docs/teste_pwmvar.py [compilador C do PC]

Extrai outputs_write/outputs_off/outputs_on do p2m_main.c das duas familias, junta com
runtime/p2m_pwmvar.h e um modelo do timer (teste_pwmvar.c) e roda centenas de milhares de
trocas em instantes sorteados. Sem a trava UDIS o teste tem de acusar erro: e a prova de que ele
enxerga o defeito. Serve gcc, clang ou o lcc64 que vem com o MATLAB.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = [  # nome, opcoes, contagens por segundo, trocas, deve falhar
    ("fase", ["PHASE"], "42000000.0", 300000, False),
    ("fase_sem_trava", ["PHASE", "NO_UDIS"], "42000000.0", 100000, True),
    ("triangular", ["CENTER"], "42000000.0", 50000, False),
    ("triangular_sem_trava", ["CENTER", "NO_UDIS"], "42000000.0", 50000, True),
    ("dente", [], "84000000.0", 50000, False),
    ("dente_sem_trava", ["NO_UDIS"], "84000000.0", 50000, True),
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


def build(cc: str, work: Path, name: str, defs: list[str]) -> Path:
    exe = work / f"{name}.exe"
    run = lambda cmd: subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                                     text=True, errors="replace", timeout=120)
    d = [f"-D{x}" for x in defs]
    if "lcc64" in Path(cc).name:
        base = Path(cc).parent.parent
        r = run([cc, f"-I{(base / 'include64').as_posix()}", *d, f"-Fo{name}.obj", "teste_pwmvar.c"])
        r2 = run([str(Path(cc).with_name("lcclnk64.exe")), f"-L{(base / 'lib64').as_posix()}",
                  "-o", exe.name, f"{name}.obj"])
        out = r.stdout + r.stderr + r2.stdout + r2.stderr
    else:
        r = run([cc, "-O2", *d, "-o", str(exe), "teste_pwmvar.c", "-lm"])
        out = r.stdout + r.stderr
    if not exe.exists():
        sys.exit(f"Nao compilou {name}:\n{out}")
    return exe


def run_case(cc: str, work: Path, case) -> tuple[bool, str]:
    name, opts, per_s, nit, must_fail = case
    exe = build(cc, work, name, [*opts, f"PHASEN={per_s}", f"NIT={nit}", f"NAMEID={name}"])
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=600).stdout.strip()
    errors = sum(int(x) for x in re.findall(r"errad[oa]s (\d+)", out))
    ok = bool(out) and (errors > 0) == must_fail
    return ok, f"  [{'ok' if ok else '!!'}] {out}" + ("   (sem a trava: erro esperado)" if must_fail else "")


def main():
    cc, bad, fams = find_cc(), 0, ("stm32f4", "stm32f1")
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as pool:
        jobs = {}
        for fam in fams:
            src = (ROOT / "families" / fam / "p2m_main.c").read_text(encoding="utf-8")
            part = "".join(re.search(rf"static void {n}\(void\)\n\{{.*?\n\}}\n", src, re.S).group(0)
                           for n in ("outputs_write", "outputs_off", "outputs_on"))
            jobs[fam] = []
            for case in CASES:                          # cada caso na sua pasta: rodam ao mesmo tempo
                work = Path(t) / fam / case[0]
                work.mkdir(parents=True)
                (work / "fw_part.inc").write_text(part, encoding="utf-8")
                shutil.copy(ROOT / "runtime" / "p2m_pwmvar.h", work)
                shutil.copy(Path(__file__).with_name("teste_pwmvar.c"), work)
                jobs[fam].append(pool.submit(run_case, cc, work, case))
        for fam in fams:
            print(f"{fam}:")
            for job in jobs[fam]:
                ok, line = job.result()
                bad += not ok
                print(line)
    print("\nTudo certo." if not bad else f"\n{bad} caso(s) com resultado inesperado.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
