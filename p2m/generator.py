"""Gera o projeto de firmware: C-Script do PLECS + E/S da placa escolhida."""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .plecs_reader import CScript, find_cscripts

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """Erro de configuracao com mensagem amigavel em portugues."""


@dataclass
class Signal:
    flat: int          # indice no vetor achatado
    terminal: int
    index: int
    name: str


@dataclass
class Plan:
    board: dict
    cs: CScript
    ts: float
    task_arr: int
    u: list[Signal]
    y: list[Signal]
    ain: list = field(default_factory=list)
    din: list = field(default_factory=list)
    pwm: list = field(default_factory=list)
    pwmtim: dict = field(default_factory=dict)   # nome -> {arr, center}
    dout: list = field(default_factory=list)
    params: list = field(default_factory=list)   # lista de listas de float
    warnings: list = field(default_factory=list)


# ---------------------------------------------------------------- carga

def load_board(name: str) -> dict:
    p = ROOT / "boards" / f"{name}.json"
    if not p.exists():
        avail = ", ".join(sorted(x.stem for x in (ROOT / "boards").glob("*.json")))
        raise ConfigError(f"Placa '{name}' nao encontrada. Placas disponiveis: {avail}")
    return json.loads(p.read_text(encoding="utf-8"))


def pick_cscript(model: Path, wanted: str | None) -> CScript:
    if not model.exists():
        raise ConfigError(f"Modelo nao encontrado: {model}")
    found = find_cscripts(model)
    if not found:
        raise ConfigError("Nenhum bloco C-Script encontrado no modelo.")
    if wanted:
        for c in found:
            if c.path == wanted or c.name == wanted:
                return c
        lst = "\n  ".join(c.path for c in found)
        raise ConfigError(f"C-Script '{wanted}' nao encontrado. Existem:\n  {lst}")
    if len(found) > 1:
        lst = "\n  ".join(c.path for c in found)
        raise ConfigError("O modelo tem mais de um C-Script; diga qual usar com "
                          f"\"cscript\" no projeto:\n  {lst}")
    return found[0]


# ------------------------------------------------------------- utilidades

def _pin_name(board: dict, pin: str) -> str:
    pin = pin.strip().upper()
    pin = board.get("connectors", {}).get(pin, pin)
    if not re.fullmatch(r"P[A-H]\d{1,2}", pin):
        raise ConfigError(f"Pino '{pin}' invalido. Use nomes como PA0 ou A0/D7.")
    return pin


def _port_pin(pin: str):
    return f"GPIO{pin[1]}", int(pin[2:])


def _signals(widths: list[int], prefix: str) -> list[Signal]:
    out, k = [], 0
    for t, w in enumerate(widths):
        for i in range(w):
            nm = f"{prefix}{t}" if (len(widths) == 1 and w == 1) else f"{prefix}{t}.{i}"
            out.append(Signal(k, t, i, nm))
            k += 1
    return out


def _find_signal(sigs: list[Signal], spec, kind: str) -> Signal:
    if isinstance(spec, int):
        t, i = spec, 0
    elif isinstance(spec, (list, tuple)) and len(spec) == 2:
        t, i = int(spec[0]), int(spec[1])
    else:
        raise ConfigError(f"'sinal' de {kind} deve ser um numero (terminal) ou [terminal, indice].")
    for s in sigs:
        if s.terminal == t and s.index == i:
            return s
    raise ConfigError(f"O C-Script nao tem {kind} no terminal {t}, indice {i}.")


def param_exprs(cs: CScript) -> list[str]:
    """Expressoes do campo 'Parameters' do C-Script, separadas por virgula de topo."""
    text = cs.params.get("Parameters", "").strip()
    if not text:
        return []
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur); cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts]


def numeric_param(raw: str) -> list[float] | None:
    nums = raw.strip("[]").replace(",", " ").replace(";", " ").split()
    try:
        return [float(x) for x in nums]
    except ValueError:
        return None


def _eval_params(cs: CScript, user: dict) -> list[list[float]]:
    out = []
    for raw in param_exprs(cs):
        if raw in user and user[raw] not in (None, ""):
            v = user[raw]
            vals = numeric_param(v) if isinstance(v, str) else \
                [float(x) for x in (v if isinstance(v, list) else [v])]
            if vals is None:
                raise ConfigError(f"O valor informado para o parametro '{raw}' nao e numerico: {v}")
            out.append(vals)
            continue
        vals = numeric_param(raw)
        if vals is not None:
            out.append(vals)
        else:
            raise ConfigError(
                f"O parametro '{raw}' do C-Script depende do PLECS. Informe o valor no "
                f"projeto, por exemplo: \"parametros\": {{\"{raw}\": 1.0}}")
    return out


# ------------------------------------------------------------------ plano

def make_plan(proj: dict, proj_dir: Path) -> Plan:
    board = load_board(proj.get("placa", "nucleo_f401re"))
    model = (proj_dir / proj["modelo"]).resolve()
    cs = pick_cscript(model, proj.get("cscript"))

    if cs.num_cont_states or cs.num_zc:
        raise ConfigError(
            "Este C-Script usa estados continuos ou zero-crossings, que so existem na "
            "simulacao. Reescreva-o em tempo discreto (DiscState) para rodar no micro.")

    ts = proj.get("periodo") or cs.sample_time
    if not ts:
        raise ConfigError("Nao consegui ler o 'Sample time' do C-Script. Informe "
                          "\"periodo\": 1e-4 (em segundos) no projeto.")
    clk = board["timer_clk_mhz"] * 1e6
    counts = clk * ts
    arr = round(counts) - 1
    if arr < 50 or abs(counts - round(counts)) / counts > 1e-6:
        raise ConfigError(f"O periodo {ts:g}s nao e exato com o clock de {clk/1e6:g} MHz "
                          f"({counts:.3f} contagens). Escolha um periodo multiplo de "
                          f"{1/clk*1e9:.3f} ns ou maior que {51/clk*1e6:.2f} us.")

    u = _signals(cs.widths("NumInputs"), "u")
    y = _signals(cs.widths("NumOutputs"), "y")
    plan = Plan(board, cs, ts, arr, u, y)
    plan.params = _eval_params(cs, proj.get("parametros", {}))

    used: dict[str, str] = {}

    def claim(pin, who):
        if pin in board.get("reserved", {}):
            raise ConfigError(f"{who}: o pino {pin} esta reservado ({board['reserved'][pin]}).")
        if pin in used:
            raise ConfigError(f"{who}: o pino {pin} ja esta em uso por {used[pin]}.")
        used[pin] = who

    for e in proj.get("entradas", []):
        s = _find_signal(u, e.get("sinal", 0), "entrada")
        who = f"entrada {s.name}"
        pin = _pin_name(board, e["pino"])
        claim(pin, who)
        fn = e.get("funcao", "analogica")
        if fn == "analogica":
            if pin not in board["analog_in"]:
                ok = ", ".join(board["analog_in"])
                raise ConfigError(f"{who}: {pin} nao tem ADC. Pinos analogicos: {ok}")
            plan.ain.append(dict(pin=pin, ch=board["analog_in"][pin], sig=s,
                                 scale=float(e.get("escala", 1.0)),
                                 offset=float(e.get("offset", 0.0))))
        elif fn == "digital":
            pull = {"nenhum": 0, "pull-up": 1, "pull-down": 2}[e.get("resistor", "nenhum")]
            plan.din.append(dict(pin=pin, sig=s, invert=int(bool(e.get("invertido"))), pull=pull))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use analogica ou digital).")
    if len(plan.ain) > 4:
        raise ConfigError("O STM32F4 le no maximo 4 entradas analogicas sincronizadas "
                          "(grupo injetado do ADC). Reduza para 4.")

    for o in proj.get("saidas", []):
        s = _find_signal(y, o.get("sinal", 0), "saida")
        who = f"saida {s.name}"
        pin = _pin_name(board, o["pino"])
        claim(pin, who)
        fn = o.get("funcao", "pwm")
        if fn in ("pwm", "analogica"):
            if fn == "analogica" and board.get("has_dac"):
                plan.warnings.append(f"{who}: placa tem DAC, mas o gerador ainda usa PWM+RC.")
            if pin not in board["pwm_out"]:
                ok = ", ".join(board["pwm_out"])
                raise ConfigError(f"{who}: {pin} nao tem PWM. Pinos com PWM: {ok}")
            info = board["pwm_out"][pin]
            if info["timer"] == board["task_timer"]:
                raise ConfigError(f"{who}: {info['timer']} e usado para o relogio da tarefa.")
            freq = float(o.get("freq_pwm", 20000))
            center = o.get("portadora", "triangular" if fn == "pwm" else "dente") == "triangular"
            div = 2 if center else 1
            parr = round(clk / freq / div) - (0 if center else 1)
            prev = plan.pwmtim.get(info["timer"])
            if prev and (prev["arr"], prev["center"]) != (parr, center):
                raise ConfigError(f"{who}: {info['timer']} ja foi configurado com outra "
                                  "frequencia/portadora por outra saida do mesmo timer.")
            plan.pwmtim[info["timer"]] = dict(arr=parr, center=center)
            if fn == "analogica":
                lo, hi = o.get("faixa", [0.0, board["adc_vref"]])
            else:
                lo, hi = o.get("faixa", [0.0, 1.0])
            plan.pwm.append(dict(pin=pin, sig=s, timer=info["timer"], ch=info["ch"],
                                 af=info["af"], lo=float(lo), hi=float(hi), fn=fn, freq=freq))
        elif fn == "digital":
            plan.dout.append(dict(pin=pin, sig=s, thr=float(o.get("limiar", 0.5))))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use pwm, analogica ou digital).")

    mapped_u = {a["sig"].flat for a in plan.ain} | {d["sig"].flat for d in plan.din}
    for s in u:
        if s.flat not in mapped_u:
            plan.warnings.append(f"entrada {s.name} nao esta ligada a nenhum pino: fica em 0.")
    led = board.get("led")
    plan.led = led if led and led not in used else None
    return plan


# --------------------------------------------------------------- emissao

def _cfloat(v: float) -> str:
    return repr(float(v)) + "f"


def _pll_p_bits(p: int) -> int:
    return {2: 0, 4: 1, 6: 2, 8: 3}[p]


def _ppre(div: int) -> int:
    return {1: 0, 2: 4, 4: 5, 8: 6, 16: 7}[div]


def emit(plan: Plan, out: Path, model_name: str, force_float: bool, on_overrun_stop: bool):
    b, c = plan.board, plan.board["clock"]
    out.mkdir(parents=True, exist_ok=True)
    nu, ny = len(plan.u), len(plan.y)
    nx = plan.cs.num_disc_states
    np_ = len(plan.params)
    sysclk = int(b["sysclk_mhz"] * 1e6)
    apb1 = int(c["apb1_mhz"] * 1e6)
    uart = b["uart"]
    vos = 2 if b["sysclk_mhz"] <= 84 else 3
    # osciloscopio: ate 8 sinais, buffer de ~8 KB (cabe em qualquer F4; ~0,4 s a 115200 baud)
    scope_ch = max(1, min(nu + ny, 8))
    scope_n = min(500, 8192 // (4 * scope_ch))

    def portpin(pin):
        p, n = _port_pin(pin)
        return p, n

    tx_p, tx_n = portpin(uart["tx"])
    rx_p, rx_n = portpin(uart["rx"])
    lines = [
        "/* gerado por plecs2mcu - nao edite */",
        "#ifndef P2M_CONFIG_H", "#define P2M_CONFIG_H",
        f'#define P2M_MODEL_NAME "{model_name}"',
        f'#define P2M_BOARD_NAME "{b["name"]}"',
        f"#define P2M_TS {_cfloat(plan.ts)}",
        f"#define P2M_TASK_ARR {plan.task_arr}u",
        f"#define P2M_FORCE_FLOAT {int(force_float)}",
        f"#define P2M_ON_OVERRUN_STOP {int(on_overrun_stop)}",
        f"#define P2M_NUM_IN_TERMINALS {len(plan.cs.widths('NumInputs'))}",
        f"#define P2M_NUM_OUT_TERMINALS {len(plan.cs.widths('NumOutputs'))}",
        f"#define P2M_NUM_U {nu}", f"#define P2M_NUM_Y {ny}",
        f"#define P2M_NUM_DISC_STATES {nx}",
        f"#define P2M_NUM_PARAMS {np_}",
        f"#define P2M_NUM_AIN {len(plan.ain)}", f"#define P2M_NUM_DIN {len(plan.din)}",
        f"#define P2M_NUM_PWM {len(plan.pwm)}", f"#define P2M_NUM_PWMTIM {len(plan.pwmtim)}",
        f"#define P2M_NUM_DOUT {len(plan.dout)}",
        f"#define P2M_SCOPE_CH {scope_ch}u   /* canais do osciloscopio: u... depois y... */",
        f"#define P2M_SCOPE_N {scope_n}u    /* amostras por captura */",
        f"#define P2M_ADC_VREF {_cfloat(b['adc_vref'])}",
        f"#define P2M_ADC_FULL {_cfloat(2 ** b['adc_bits'] - 1)}",
        "#define P2M_ADC_SMP 3u   /* 56 ciclos de amostragem */",
        f"#define P2M_SYSCLK_HZ {sysclk}u",
        f"#define P2M_PLL_M {c['pll_m']}u", f"#define P2M_PLL_N {c['pll_n']}u",
        f"#define P2M_PLL_P_BITS {_pll_p_bits(c['pll_p'])}u", f"#define P2M_PLL_Q {c['pll_q']}u",
        f"#define P2M_FLASH_WS {c['flash_ws']}u",
        f"#define P2M_PWR_VOS ({vos}u << PWR_CR_VOS_Pos)",
        f"#define P2M_CFGR_PRESCALERS (({_ppre(c['apb1_div'])}u << RCC_CFGR_PPRE1_Pos) | "
        f"({_ppre(c['apb2_div'])}u << RCC_CFGR_PPRE2_Pos))",
        f"#define P2M_UART {uart['usart']}",
        f"#define P2M_UART_RCC_ENABLE() (RCC->APB1ENR |= RCC_APB1ENR_{uart['usart']}EN)",
        f"#define P2M_UART_TX_PORT {tx_p}", f"#define P2M_UART_TX_PIN {tx_n}u",
        f"#define P2M_UART_RX_PORT {rx_p}", f"#define P2M_UART_RX_PIN {rx_n}u",
        f"#define P2M_UART_AF {uart['af']}u",
        f"#define P2M_UART_BRR {round(apb1 / uart['baud'])}u",
    ]
    if plan.led:
        lp, ln = portpin(plan.led)
        lines += ["#define P2M_HAS_LED 1", f"#define P2M_LED_PORT {lp}", f"#define P2M_LED_PIN {ln}u"]
    else:
        lines += ["#define P2M_HAS_LED 0"]
    lines += ["#endif", ""]
    (out / "p2m_config.h").write_text("\n".join(lines), encoding="utf-8")

    # ---- tabelas de E/S
    def arr(ctype, name, rows, dummy):
        body = ",\n    ".join(rows) if rows else dummy
        return f"const {ctype} {name}[] = {{\n    {body}\n}};\n"

    ain = [f"{{{portpin(a['pin'])[0]}, {portpin(a['pin'])[1]}, {a['ch']}, {a['sig'].flat}, "
           f"{_cfloat(a['scale'])}, {_cfloat(a['offset'])}}}  /* {a['pin']} -> {a['sig'].name} */"
           for a in plan.ain]
    din = [f"{{{portpin(d['pin'])[0]}, {portpin(d['pin'])[1]}, {d['sig'].flat}, {d['invert']}, "
           f"{d['pull']}}}  /* {d['pin']} -> {d['sig'].name} */" for d in plan.din]
    tim = [f"{{{t}, {v['arr']}u, {int(v['center'])}}}" for t, v in plan.pwmtim.items()]
    pwm = [f"{{{p['timer']}, {p['ch']}, {portpin(p['pin'])[0]}, {portpin(p['pin'])[1]}, {p['af']}, "
           f"{p['sig'].flat}, {_cfloat(p['lo'])}, {_cfloat(p['hi'])}}}  /* {p['sig'].name} -> {p['pin']} */"
           for p in plan.pwm]
    dout = [f"{{{portpin(d['pin'])[0]}, {portpin(d['pin'])[1]}, {d['sig'].flat}, {_cfloat(d['thr'])}}}"
            f"  /* {d['sig'].name} -> {d['pin']} */" for d in plan.dout]
    io = ["/* gerado por plecs2mcu - nao edite */", '#include "p2m_hw.h"', "#include <stddef.h>", "",
          arr("p2m_ain_t", "p2m_ain", ain, "{0}"),
          arr("p2m_din_t", "p2m_din", din, "{0}"),
          arr("p2m_pwmtim_t", "p2m_pwmtim", tim, "{0}"),
          arr("p2m_pwm_t", "p2m_pwm", pwm, "{0}"),
          arr("p2m_dout_t", "p2m_dout", dout, "{0}"),
          arr("char * const", "p2m_u_names", [f'"{s.name}"' for s in plan.u], '""'),
          arr("char * const", "p2m_y_names", [f'"{s.name}"' for s in plan.y], '""')]
    (out / "p2m_io.c").write_text("\n".join(io), encoding="utf-8")

    # ---- C-Script
    cs = plan.cs
    win, wout = cs.widths("NumInputs"), cs.widths("NumOutputs")

    def offs(ws):
        o, acc = [], 0
        for w in ws:
            o.append(acc); acc += w
        return o

    src = ["/* gerado por plecs2mcu a partir do C-Script '" + cs.path + "' - nao edite */",
           '#include "p2m_cscript.h"', "",
           f"float p2m_u[{max(nu, 1)}];", f"float p2m_y[{max(ny, 1)}];",
           f"float p2m_x[{max(nx, 1)}];", "float p2m_time;",
           f"const int p2m_in_off[] = {{{', '.join(map(str, offs(win)))}}};",
           f"const int p2m_in_w[] = {{{', '.join(map(str, win))}}};",
           f"const int p2m_out_off[] = {{{', '.join(map(str, offs(wout)))}}};",
           f"const int p2m_out_w[] = {{{', '.join(map(str, wout))}}};"]
    for k, vals in enumerate(plan.params):
        src.append(f"static const float p2m_param{k}[] = {{{', '.join(_cfloat(v) for v in vals)}}};")
    src.append("const float * const p2m_param[] = {" +
               (", ".join(f"p2m_param{k}" for k in range(np_)) or "0") + "};")
    src.append("const int p2m_param_n[] = {" +
               (", ".join(str(len(v)) for v in plan.params) or "0") + "};")
    src.append("")

    def section(key, label):
        code = cs.code.get(key, "") or ""
        return f'#line 1 "C-Script {label}"\n{code}\n'

    src.append(section("Declarations", "[Declarations]"))
    for fn, key, label in (("p2m_cs_start", "StartFcn", "[Start]"),
                           ("p2m_cs_output", "OutputFcn", "[Output]"),
                           ("p2m_cs_update", "UpdateFcn", "[Update]"),
                           ("p2m_cs_terminate", "TerminateFcn", "[Terminate]")):
        src.append(f"void {fn}(void)\n{{\n{section(key, label)}}}\n")
    (out / "cscript_user.c").write_text("\n".join(src), encoding="utf-8")

    # ---- fontes estaticos
    fam = ROOT / "families" / b["family"]
    for f in fam.glob("*.[ch]"):
        shutil.copy2(f, out / f.name)
    shutil.copy2(ROOT / "runtime" / "p2m_cscript.h", out / "p2m_cscript.h")
