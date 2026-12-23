"""Prova de que o codigo enxugado (p2m/coder_fast.py) da o mesmo resultado que o do PLECS, bit por bit.

Compila no PC o codigo original e o enxugado de cada circuito, roda os dois com as mesmas entradas
sorteadas e compara todas as saidas de todos os passos. So o sinal do zero e ignorado: -0 e 0 sao o
mesmo numero, e o enxugado pode dar -0 (ele comeca a soma na primeira conta, e nao em 0 + ...). Tres versoes por circuito: original,
enxugado passo a passo (<base>_step) e, quando existe, enxugado em lotes de pontos (<base>_points).

    python docs/teste_enxuga.py [pasta_codegen ...]      (sem nada: os exemplos da pasta Simple Tests)

Precisa de um compilador C para o PC: gcc, clang ou o lcc64 que vem com o MATLAB.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from p2m.coder_fast import speed_up  # noqa: E402
from p2m.coder_reader import coder_bases, read_coder_folder, read_text  # noqa: E402

MENOS_ZERO = {b"\0\0\0\x80": b"\0\0\0\0"}
PONTOS = 20000          # por circuito e por faixa de entrada
LOTE = 10               # pontos por periodo na versao em lotes: a entrada fica parada durante o lote
FAIXAS = [(0.0, 1.0), (-2.0, 2.0), (-40.0, 400.0)]     # razao ciclica, sinais pequenos, tensoes


def find_cc() -> str:
    for c in ("gcc", "clang", "cc"):
        if shutil.which(c):
            return shutil.which(c)
    for c in sorted(Path("C:/Program Files/MATLAB").glob("R*/sys/lcc64/lcc64/bin/lcc64.exe")):
        return str(c)
    sys.exit("Nao achei um compilador C para o PC (gcc, clang ou o lcc64 do MATLAB).")


def harness(m, lote: bool) -> str:
    b, ny = m.base, len(m.outputs)
    ins = "\n".join(f"      {b}_U.{p.cexpr} = ({p.ctype})sorteia(lo, hi);" for p in m.inputs)
    rec = "\n".join(f"         r[{i}] = (float){b}_Y.{p.cexpr};" for i, p in enumerate(m.outputs))
    step = (f"      {b}_points({LOTE}, y);\n      fwrite(y, sizeof(float), {LOTE * ny}, f);" if lote else
            f"      for (k = 0; k < {LOTE}; k++) {{ float *r = y;\n         {b}_step();\n{rec}\n"
            f"         fwrite(y, sizeof(float), {ny}, f); }}")
    return f"""#include <stdio.h>
#include <stdlib.h>
#include "{b}.h"
void {b}_points(int n, float *rec);
extern const char * {b}_errorStatus;
static unsigned int s = 12345u;
static double sorteia(double lo, double hi) {{ s = s * 1103515245u + 12345u;
   return ((s >> 16) & 7) == 0 ? lo : ((s >> 16) & 7) == 1 ? hi : lo + (hi - lo) * ((s >> 8) & 0xFFFF) / 65535.0; }}
int main(int c, char **v)
{{
   float y[{LOTE * max(ny, 1)}]; int i, k = 0; double lo = atof(v[2]), hi = atof(v[3]);
   FILE *f = fopen(v[1], "wb");
   {b}_initialize({"0" if m.init_arg else ""});
   for (i = 0; i < {PONTOS // LOTE}; i++) {{
{ins}
{step}
      if ({b}_errorStatus) {{ printf("erro do PLECS: %s", {b}_errorStatus); break; }}
   }}
   fclose(f); (void)k; return 0;
}}
"""


def build(cc: str, work: Path, m, code: str, lote: bool) -> Path:
    work.mkdir()
    if "lcc64" in Path(cc).name:
        code = "#define __attribute__(x)\n" + code        # o lcc64 nao conhece
    for h in m.h_files:
        shutil.copy(h, work)
    for c in m.c_files:
        (work / c.name).write_text(code if c.stem == m.base else read_text(c), encoding="utf-8")
    (work / "main.c").write_text(harness(m, lote), encoding="utf-8")
    names = [c.name for c in m.c_files] + ["main.c"]
    run = lambda cmd: subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                     errors="replace", timeout=120)
    exe, log = work / "t.exe", ""
    if "lcc64" in Path(cc).name:
        base = Path(cc).parent.parent
        for n in names:
            r = run([cc, f"-I{(base / 'include64').as_posix()}", "-I.", "-Dinline=",
                     f"-Fo{Path(n).stem}.obj", n])
            log += r.stdout + r.stderr
            if r.returncode or not (work / f"{Path(n).stem}.obj").exists():
                raise RuntimeError(f"{n} nao compilou:\n{log.strip()[:3000]}")
        r = run([str(Path(cc).with_name("lcclnk64.exe")), f"-L{(base / 'lib64').as_posix()}", "-o", exe.name,
                 *[f"{Path(n).stem}.obj" for n in names]])
    else:
        # -ffp-contract=off: sem isso cada versao poderia juntar multiplicacao e soma de um jeito
        r = run([cc, "-std=gnu11", "-O2", "-ffp-contract=off", "-w", "-I.", "-o", exe.name, *names, "-lm"])
    if r.returncode or not exe.exists():
        raise RuntimeError(f"nao compilou:\n{(log + r.stdout + r.stderr).strip()[:3000]}")
    return exe


def check(cc: str, folder: Path, base: str) -> tuple[bool, str]:
    m = read_coder_folder(folder, base)
    name = f"{folder.name}/{m.base}"
    main = next(c for c in m.c_files if c.stem == m.base)
    head = next((read_text(h) for h in m.h_files if h.stem == m.base), "")
    old = read_text(main)
    outs = [] if m.cscript_files else [p.cexpr for p in m.outputs]
    new, rep = speed_up(old, m.base, outs, head)
    if not rep.changed:
        return True, f"[--] {name}: nada a enxugar" + (f" ({'; '.join(rep.kept)})" if rep.kept else "")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        jobs = [("original", old, False), ("passo", new, False)] + ([("lote", new, True)] if rep.one_loop else [])
        try:
            exes = {k: build(cc, Path(t) / k, m, code, lote) for k, code, lote in jobs}
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            return False, f"[!!] {name}: {e}"
        bad, n, note = [], 0, ""
        for i, (lo, hi) in enumerate(FAIXAS):
            data = {}
            for k, exe in exes.items():
                r = subprocess.run([str(exe), f"y{i}.bin", str(lo), str(hi)], cwd=exe.parent, capture_output=True,
                                   text=True, errors="replace", timeout=120)
                data[k] = (exe.parent / f"y{i}.bin").read_bytes()
                data[k] = b"".join(MENOS_ZERO.get(w, w) for (w,) in struct.iter_unpack("4s", data[k]))
                if r.returncode or not data[k]:
                    bad.append(f"{k} parou com codigo {r.returncode} na faixa {lo:g}..{hi:g}")
                if k == "original" and r.stdout:
                    note += f"; faixa {lo:g}..{hi:g}: {r.stdout.strip()[:60]}"
            n += len(data["original"]) // 4
            for k in exes:
                # um erro do PLECS no meio do lote so para no fim dele: compara ate onde o original foi
                if data[k][: len(data["original"])] != data["original"]:
                    d = next(j for j, (a, b) in enumerate(zip(data["original"], data[k])) if a != b) \
                        if len(data[k]) >= len(data["original"]) else len(data[k])
                    bad.append(f"{k} difere na faixa {lo:g}..{hi:g}, valor {d // 4} de {len(data['original']) // 4}")
    what = f"{rep.topologies} estado(s) das chaves, {rep.terms} contas" + (
        f", {rep.state} numeros guardados entre pontos" if rep.one_loop else ", sem laco unico")
    if rep.kept:
        what += "; ficou como estava: " + ", ".join(rep.kept)
    return not bad, f"[{'!!' if bad else 'ok'}] {name}: {n} valores iguais bit por bit ({what}{note})" if not bad \
        else f"[!!] {name}: {'; '.join(bad)} ({what}{note})"


def main() -> int:
    folders = [Path(a) for a in sys.argv[1:]] or sorted((ROOT / "Simple Tests").glob("**/*_codegen"))
    cc = find_cc()
    todo = [(f, b) for f in folders for b in coder_bases(f)]
    if not todo:
        sys.exit("Nenhuma pasta _codegen para testar.")
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        res = list(pool.map(lambda x: check(cc, *x), todo))
    print("\n".join(t for _, t in res))
    bad = sum(not ok for ok, _ in res)
    print("\nTudo certo." if not bad else f"\n{bad} circuito(s) com problema.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
