"""plecs2mcu - leva um C-Script do PLECS para um microcontrolador.

Uso:
  python plecs2mcu.py listar  <modelo.plecs | pasta_codegen>   mostra os blocos
  python plecs2mcu.py gerar   <projeto.json>       gera o codigo
  python plecs2mcu.py compilar <projeto.json>      gera e compila
  python plecs2mcu.py gravar  <projeto.json>       gera, compila e grava na placa
  python plecs2mcu.py verificar                    confere se este computador tem tudo
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p2m.edition import SEEN_FILE  # noqa: E402
from p2m.generator import ConfigError, freq_text  # noqa: E402
from p2m.service import fast_text, prepare  # noqa: E402
from p2m.plecs_reader import find_cscripts  # noqa: E402
from p2m.plecs_sync import Seen, code_state  # noqa: E402
from p2m import toolchain  # noqa: E402


def cmd_listar(model: Path):
    if model.is_dir() or model.name.endswith("_codegen"):
        from p2m.coder_reader import coder_bases, read_coder_folder
        for sub in (list(coder_bases(model)) if model.is_dir() else []) or [None]:
            m = read_coder_folder(model, sub)
            if m.base:
                print(f"- PLECS Coder: {m.base}  periodo {m.ts}  ({m.float_type})")
                print(f"    entradas {[p.name for p in m.inputs]}  saidas {[p.name for p in m.outputs]}")
            for pr in m.problems:
                print(f"    ATENCAO: {pr}")
        return
    found = find_cscripts(model)
    if not found:
        print("Nenhum C-Script encontrado.")
        return
    for c in found:
        ts = c.sample_time
        print(f"- {c.path}")
        print(f"    entradas {c.widths('NumInputs')}  saidas {c.widths('NumOutputs')}  "
              f"estados discretos {c.num_disc_states}  periodo {ts if ts else '(herdado/continuo)'}")
        if c.num_cont_states or c.num_zc:
            print("    ATENCAO: usa estados continuos/zero-crossing (nao roda no micro)")


def cmd_projeto(path: Path, action: str):
    proj = json.loads(path.read_text(encoding="utf-8"))
    pdir = path.parent
    plan, out = prepare(proj, pdir)

    b = plan.board
    for bl in plan.blocks:
        kind = "C-Script" if bl.kind == "cscript" else "PLECS Coder"
        print(f"Bloco    : {bl.name}  ({kind}: {bl.label})")
    seen = Seen(SEEN_FILE)
    for bl in plan.blocks:
        st = code_state(bl.coder, seen) if bl.coder else dict(old=False)
        if st["old"]:
            print(f"ATENCAO  : o codigo de {bl.name} pode estar antigo ({st['why']}). Faca o Build no PLECS.")
    if len(plan.blocks) > 1:
        print("Ordem    : " + " -> ".join(plan.blocks[k].name for k in plan.order))
    print(f"Placa    : {b['name']} ({b['sysclk_mhz']} MHz)")
    print(f"Periodo  : {plan.ts*1e6:g} us  ({1/plan.ts/1e3:g} kHz)")
    for bl in plan.blocks:
        if bl.sub > 1:
            print(f"Pontos   : {bl.name} calculado {bl.sub} vezes por periodo, uma a cada {plan.ts/bl.sub*1e6:g} us")
    for name, text in fast_text(plan):
        print(f"Circuito : {name}, {text}")
    for a in plan.ain:
        lim = ""
        if a.get("lim_lo") is not None or a.get("lim_hi") is not None:
            lo = "-" if a.get("lim_lo") is None else f"{a['lim_lo']:g}"
            hi = "-" if a.get("lim_hi") is None else f"{a['lim_hi']:g}"
            lim = f", protecao {lo}..{hi}"
        print(f"  {a['pin']:5s} -> {a['sig'].name}   analogica, escala {a['scale']:g}, offset {a['offset']:g}{lim}")
    for d in plan.din:
        print(f"  {d['pin']:5s} -> {d['sig'].name}   digital")
    for q in plan.pwmin:
        for what in ("duty", "frequencia"):
            if q[what]:
                print(f"  {q['pin']:5s} -> {q[what].name}   PWM de fora, mede {what} com o {q['timer']}, de {q['fmin']:g} Hz "
                      f"para cima, {q['res']}{', invertido' if q['invert'] else ''}")
    for p in plan.pwm:
        if p["fn"] == "pwm_fase":
            pair = f" (+ {p['npin']})" if p.get("npin") else ""
            dead = f", tempo morto {p['dead']['s'] * 1e6:.3g} us" if p.get("npin") else ""
            print(f"  {p['sig'].name} -> {p['pin']:5s}   PWM com fase (graus, duty 50 %), {p['timer']} canal "
                  f"{p['ch']}{pair}, {freq_text(p)}{dead}")
            continue
        if p.get("npin"):
            print(f"  {p['sig'].name} -> {p['pin']:5s}   PWM complementar, {p['timer']} canal {p['ch']} "
                  f"(+ {p['npin']}), {freq_text(p)}, tempo morto {p['dead']['s'] * 1e6:.3g} us, "
                  f"faixa {p['lo']:g}..{p['hi']:g}")
            continue
        kind = "tensao media (PWM + filtro RC)" if p["fn"] == "analogica" else "PWM"
        print(f"  {p['sig'].name} -> {p['pin']:5s}   {kind}, {p['timer']} canal {p['ch']}, "
              f"{freq_text(p)}, faixa {p['lo']:g}..{p['hi']:g}")
    for d in plan.dout:
        print(f"  {d['sig'].name} -> {d['pin']:5s}   digital")
    if plan.brk:
        br = plan.brk
        print(f"  break   <- {br['pin']:5s}   ativo em nivel {br['level']} ({br['res']}): desliga o "
              f"{br['timer']} na hora")
    print("Saidas   : " + ("armam sozinhas ao ligar" if plan.auto_arm
                           else "partem desarmadas (arme pelo painel ao vivo)")
          + (f"; o botao {plan.button} desarma" if plan.button else ""))
    if plan.sync:
        sy = plan.sync
        print(f"Sincronia: tarefa e ADC comandados pelo PWM de {sy['pin']} ({sy['timer']}), "
              f"amostra no {sy['point']}, 1 a cada {sy['n']} periodo(s) do PWM")
    for dst, src in plan.links:
        print(f"  {src.name} -> {dst.name}   (ligacao entre blocos)")
    for w in plan.warnings:
        print(f"Aviso: {w}")
    print(f"Codigo gerado em {out}")
    if action == "gerar":
        return

    settings = proj.get("ferramentas", {})
    res = toolchain.build(b, out, settings, name="firmware")
    print(f"Compilado: {res['elf'].name}  (flash {res['flash']/1024:.1f} KB de {b['flash_kb']} KB, "
          f"RAM {res['ram']/1024:.1f} KB de {b['ram_kb']} KB, GCC {res['gcc']})")
    for w in res["warnings"]:
        print(f"Aviso do compilador: {w}")
    if action == "compilar":
        return

    print("Gravando na placa...")
    toolchain.flash(b, res["elf"], settings)
    if b.get("family") == "stm32f1":
        print("Pronto! A placa ja esta rodando. Painel pelo ST-LINK (SWD) ou pela porta COM de "
              "um adaptador USB-serial, 115200 baud.")
    else:
        print("Pronto! A placa ja esta rodando. Painel pela porta COM do ST-LINK, 115200 baud.")


def cmd_verificar() -> int:
    """Confere o que a interface precisa neste computador (veja INSTALACAO.md)."""
    import platform
    import subprocess
    falhas = 0

    def linha(ok, item, txt):
        nonlocal falhas
        falhas += 0 if ok else 1
        print(f"  [{'ok' if ok else '!!'}] {item:12s} {txt}")

    def versao(exe):
        try:
            r = subprocess.run([str(exe), "--version"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=20)
            return ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[0]
        except (OSError, IndexError, subprocess.SubprocessError):
            return "(nao respondeu)"

    print("Coder Studio: conferindo este computador\n")
    py = sys.version_info
    linha(py >= (3, 10), "Python", f"{platform.python_version()} ({sys.executable})"
          + ("" if py >= (3, 10) else "  -> precisa do 3.10 ou mais novo"))
    try:
        import serial
        linha(True, "pyserial", serial.__version__)
    except ImportError:
        linha(False, "pyserial", "falta: pip install pyserial (sem ele o painel nao abre a porta COM)")
    try:
        gcc, origem = toolchain.find_gcc()
        linha(True, "compilador", f"{versao(gcc)}\n{'':18s}{gcc}  [{origem}]")
    except ConfigError as e:
        linha(False, "compilador", str(e))
    try:
        ocd, scripts, origem = toolchain.find_openocd()
        linha(True, "OpenOCD", f"{versao(ocd)}\n{'':18s}{ocd}  [{origem}]")
    except ConfigError as e:
        linha(False, "OpenOCD", str(e))
    from p2m.generator import load_board
    from p2m.service import list_boards
    for bd in list_boards():
        try:
            b = load_board(bd["id"])
            fam = b.get("family", "stm32f4")
            cube = toolchain.find_cube(None, fam, b["startup"])
            linha(True, "CMSIS", f"{b['name']}: {cube}")
        except (ConfigError, KeyError) as e:
            linha(False, "CMSIS", f"{bd.get('name', bd.get('id'))}: {e}")
    from p2m.serial_link import list_ports
    st = [p for p in list_ports() if p.get("stlink")]
    print(f"  [--] {'placa':12s} " + (", ".join(f"{p['port']} ({p['desc']})" for p in st) if st else
          "nenhuma porta COM de ST-LINK agora (normal sem a Nucleo no USB; a Blue Pill nao tem)"))
    print("\nTudo certo: abra a interface com 'Abrir plecs2mcu.bat'." if not falhas else
          f"\n{falhas} item(ns) faltando. Veja INSTALACAO.md.")
    return 1 if falhas else 0


def main(argv):
    if len(argv) == 2 and argv[1] == "verificar":
        return cmd_verificar()
    if len(argv) < 3 or argv[1] not in ("listar", "gerar", "compilar", "gravar"):
        print(__doc__)
        return 2
    try:
        if argv[1] == "listar":
            cmd_listar(Path(argv[2]))
        else:
            cmd_projeto(Path(argv[2]).resolve(), argv[1])
    except ConfigError as e:
        print(f"\nNao deu certo:\n{e}")
        return 1
    except FileNotFoundError as e:
        print(f"\nArquivo nao encontrado: {e.filename}")
        return 1
    except (KeyError, json.JSONDecodeError) as e:
        print(f"\nArquivo de projeto com problema: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
