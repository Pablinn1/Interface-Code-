"""plecs2mcu - leva um C-Script do PLECS para um microcontrolador.

Uso:
  python plecs2mcu.py listar  <modelo.plecs | pasta_codegen>   mostra os blocos
  python plecs2mcu.py gerar   <projeto.json>       gera o codigo
  python plecs2mcu.py compilar <projeto.json>      gera e compila
  python plecs2mcu.py gravar  <projeto.json>       gera, compila e grava na placa
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p2m.generator import ConfigError  # noqa: E402
from p2m.service import prepare  # noqa: E402
from p2m.plecs_reader import find_cscripts  # noqa: E402
from p2m import toolchain  # noqa: E402


def cmd_listar(model: Path):
    if model.is_dir() or model.name.endswith("_codegen"):
        from p2m.coder_reader import read_coder_folder
        m = read_coder_folder(model)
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
    if len(plan.blocks) > 1:
        print("Ordem    : " + " -> ".join(plan.blocks[k].name for k in plan.order))
    print(f"Placa    : {b['name']} ({b['sysclk_mhz']} MHz)")
    print(f"Periodo  : {plan.ts*1e6:g} us  ({1/plan.ts/1e3:g} kHz)")
    for a in plan.ain:
        lim = ""
        if a.get("lim_lo") is not None or a.get("lim_hi") is not None:
            lo = "-" if a.get("lim_lo") is None else f"{a['lim_lo']:g}"
            hi = "-" if a.get("lim_hi") is None else f"{a['lim_hi']:g}"
            lim = f", protecao {lo}..{hi}"
        print(f"  {a['pin']:5s} -> {a['sig'].name}   analogica, escala {a['scale']:g}, offset {a['offset']:g}{lim}")
    for d in plan.din:
        print(f"  {d['pin']:5s} -> {d['sig'].name}   digital")
    for p in plan.pwm:
        if p.get("npin"):
            print(f"  {p['sig'].name} -> {p['pin']:5s}   PWM complementar, {p['timer']} canal {p['ch']} "
                  f"(+ {p['npin']}), {p['freq']/1e3:g} kHz, tempo morto {p['dead']['s'] * 1e6:.3g} us, "
                  f"faixa {p['lo']:g}..{p['hi']:g}")
            continue
        kind = "tensao media (PWM + filtro RC)" if p["fn"] == "analogica" else "PWM"
        print(f"  {p['sig'].name} -> {p['pin']:5s}   {kind}, {p['timer']} canal {p['ch']}, "
              f"{p['freq']/1e3:g} kHz, faixa {p['lo']:g}..{p['hi']:g}")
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
          f"RAM {res['ram']/1024:.1f} KB de {b['ram_kb']} KB)")
    for w in res["warnings"]:
        print(f"Aviso do compilador: {w}")
    if action == "compilar":
        return

    print("Gravando na placa...")
    toolchain.flash(b, res["elf"], settings)
    porta = "do adaptador USB-serial" if b.get("family") == "stm32f1" else "do ST-LINK"
    print(f"Pronto! A placa ja esta rodando. Telemetria na porta COM {porta}, 115200 baud.")


def main(argv):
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
    except (KeyError, json.JSONDecodeError) as e:
        print(f"\nArquivo de projeto com problema: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
