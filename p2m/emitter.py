"""Gera os fontes do firmware a partir do plano (generator.make_plan)."""
from __future__ import annotations

import shutil
from pathlib import Path

from .coder_fast import speed_up
from .coder_reader import CoderModel, read_text
from .generator import ROOT, Block, Plan, _port_pin, tunable_params


def _cfloat(v: float) -> str:
    return repr(float(v)) + "f"


def _cstr(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pll_p_bits(p: int) -> int:
    return {2: 0, 4: 1, 6: 2, 8: 3}[p]


def _ppre(div: int) -> int:
    return {1: 0, 2: 4, 4: 5, 8: 6, 16: 7}[div]


def _clean(out: Path):
    """Apaga o que foi gerado antes nesta pasta de compilacao (so arquivos nossos)."""
    out.mkdir(parents=True, exist_ok=True)
    for f in list(out.glob("*.c")) + list(out.glob("*.h")):
        f.unlink()
    for d in out.glob("blk_*"):
        if d.is_dir():
            shutil.rmtree(d)


def emit(plan: Plan, out: Path, force_float: bool, on_overrun_stop: bool, fast: bool = True):
    _clean(out)
    _emit_config(plan, out, force_float, on_overrun_stop)
    _emit_io(plan, out)
    cs_index = 0
    copied: set[Path] = set()
    for b in plan.blocks:
        if b.kind == "cscript":
            b.cs_index = cs_index
            _emit_cscript(plan, b, out)
            cs_index += 1
        else:
            rep = _copy_coder(b.coder, out / f"blk_{b.coder.base}", force_float, copied, fast)
            if rep and (rep.changed or rep.kept):
                plan.fast[b.name] = rep
    _emit_model(plan, out)
    fam = ROOT / "families" / plan.board["family"]
    for f in fam.glob("*.[ch]"):
        shutil.copy2(f, out / f.name)
    for f in (ROOT / "runtime").glob("*.h"):
        shutil.copy2(f, out / f.name)


def _copy_coder(m: CoderModel, dst: Path, force_float: bool, copied: set[Path], fast: bool = True):
    """Copia o codigo do PLECS Coder. `copied`: .c ja copiados por outro bloco da mesma pasta.

    Os C-Scripts de dentro do subsistema (<base>_0.c...) guardam o 'double' escrito pelo usuario
    mesmo com o resto em float. Com forcar_float eles recebem p2m_float.h e, pelo nome
    cscript_*, as mesmas opcoes de compilacao dos C-Scripts lidos do .plecs. Num modelo em
    double ficam como estao: a estrutura que eles trocam com o resto e de double.

    Com `fast`, a conta do circuito desenhado e escrita por extenso (coder_fast); devolve o relatorio.
    """
    dst.mkdir()
    report = None
    single = set(m.cscript_files) if force_float and m.float_type == "float" else set()
    for f in m.c_files + m.h_files:
        if f.suffix == ".c":
            if f in copied:
                continue
            copied.add(f)
        if f in single:
            code = read_text(f).replace("\r\n", "\n")      # write_text poe os \r de novo no Windows
            (dst / f"cscript_{f.name}").write_text(
                f'/* copiado de {f.name} por plecs2mcu (forcar_float: double -> float) */\n'
                f'#include "p2m_float.h"\n{code}', encoding="utf-8")
        elif fast and f.name == m.base + ".c":
            head = next((read_text(h) for h in m.h_files if h.stem == m.base), "")
            outs = [] if m.cscript_files else [p.cexpr for p in m.outputs]   # C-Script guarda enderecos
            text, report = speed_up(read_text(f), m.base, outs, head)
            if report.changed:
                (dst / f.name).write_text(text, encoding="utf-8")
            else:
                shutil.copy2(f, dst / f.name)
        else:
            shutil.copy2(f, dst / f.name)
    return report


# --------------------------------------------------------------- config

def _emit_config(plan: Plan, out: Path, force_float: bool, on_overrun_stop: bool):
    b, c = plan.board, plan.board["clock"]
    fam = b.get("family", "stm32f4")
    nu, ny = len(plan.u), len(plan.y)
    sysclk = int(b["sysclk_mhz"] * 1e6)
    apb1 = int(c["apb1_mhz"] * 1e6)
    uart = b["uart"]
    # clock da USART: APB1 (padrao, ex.: USART2 da Nucleo) ou APB2 (ex.: USART1)
    ubus = uart.get("bus", "apb1")
    uclk = apb1 if ubus == "apb1" else int(c["apb2_mhz"] * 1e6)
    # osciloscopio: ate 8 sinais, buffer de ~8 KB (~0,4 s a 115200 baud)
    uvis = plan.panel_inputs()
    scope_ch = _scope_channels(plan)
    scope_n = min(500, 8192 // (4 * scope_ch))
    tx_p, tx_n = _port_pin(uart["tx"])
    rx_p, rx_n = _port_pin(uart["rx"])
    lines = [
        "/* gerado por plecs2mcu - nao edite */",
        "#ifndef P2M_CONFIG_H", "#define P2M_CONFIG_H",
        f"#define P2M_MODEL_NAME {_cstr(plan.label.replace('|', '/'))}",
        f"#define P2M_BOARD_NAME {_cstr(b['name'])}",
        f"#define P2M_TS {_cfloat(plan.ts)}",
        f"#define P2M_TASK_ARR {plan.task_arr}u",
        f"#define P2M_FORCE_FLOAT {int(force_float)}",
        f"#define P2M_ON_OVERRUN_STOP {int(on_overrun_stop)}",
        f"#define P2M_NUM_U {nu}", f"#define P2M_NUM_Y {ny}",
        f"#define P2M_NUM_UVIS {len(uvis)}   /* entradas no painel (sem as que vem de outro bloco) */",
        f"#define P2M_NUM_AIN {len(plan.ain)}", f"#define P2M_NUM_DIN {len(plan.din)}",
        f"#define P2M_NUM_PWM {len(plan.pwm)}", f"#define P2M_NUM_PWMTIM {len(plan.pwmtim)}",
        f"#define P2M_NUM_DOUT {len(plan.dout)}",
        f"#define P2M_NUM_PARAM {len(tunable_params(plan))}   /* ajustaveis pelo painel */",
        *([f"#define P2M_NUM_PWMIN {len(plan.pwmin)}   /* entradas que medem um PWM de fora */"] if plan.pwmin else []),
        *([f"#define P2M_POINTS {plan.points}u   /* pontos do circuito por periodo da tarefa */",
           f"#define P2M_FINE_NY {sum(len(b.coder.outputs) for b in _fine_group(plan) or [])}u   /* saidas do circuito em cada ponto */",
           f"#define P2M_FINE_NF {len(_fine_signals(plan))}u   /* destas, as que aparecem no osciloscopio */"]
          if plan.points else []),
        f"#define P2M_SCOPE_CH {scope_ch}u   /* canais do osciloscopio: u... depois y... */",
        f"#define P2M_SCOPE_N {scope_n}u    /* amostras por captura */",
        f"#define P2M_ADC_VREF {_cfloat(b['adc_vref'])}",
        f"#define P2M_ADC_FULL {_cfloat(2 ** b['adc_bits'] - 1)}",
    ]
    lines += _clock_lines(fam, b, c, sysclk)
    bus = ubus.upper()
    lines += [
        f"#define P2M_UART {uart['usart']}",
        f"#define P2M_UART_RCC_ENABLE() (RCC->{bus}ENR |= RCC_{bus}ENR_{uart['usart']}EN)",
        f"#define P2M_UART_TX_PORT {tx_p}", f"#define P2M_UART_TX_PIN {tx_n}u",
        f"#define P2M_UART_RX_PORT {rx_p}", f"#define P2M_UART_RX_PIN {rx_n}u",
        f"#define P2M_UART_AF {uart.get('af', 0)}u",
        f"#define P2M_UART_BRR {round(uclk / uart['baud'])}u",
        f"#define P2M_UART_IRQn {uart['usart']}_IRQn",
        f"#define P2M_UART_IRQHandler {uart['usart']}_IRQHandler",
    ]
    if plan.task_psc:
        lines.append(f"#define P2M_TASK_PSC {plan.task_psc}u   /* timer da tarefa de 16 bits */")
    if plan.sync:
        sy = plan.sync
        lines += [
            f"/* tarefa e ADC comandados pelo PWM de {sy['pin']} ({sy['timer']}), amostra no "
            f"{sy['point']}, 1 a cada {sy['n']} periodo(s) do PWM */",
            "#define P2M_SYNC 1",
            f"#define P2M_SYNC_TIM {sy['timer']}",
            f"#define P2M_SYNC_ITR {sy['itr']}u",
            f"#define P2M_SYNC_CNT0 {sy['cnt0']}u",
        ]
    lines += _tim1_lines(plan) + _var_lines(plan)
    if plan.uart_off:
        lines.append("#define P2M_UART_ENABLED 0   /* pinos da serial usados no projeto: painel so pelo ST-LINK */")
    pr, rlr = plan.wdg
    lines.append(f"#define P2M_WDG_PR {pr}u   /* watchdog: LSI / {4 << pr} */")
    lines.append(f"#define P2M_WDG_RLR {rlr}u")
    lines.append(f"#define P2M_AUTO_ARM {int(plan.auto_arm)}"
                 f"   /* {'arma sozinha ao ligar' if plan.auto_arm else 'parte desarmada: arme pelo painel'} */")
    if plan.button:
        bp, bn = _port_pin(plan.button)
        lines += [f"#define P2M_HAS_BUTTON 1   /* botao da placa ({plan.button}) desarma */",
                  f"#define P2M_BUTTON_PORT {bp}", f"#define P2M_BUTTON_PIN {bn}u"]
    if plan.led:
        lp, ln = _port_pin(plan.led)
        lines += ["#define P2M_HAS_LED 1", f"#define P2M_LED_PORT {lp}", f"#define P2M_LED_PIN {ln}u",
                  f"#define P2M_LED_ACTIVE_LOW {int(bool(plan.board.get('led_active_low')))}"]
    else:
        lines += ["#define P2M_HAS_LED 0"]
    lines += ["#endif", ""]
    (out / "p2m_config.h").write_text("\n".join(lines), encoding="utf-8")


def _var_lines(plan: Plan) -> list[str]:
    """Frequencia e fase vindas do codigo (projetos sem elas ficam iguais a antes)."""
    out = []
    nf = sum(1 for v in plan.pwmtim.values() if v.get("fvar"))
    if nf:
        out.append(f"#define P2M_NUM_FVAR {nf}   /* timers com a frequencia vinda do codigo */")
    ph = [t for t, v in plan.pwmtim.items() if v.get("phase")]
    if ph:
        out.append(f"#define P2M_PHASE_TIM {ph[0]}   /* saidas de 50 % com fase vinda do codigo */")
    return out


def tim1_bdtr(plan: Plan) -> tuple[int, list[str]] | None:
    """Valor do TIM1_BDTR (tempo morto, break, repouso, trava) ou None se o projeto nao usa.

    Retorna (DTG, nomes dos bits CMSIS). OSSI: desarmada/break, CHx e CHxN vao ao nivel de
    repouso (OISx = 0, chaves desligadas) em vez de ficarem soltos. LOCK 2: tempo morto,
    break e polaridades ficam travados ate reiniciar (codigo errado nao os muda).
    """
    dead = plan.pwmtim.get("TIM1", {}).get("dead")
    if not dead and not plan.brk:
        return None
    bits = ["TIM_BDTR_OSSI", "TIM_BDTR_LOCK_1"]
    if plan.brk:
        bits.append("TIM_BDTR_BKE")
        if plan.brk["high"]:
            bits.append("TIM_BDTR_BKP")
    return (dead["dtg"] if dead else 0), bits


def _tim1_lines(plan: Plan) -> list[str]:
    out = []
    npwm = [p for p in plan.pwm if p.get("npin")]
    if npwm:
        out.append(f"#define P2M_NUM_PWMN {len(npwm)}   /* saidas complementares (CHxN) */")
    bd = tim1_bdtr(plan)
    if bd:
        dtg, bits = bd
        dead = plan.pwmtim.get("TIM1", {}).get("dead")
        what = [f"tempo morto {dead['s'] * 1e6:.4g} us ({dead['ticks']} contagens)" if dead
                else "sem tempo morto"]
        if plan.brk:
            what.append(f"break em {plan.brk['pin']} ativo em nivel {plan.brk['level']}")
        out.append(f"/* TIM1: {', '.join(what)}; repouso em 0; trava LOCK 2 */")
        out.append(f"#define P2M_TIM1_BDTR (0x{dtg:02X}u | {' | '.join(bits)})")
    if plan.brk:
        br = plan.brk
        bp, bn = _port_pin(br["pin"])
        out += ["#define P2M_BRK 1", f"#define P2M_BRK_PORT {bp}", f"#define P2M_BRK_PIN {bn}u",
                f"#define P2M_BRK_AF {br['af']}u", f"#define P2M_BRK_HIGH {int(br['high'])}",
                f"#define P2M_BRK_PULL {br['pull']}u   /* {br['res']} */",
                f"#define P2M_BRK_NAME {_cstr(br['pin'])}"]
    return out


def _clock_lines(fam: str, b: dict, c: dict, sysclk: int) -> list[str]:
    """Macros de clock e do ADC, que mudam de uma familia para outra."""
    if fam == "stm32f1":
        # HSE (cristal) x PLLMUL; ADC no maximo 14 MHz (prescaler no RCC)
        adcpre = {2: 0, 4: 1, 6: 2, 8: 3}[c["adc_div"]]
        return [
            "#define P2M_ADC_SMP 3u   /* 28,5 ciclos de amostragem */",  # mudou? ajuste generator._adc_timing
            f"#define P2M_SYSCLK_HZ {sysclk}u",
            f"#define P2M_FLASH_WS {c['flash_ws']}u",
            f"#define P2M_CFGR_CLOCK (RCC_CFGR_PLLSRC | ({c['pll_mul'] - 2}u << RCC_CFGR_PLLMULL_Pos) | "
            f"({_ppre(c['apb1_div'])}u << RCC_CFGR_PPRE1_Pos) | "
            f"({_ppre(c['apb2_div'])}u << RCC_CFGR_PPRE2_Pos) | ({adcpre}u << RCC_CFGR_ADCPRE_Pos))",
        ]
    vos = 2 if b["sysclk_mhz"] <= 84 else 3
    return [
        "#define P2M_ADC_SMP 3u   /* 56 ciclos de amostragem */",  # mudou? ajuste generator._adc_timing
        f"#define P2M_SYSCLK_HZ {sysclk}u",
        f"#define P2M_PLL_M {c['pll_m']}u", f"#define P2M_PLL_N {c['pll_n']}u",
        f"#define P2M_PLL_P_BITS {_pll_p_bits(c['pll_p'])}u", f"#define P2M_PLL_Q {c['pll_q']}u",
        f"#define P2M_FLASH_WS {c['flash_ws']}u",
        f"#define P2M_PWR_VOS ({vos}u << PWR_CR_VOS_Pos)",
        f"#define P2M_CFGR_PRESCALERS (({_ppre(c['apb1_div'])}u << RCC_CFGR_PPRE1_Pos) | "
        f"({_ppre(c['apb2_div'])}u << RCC_CFGR_PPRE2_Pos))",
    ]


# ---------------------------------------------------------------- E/S

def _emit_io(plan: Plan, out: Path):
    def arr(ctype, name, rows, dummy):
        body = ",\n    ".join(rows) if rows else dummy
        return f"const {ctype} {name}[] = {{\n    {body}\n}};\n"

    pp = _port_pin
    lim = lambda v, d: d if v is None else _cfloat(v)
    ain = [f"{{{pp(a['pin'])[0]}, {pp(a['pin'])[1]}, {a['ch']}, {a['sig'].flat}, "
           f"{_cfloat(a['scale'])}, {_cfloat(a['offset'])}, "
           f"{lim(a.get('lim_lo'), '-3.0e38f')}, {lim(a.get('lim_hi'), '3.0e38f')}}}"
           f"  /* {a['pin']} -> {a['sig'].name} */" for a in plan.ain]
    din = [f"{{{pp(d['pin'])[0]}, {pp(d['pin'])[1]}, {d['sig'].flat}, {d['invert']}, "
           f"{d['pull']}}}  /* {d['pin']} -> {d['sig'].name} */" for d in plan.din]
    tim = [f"{{{t}, {v['arr']}u, {int(v['center'])}}}" for t, v in plan.pwmtim.items()]
    pwm = [f"{{{p['timer']}, {p['ch']}, {pp(p['pin'])[0]}, {pp(p['pin'])[1]}, {p['af']}, "
           f"{p['sig'].flat}, {_cfloat(p['lo'])}, {_cfloat(p['hi'])}}}  /* {p['sig'].name} -> {p['pin']} */"
           for p in plan.pwm]
    dout = [f"{{{pp(d['pin'])[0]}, {pp(d['pin'])[1]}, {d['sig'].flat}, {_cfloat(d['thr'])}}}"
            f"  /* {d['sig'].name} -> {d['pin']} */" for d in plan.dout]
    pwmn = [f"{{{p['timer']}, {p['ch']}, {pp(p['npin'])[0]}, {pp(p['npin'])[1]}, {p['naf']}}}"
            f"  /* {p['sig'].name} -> {p['npin']} (complementar de {p['pin']}) */"
            for p in plan.pwm if p.get("npin")]
    clean = lambda s: _cstr(s.replace("|", "/").replace(",", ";"))
    io = ["/* gerado por plecs2mcu - nao edite */", '#include "p2m_hw.h"', "#include <stddef.h>", "",
          arr("p2m_ain_t", "p2m_ain", ain, "{0}"),
          arr("p2m_din_t", "p2m_din", din, "{0}"),
          arr("p2m_pwmtim_t", "p2m_pwmtim", tim, "{0}"),
          arr("p2m_pwm_t", "p2m_pwm", pwm, "{0}")]
    if pwmn:     # so existe com PWM complementar (projetos sem ele ficam iguais a antes)
        io.append(arr("p2m_pwmn_t", "p2m_pwmn", pwmn, "{0}"))
    clk = plan.board["timer_clk_mhz"] * 1e6
    flat = lambda s: s.flat if s else "P2M_PWMIN_NONE"
    pwmin = [f"{{{q['timer']}, {q['ch']}, {pp(q['pin'])[0]}, {pp(q['pin'])[1]}, {q['af']}, {q['pull']}, {q['invert']}, {q['vary']}, "
             f"{flat(q['duty'])}, {flat(q['frequencia'])}, {q['psc']}u, {q['top']}u, {round(plan.ts / q['tick'])}u, "
             f"{_cfloat(1 / q['tick'])}}}  /* {q['pin']} -> "
             f"{', '.join(x.name for x in (q['duty'], q['frequencia']) if x)} */" for q in plan.pwmin]
    if pwmin:    # idem: so com PWM de fora
        io.append(arr("p2m_pwmin_t", "p2m_pwmin", pwmin, "{0}"))
    fvar = [f"{{{t}, {v['fvar']['sig'].flat}, {v['fvar']['sub']}, {v['arr']}u, {_cfloat(clk / v['fvar']['div'])}, "
            f"{_cfloat(v['fvar']['lo'])}, {_cfloat(v['fvar']['hi'])}}}  /* {v['fvar']['sig'].name} (Hz) */"
            for t, v in plan.pwmtim.items() if v.get("fvar")]
    if fvar:     # idem: so com frequencia vinda do codigo
        io.append(arr("p2m_fvar_t", "p2m_fvar", fvar, "{0}"))
    io += [arr("p2m_dout_t", "p2m_dout", dout, "{0}"),
           arr("char * const", "p2m_u_names", [clean(s.name) for s in plan.u], '""'),
           arr("char * const", "p2m_y_names", [clean(s.name) for s in plan.y], '""'),
           arr("uint8_t", "p2m_uvis", [f"{s.flat}  /* {s.name} */" for s in plan.panel_inputs()], "0")]
    (out / "p2m_io.c").write_text("\n".join(io), encoding="utf-8")


# ------------------------------------------------------------- C-Script

def _emit_cscript(plan: Plan, b: Block, out: Path):
    cs, k = b.cs, b.cs_index
    win, wout = cs.widths("NumInputs"), cs.widths("NumOutputs")
    nx = cs.num_disc_states

    def offs(ws):
        o, acc = [], 0
        for w in ws:
            o.append(acc); acc += w
        return o

    src = [f"/* gerado por plecs2mcu a partir do C-Script '{cs.path}' (bloco {b.name}) - nao edite */",
           f"#define CS_U (p2m_u + {b.u_off})", f"#define CS_Y (p2m_y + {b.y_off})",
           f"#define CS_NUM_IN_TERMINALS {len(win)}", f"#define CS_NUM_OUT_TERMINALS {len(wout)}",
           f"#define CS_NUM_DISC_STATES {nx}", f"#define CS_NUM_PARAMS {len(b.params)}",
           '#include "p2m_cscript.h"', "",
           f"static P2M_UNUSED float cs_x[{max(nx, 1)}];",
           f"static P2M_UNUSED const int cs_in_off[] = {{{', '.join(map(str, offs(win)))}}};",
           f"static P2M_UNUSED const int cs_in_w[] = {{{', '.join(map(str, win))}}};",
           f"static P2M_UNUSED const int cs_out_off[] = {{{', '.join(map(str, offs(wout)))}}};",
           f"static P2M_UNUSED const int cs_out_w[] = {{{', '.join(map(str, wout))}}};"]
    for j, vals in enumerate(b.params):
        # em RAM e global: o painel pode mudar o valor com a placa rodando
        src.append(f"float p2m_cs{k}_p{j}[] = {{{', '.join(_cfloat(v) for v in vals)}}};")
    src.append("static P2M_UNUSED const float * const cs_param[] = {" +
               (", ".join(f"p2m_cs{k}_p{j}" for j in range(len(b.params))) or "0") + "};")
    src.append("static P2M_UNUSED const int cs_param_n[] = {" +
               (", ".join(str(len(v)) for v in b.params) or "0") + "};")
    src.append("")

    def section(key, label):
        code = (cs.code.get(key, "") or "").replace("\r\n", "\n")
        return f'#line 1 "C-Script {b.name} [{label}]"\n{code}\n'

    src.append(section("Declarations", "Declarations"))
    for fn, key, label in (("start", "StartFcn", "Start"), ("output", "OutputFcn", "Output"),
                           ("update", "UpdateFcn", "Update"),
                           ("terminate", "TerminateFcn", "Terminate")):
        # o Start roda de novo a cada vez que a placa arma: estados discretos voltam a 0
        pre = (f"    for (int i = 0; i < {max(nx, 1)}; i++) cs_x[i] = 0.0f;\n"
               if fn == "start" else "")
        src.append(f"void p2m_cs{k}_{fn}(void)\n{{\n{pre}{section(key, label)}}}\n")
    (out / f"cscript_{k}.c").write_text("\n".join(src), encoding="utf-8")


# ------------------------------------------------------ cola dos blocos

def _coder_input(b: Block, j: int) -> str:
    p, v = b.coder.inputs[j], f"p2m_u[{b.u_off + j}]"
    if p.ctype == "bool":
        v = f"({v} > 0.5f)"
    elif p.ctype != "float":
        v = f"({p.ctype})({v})"
    return f"    {b.coder.base}_U.{p.cexpr} = {v};"


def _step_block(plan: Plan, b: Block, links: dict) -> list[str]:
    """Bloco que roda uma vez por periodo."""
    out = [f"    /* ---- bloco {b.name} ({'C-Script' if b.kind == 'cscript' else 'PLECS Coder'}) */"]
    for dst, s in links.get(id(b), []):
        out.append(f"    p2m_u[{dst.flat}] = p2m_y[{s.flat}];   /* {s.name} -> {dst.name} */")
    if b.kind == "cscript":
        return out + [f"    p2m_cs{b.cs_index}_output();", f"    p2m_cs{b.cs_index}_update();"]
    base, m = b.coder.base, b.coder
    out += [_coder_input(b, j) for j in range(len(m.inputs))]
    out.append(f"    {base}_step();")
    out += [f"    p2m_y[{b.y_off + j}] = (float){base}_Y.{p.cexpr};" for j, p in enumerate(m.outputs)]
    return out + [f"    if ({base}_errorStatus) p2m_fault({base}_errorStatus);"]


def _groups(plan: Plan) -> list[list[Block]]:
    """Blocos vizinhos com os mesmos pontos por periodo andam juntos, no mesmo laco."""
    groups: list[list[Block]] = []
    for k in plan.order:
        b = plan.blocks[k]
        if groups and b.sub > 1 and groups[-1][0].sub == b.sub:
            groups[-1].append(b)
        else:
            groups.append([b])
    return groups


def _fine_group(plan: Plan) -> list[Block] | None:
    """O laco que grava a captura fina: um so, o ultimo com o maior numero de pontos."""
    return next((g for g in reversed(_groups(plan)) if g[0].sub > 1 and g[0].sub == plan.points), None)


def _fine_signals(plan: Plan) -> list[tuple[int, int]]:
    """Saidas que a captura fina guarda ponto a ponto: (posicao no registro, canal do osciloscopio)."""
    first, group = len(plan.panel_inputs()), _fine_group(plan) or []
    ys = [b.y_off + j for b in group for j in range(len(b.coder.outputs))]
    return [(i, first + y) for i, y in enumerate(ys) if first + y < _scope_channels(plan)]


def _scope_channels(plan: Plan) -> int:
    return max(1, min(len(plan.panel_inputs()) + len(plan.y), 8))


def _step_points(plan: Plan, group: list[Block], links: dict, fine: bool) -> list[str]:
    """Circuito calculado varias vezes por periodo.

    As entradas ficam paradas durante o periodo. Para o resto do programa (controle, pinos, painel)
    valem as saidas do PRIMEIRO ponto, o do inicio do periodo: e o instante em que um ADC sincronizado
    amostraria, e o mesmo que o PLECS entrega a um bloco com o periodo da tarefa. As saidas de todos os
    pontos ficam em p2m_rec (o do laco `fine` e lido pela captura fina do osciloscopio).
    """
    n = group[0].sub
    inside = {id(b) for b in group}
    before, loop, keep = [], [], []
    for b in group:
        base, m, fast = b.coder.base, b.coder, set()
        for dst, s in links.get(id(b), []):
            ln = f"    p2m_u[{dst.flat}] = p2m_y[{s.flat}];   /* {s.name} -> {dst.name} */"
            if id(s.block) in inside:          # vem de outro circuito do mesmo laco: muda a cada ponto
                fast.add(dst.flat - b.u_off)
                loop.append("    " + ln)
            else:
                before.append(ln)
        for j in range(len(m.inputs)):
            loop.append("    " + _coder_input(b, j)) if j in fast else before.append(_coder_input(b, j))
        loop.append(f"        {base}_step();")
        for j, p in enumerate(m.outputs):
            loop.append(f"        *p2m_r++ = p2m_y[{b.y_off + j}] = (float){base}_Y.{p.cexpr};")
            keep.append(b.y_off + j)
    rec, ny, rep = "p2m_fine_rec" if fine else "p2m_rec", len(keep), plan.fast.get(group[0].name)
    out = ["    {"] if fine else ["    {", f"    static float p2m_rec[{n * ny}];     /* saidas de cada ponto */"]
    out += [f"    /* ---- {', '.join(b.name for b in group)} (PLECS Coder): {n} pontos por periodo, um a cada "
            f"{plan.ts / n * 1e6:g} us */"]
    if len(group) == 1 and rep and rep.one_loop:
        # codigo enxugado: os pontos numa chamada so, com o circuito nos registradores
        out += before + [f"    {group[0].coder.base}_points({n}, {rec});"]
    else:
        out += before + [f"    float *p2m_r = {rec};", f"    for (int p2m_k = 0; p2m_k < {n}; p2m_k++) {{", *loop, "    }"]
    out += [f"    p2m_y[{y}] = {rec}[{i}];" for i, y in enumerate(keep)]
    out += [f"    if ({b.coder.base}_errorStatus) p2m_fault({b.coder.base}_errorStatus);" for b in group]
    return out + ["    }"]


def _emit_model(plan: Plan, out: Path):
    nu, ny = len(plan.u), len(plan.y)
    src = ["/* gerado por plecs2mcu: executa os blocos na ordem das ligacoes - nao edite */",
           "#include <stdint.h>", "#include <stdbool.h>", '#include "p2m_config.h"']
    for b in plan.blocks:
        if b.kind == "coder":
            src.append(f'#include "{b.coder.base}.h"')
    src += ["", "void p2m_fault(const char *msg);",
            f"float p2m_u[{max(nu, 1)}];", f"float p2m_y[{max(ny, 1)}];", "float p2m_time;", ""]
    for b in plan.blocks:
        if b.sub > 1 and b.name in plan.fast and plan.fast[b.name].one_loop:
            src.append(f"void {b.coder.base}_points(int n, float *rec);")
        if b.kind == "cscript":
            k = b.cs_index
            src.append(f"void p2m_cs{k}_start(void); void p2m_cs{k}_output(void); "
                       f"void p2m_cs{k}_update(void); void p2m_cs{k}_terminate(void);")
    src.append("")

    # saidas da rodada anterior nao podem entrar no 1o passo (laco entre blocos usa o passo anterior)
    start = [f"    for (int i = 0; i < {ny}; i++) p2m_y[i] = 0.0f;"] if ny else []
    for b in plan.blocks:
        if b.kind == "cscript":
            start.append(f"    p2m_cs{b.cs_index}_start();")
        else:
            base = b.coder.base
            arg = "0.0f" if b.coder.init_arg else ""
            start.append(f"    {base}_initialize({arg});")
            start.append(f"    if ({base}_errorStatus) p2m_fault({base}_errorStatus);")
    src += ["void p2m_model_start(void)", "{", *start, "}", ""]

    links_by_block = {}
    for dst, srcsig in plan.links:
        links_by_block.setdefault(id(dst.block), []).append((dst, srcsig))
    step = []
    fine = _fine_group(plan)
    for g in _groups(plan):
        step += (_step_points(plan, g, links_by_block, bool(fine) and g[0] is fine[0]) if g[0].sub > 1
                 else _step_block(plan, g[0], links_by_block))
    if plan.points:
        sig = _fine_signals(plan) or [(0, 0)]
        ny = sum(len(b.coder.outputs) for b in fine)
        src += ["/* captura fina do osciloscopio: saidas do circuito em cada ponto do periodo */",
                f"float p2m_fine_rec[{plan.points * ny}];",
                f"const unsigned char p2m_fine_from[] = {{{', '.join(str(i) for i, _ in sig)}}};",
                f"const unsigned char p2m_fine_ch[] = {{{', '.join(str(c) for _, c in sig)}}};", ""]
    src += ["void p2m_model_step(void)", "{", *step, "}", ""]

    term = []
    for b in plan.blocks:
        term.append(f"    p2m_cs{b.cs_index}_terminate();" if b.kind == "cscript"
                    else f"    {b.coder.base}_terminate();")
    src += ["void p2m_model_terminate(void)", "{", *term, "}", ""]

    params = tunable_params(plan)
    for b in plan.blocks:
        if b.kind == "cscript":
            for j in range(len(b.params)):
                src.append(f"extern float p2m_cs{b.cs_index}_p{j}[];")
    src.append("/* parametros que o painel pode mudar ao vivo (comando P) */")
    src.append("float * const p2m_param_ptr[] = {" +
               (", ".join(p["ref"] for p in params) or "0") + "};")
    src.append("const char * const p2m_param_names[] = {" +
               (", ".join(_cstr(p["name"]) for p in params) or '""') + "};")
    src.append("")
    (out / "p2m_model.c").write_text("\n".join(src), encoding="utf-8")
