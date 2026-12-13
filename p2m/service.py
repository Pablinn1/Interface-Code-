"""Funcoes de alto nivel usadas pela linha de comando e pela interface."""
from __future__ import annotations

import json
from pathlib import Path

from .generator import (ROOT, ConfigError, Plan, emit, load_board, make_plan,
                        numeric_param, param_exprs)
from .plecs_reader import find_cscripts


# ------------------------------------------------------------------ placas

def list_boards() -> list[dict]:
    out = []
    for p in sorted((ROOT / "boards").glob("*.json")):
        b = json.loads(p.read_text(encoding="utf-8"))
        out.append(dict(id=p.stem, name=b["name"], mcu=b["mcu"], mhz=b["sysclk_mhz"]))
    return out


def describe_board(board_id: str) -> dict:
    """Pinos da placa ja classificados para a interface."""
    b = load_board(board_id)
    conn_of = {mcu: c for c, mcu in b.get("connectors", {}).items()}
    reserved = b.get("reserved", {})
    pins = set(conn_of) | set(b["analog_in"]) | set(b["pwm_out"])

    def sort_key(p):
        c = conn_of.get(p)
        if c:   # conectores Arduino primeiro: A0..A5, D2..D13
            return (0, c[0], int(c[1:]))
        return (1, p[1], int(p[2:]))

    out = []
    for p in sorted(pins, key=sort_key):
        pw = b["pwm_out"].get(p)
        out.append(dict(
            pin=p, conn=conn_of.get(p), reserved=reserved.get(p),
            adc=b["analog_in"].get(p),
            pwm=f"{pw['timer']} CH{pw['ch']}" if pw else None,
            pwm_timer=pw["timer"] if pw else None,
            led=p == b.get("led")))
    return dict(id=board_id, name=b["name"], mcu=b["mcu"], mhz=b["sysclk_mhz"],
                timer_mhz=b["timer_clk_mhz"], vref=b["adc_vref"], has_dac=b.get("has_dac", False),
                flash_kb=b["flash_kb"], ram_kb=b["ram_kb"], task_timer=b["task_timer"],
                max_ain=4, pins=out)


# ------------------------------------------------------------------ modelo

def _signal_names(widths: list[int], prefix: str) -> list[dict]:
    out = []
    for t, w in enumerate(widths):
        for i in range(w):
            nm = f"{prefix}{t}" if (len(widths) == 1 and w == 1) else f"{prefix}{t}.{i}"
            out.append(dict(terminal=t, index=i, name=nm))
    return out


def describe_model(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Arquivo nao encontrado: {path}")
    if path.suffix.lower() != ".plecs":
        raise ConfigError("Escolha um arquivo de modelo do PLECS (.plecs).")
    found = find_cscripts(path)
    if not found:
        raise ConfigError("Nenhum bloco C-Script encontrado neste modelo.")
    out = []
    for c in found:
        d = dict(path=c.path, name=c.name, ts=c.sample_time, problems=[])
        try:
            d["inputs"] = _signal_names(c.widths("NumInputs"), "u")
            d["outputs"] = _signal_names(c.widths("NumOutputs"), "y")
            d["disc_states"] = c.num_disc_states
            if c.num_cont_states or c.num_zc:
                d["problems"].append("usa estados continuos ou zero-crossings "
                                     "(so existem na simulacao)")
        except ValueError as e:
            d["inputs"], d["outputs"], d["disc_states"] = [], [], 0
            d["problems"].append(str(e))
        if not d["ts"]:
            d["problems"].append("o Sample time nao e um numero; informe o periodo")
        d["params"] = [dict(expr=p, value=numeric_param(p)) for p in param_exprs(c)]
        d["code"] = {k: v for k, v in c.code.items() if v and v.strip()}
        d["code_lines"] = sum(v.count("\n") + 1 for v in d["code"].values())
        out.append(d)
    return dict(path=str(path), name=path.stem, cscripts=out)


# --------------------------------------------------------------- projeto

def default_output(proj: dict) -> str:
    return proj.get("saida") or \
        f"build_{Path(proj['modelo']).stem}_{proj.get('placa', 'nucleo_f401re')}"


def prepare(proj: dict, proj_dir: Path) -> tuple[Plan, Path, str]:
    """Valida o projeto e gera o codigo. Retorna (plano, pasta de saida, nome)."""
    plan = make_plan(proj, proj_dir)
    out = proj_dir / default_output(proj)
    name = Path(proj["modelo"]).stem
    emit(plan, out, f"{name}/{plan.cs.path}", proj.get("forcar_float", True),
         proj.get("parar_se_estourar", True))
    return plan, out, name


def plan_summary(plan: Plan) -> dict:
    b = plan.board
    rows = []
    for a in plan.ain:
        rows.append(dict(sig=a["sig"].name, pin=a["pin"], dir="in",
                         desc=f"ADC canal {a['ch']}, escala {a['scale']:g}, offset {a['offset']:g}"))
    for d in plan.din:
        rows.append(dict(sig=d["sig"].name, pin=d["pin"], dir="in", desc="entrada digital"))
    for p in plan.pwm:
        kind = "tensão média (PWM + RC)" if p["fn"] == "analogica" else "PWM"
        rows.append(dict(sig=p["sig"].name, pin=p["pin"], dir="out",
                         desc=f"{kind}, {p['timer']} CH{p['ch']}, {p['freq']/1e3:g} kHz, "
                              f"faixa {p['lo']:g}..{p['hi']:g}"))
    for d in plan.dout:
        rows.append(dict(sig=d["sig"].name, pin=d["pin"], dir="out",
                         desc=f"saida digital (liga acima de {d['thr']:g})"))
    return dict(cscript=plan.cs.path, board=b["name"], ts=plan.ts,
                freq_khz=1 / plan.ts / 1e3, budget_us=plan.ts * 1e6,
                rows=rows, warnings=list(plan.warnings), led=plan.led)
