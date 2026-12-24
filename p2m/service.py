"""Funcoes de alto nivel usadas pela linha de comando e pela interface."""
from __future__ import annotations

import json
from pathlib import Path

from .coder_reader import coder_bases, find_codegen_folder, read_coder_folder
from .edition import SUFFIX
from .emitter import emit
from .generator import (DEAD_MAX_TICKS, ROOT, SYNC_DESC, ConfigError, Plan, _cs_names, project_path,
                        block_specs, complementary_pairs, freq_text, load_board, make_plan, pwm_in_pins,
                        numeric_param, param_exprs, pick_cscript)
from .plecs_reader import find_cscripts
from .plecs_vars import evaluate


# ------------------------------------------------------------------ placas

def list_boards() -> list[dict]:
    out = []
    for p in sorted((ROOT / "boards").glob("*.json")):
        b = json.loads(p.read_text(encoding="utf-8"))
        out.append(dict(id=p.stem, name=b["name"], mcu=b["mcu"], mhz=b["sysclk_mhz"],
                        datasheet=b.get("datasheet")))
    return out


def describe_board(board_id: str) -> dict:
    """Pinos da placa ja classificados para a interface."""
    b = load_board(board_id)
    conn_of = {mcu: c for c, mcu in b.get("connectors", {}).items()}
    reserved = dict(b.get("reserved", {}))
    uart = b["uart"]
    soft = {}                       # serial opcional: o pino pode ser usado (a serial desliga)
    if uart.get("optional"):
        for p in (uart["tx"], uart["rx"]):
            if p in reserved:
                soft[p] = reserved.pop(p)
    pwm_n, brk = b.get("pwm_out_n", {}), b.get("break_in", {})
    pairs = complementary_pairs(b)
    meas, own = pwm_in_pins(b), b.get("pwm_in", {})
    btn = b.get("button")
    pins = set(conn_of) | set(b["analog_in"]) | set(b["pwm_out"]) | set(pwm_n) | set(brk) | ({btn} - {None})

    def sort_key(p):
        c = conn_of.get(p)
        if c:   # conectores Arduino primeiro: A0..A5, D2..D13
            return (0, c[0], int(c[1:]))
        return (1, p[1], int(p[2:]))

    out = []
    for p in sorted(pins, key=sort_key):
        pw, n = b["pwm_out"].get(p), pwm_n.get(p)
        out.append(dict(
            pin=p, conn=conn_of.get(p), reserved=reserved.get(p), uart=soft.get(p),
            adc=b["analog_in"].get(p),
            pwm=f"{pw['timer']} CH{pw['ch']}" if pw else None,
            pwm_timer=pw["timer"] if pw else None,
            pwm_in=f"{meas[p]['timer']} CH{meas[p]['ch']}" if p in meas else None,
            pwm_in_free=p in own,                         # timer que nao tira nenhuma saida PWM
            pwm_n=pairs.get(p, []),                       # pinos que podem ser o CHxN deste
            n_of=f"{n['timer']} CH{n['ch']}N" if n else None,
            brk=f"{brk[p]['timer']} BKIN" if p in brk else None,
            button=p == btn,                              # so entrada: apertado, liga o pino ao GND
            led=p == b.get("led")))
    return dict(id=board_id, name=b["name"], mcu=b["mcu"], mhz=b["sysclk_mhz"],
                timer_mhz=b["timer_clk_mhz"], vref=b["adc_vref"], has_dac=b.get("has_dac", False),
                flash_kb=b["flash_kb"], ram_kb=b["ram_kb"], task_timer=b["task_timer"],
                max_ain=4, pins=out, family=b.get("family", "stm32f4"),
                fpu=bool(b.get("fpu")), ui=b.get("ui", {}),
                dead_max_us=DEAD_MAX_TICKS / b["timer_clk_mhz"])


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
        d["warnings"] = [] if d["ts"] else [
            f"Nao consegui ler o Sample time ('{c.params.get('Ts', '').strip()}'): vale o periodo digitado no passo 2."]
        d["params"] = [dict(expr=p, value=numeric_param(p), model=evaluate(p, c.vars)) for p in param_exprs(c)]
        d["code"] = {k: v for k, v in c.code.items() if v and v.strip()}
        d["code_lines"] = sum(v.count("\n") + 1 for v in d["code"].values())
        out.append(d)
    return dict(path=str(path), name=path.stem, cscripts=out)


# --------------------------------------------------------------- projeto

def list_coder(path: str | Path) -> list[dict]:
    """Subsistemas com codigo na pasta (dois do mesmo modelo saem na mesma pasta)."""
    folder = find_codegen_folder(path)
    subs = list(coder_bases(folder)) if folder.is_dir() else []
    return [describe_coder(folder, s) for s in subs] or [describe_coder(folder)]


def describe_coder(path: str | Path, sub: str | None = None, hint: str | None = None) -> dict:
    """Bloco do PLECS Coder (target Generic) para a interface."""
    folder = find_codegen_folder(path)
    m = read_coder_folder(folder, sub, hint)
    code = {}
    for f in m.c_files + m.h_files:
        if f.stem == m.base or f in m.cscript_files:
            code[f.name] = f.read_text(encoding="utf-8", errors="replace")
    errors = [p for p in m.problems if not p.startswith("aviso")]
    return dict(folder=str(folder), base=m.base, name=m.base or folder.name, ts=m.ts,
                float_type=m.float_type, inputs=[p.name for p in m.inputs],
                outputs=[p.name for p in m.outputs], files=[f.name for f in m.c_files + m.h_files],
                problems=errors, warnings=[p for p in m.problems if p.startswith("aviso")],
                code=code)


def default_output(proj: dict) -> str:
    if proj.get("saida"):             # na Lab, outro fim: nao escreve por cima da pasta da oficial
        return proj["saida"].rstrip("/\\") + SUFFIX
    first = block_specs(proj)[0]
    if first.get("tipo", "cscript") == "coder":
        stem = Path(first["pasta"]).name.removesuffix("_codegen")
    else:
        stem = Path(first["modelo"]).stem
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in stem)
    return f"build_{stem}_{proj.get('placa', 'nucleo_f401re')}{SUFFIX}"


def prepare(proj: dict, proj_dir: Path) -> tuple[Plan, Path]:
    """Valida o projeto e gera o codigo. Retorna (plano, pasta de saida)."""
    plan = make_plan(proj, proj_dir)
    out = proj_dir / default_output(proj)
    emit(plan, out, proj.get("forcar_float", True), proj.get("parar_se_estourar", True),
         proj.get("enxugar_coder", True))
    return plan, out


def fast_text(plan: Plan) -> list[tuple[str, str]]:
    """O que o programa fez com o codigo de cada circuito: [(bloco, texto)] (so depois de gerar)."""
    out = []
    for name, r in plan.fast.items():
        t = f"enxugado, mesmo resultado e bem mais rápido: {r.terms} contas" if r.changed else \
            "ficou como o PLECS escreveu"
        if r.changed and r.topologies > 1:
            t += f", {r.topologies} estados das chaves"
        out.append((name, t + (f" ({'; '.join(r.kept)})" if r.kept else "")))
    return out


def plan_summary(plan: Plan) -> dict:
    b = plan.board
    rows = []
    for a in plan.ain:
        desc = f"ADC canal {a['ch']}, escala {a['scale']:g}, offset {a['offset']:g}"
        lo, hi = a.get("lim_lo"), a.get("lim_hi")
        if lo is not None or hi is not None:
            desc += ("; protege: para tudo " +
                     " ou ".join(x for x in (f"abaixo de {lo:g}" if lo is not None else "",
                                             f"acima de {hi:g}" if hi is not None else "") if x))
        rows.append(dict(sig=a["sig"].name, pin=a["pin"], dir="in", desc=desc))
    for d in plan.din:
        res = {1: ", pull-up interno", 2: ", pull-down interno"}.get(d["pull"], "")
        rows.append(dict(sig=d["sig"].name, pin=d["pin"], dir="in", desc="entrada digital" + res +
                         (", invertida (pino em 0 V lê 1)" if d["invert"] else "")))
    for q in plan.pwmin:
        for what, name in (("duty", "duty (0 a 1)"), ("frequencia", "frequência (Hz)")):
            if q[what]:
                rows.append(dict(sig=q[what].name, pin=q["pin"], dir="in", desc=(
                    f"PWM de fora: mede {name} com o {q['timer']}, de {q['fmin']:g} Hz para cima, "
                    f"em passos de {q['tick'] * 1e9:.0f} ns, {q['res']}" + (", invertido" if q["invert"] else "") + (", frequência variável" if q["vary"] else ""))))
    for dst, src in plan.links:
        rows.append(dict(sig=dst.name, pin=None, src=src.name, dir="link",
                         desc="ligação entre blocos"))
    for p in plan.pwm:
        dead, phase = p["dead"], p["fn"] == "pwm_fase"
        pair = (f", {p['timer']} CH{p['ch']} + CH{p['ch']}N em {p['npin']}, {freq_text(p)}, "
                f"tempo morto {dead['s'] * 1e6:.3g} µs ({dead['frac'] * 100:.1f} % do período"
                f"{' na maior frequência' if p['fvar'] else ''})" if p.get("npin") else
                f", {p['timer']} CH{p['ch']}, {freq_text(p)}")
        if phase:
            desc = (f"PWM com fase{pair}, duty 50 %, 0 a 180° em relação às outras saídas com fase, "
                    f"passo de {p['step_deg']:.2g}°{' na maior frequência' if p['fvar'] else ''}")
        elif p.get("npin"):
            desc = f"PWM complementar{pair}, faixa {p['lo']:g}..{p['hi']:g} (duty da chave de cima)"
        else:
            kind = "tensão média (PWM + RC)" if p["fn"] == "analogica" else "PWM"
            desc = f"{kind}{pair}, faixa {p['lo']:g}..{p['hi']:g}"
        if p["fvar"]:
            desc += f"; parte em {p['freq'] / 1e3:g} kHz ao armar"
        sy = plan.sync
        if sy and sy["pin"] == p["pin"]:
            desc += (f"; comanda a tarefa e o ADC: amostra {SYNC_DESC[sy['point']]}"
                     + (f", 1 a cada {sy['n']} períodos" if sy["n"] > 1 else ", todo período"))
            if sy["n_ain"]:
                lim = (f"duty ≥ {sy['dlim']} %" if sy["point"] == "vale"
                       else f"duty ≤ {100 - sy['dlim']} %")
                desc += ((f"; a leitura cai no {sy['point']} (a amostragem, de {sy['smp_us']:.1f} µs, "
                          "termina nele)" if sy["n_ain"] == 1 else
                          f"; as {sy['n_ain']} leituras, uma a cada {sy['conv_us']:.1f} µs, ficam "
                          f"centradas no {sy['point']}")
                         + f"; longe do chaveamento com {lim}")
        rows.append(dict(sig=p["sig"].name, pin=p["pin"], dir="out", desc=desc))
    for d in plan.dout:
        rows.append(dict(sig=d["sig"].name, pin=d["pin"], dir="out",
                         desc=f"saída digital (liga acima de {d['thr']:g})"))
    if plan.brk:
        br = plan.brk
        rows.append(dict(sig="break", pin=br["pin"], dir="in",
                         desc=f"proteção por hardware: ativo em nível {br['level']} ({br['res']}) "
                              f"desliga as saídas do {br['timer']} na hora e para a placa"))
    blocks = [dict(name=bl.name, kind=bl.kind, label=bl.label, points=bl.sub) for bl in plan.blocks]
    order = [plan.blocks[k].name for k in plan.order]
    return dict(label=plan.label, blocks=blocks, order=order, board=b["name"], ts=plan.ts,
                freq_khz=1 / plan.ts / 1e3, budget_us=plan.ts * 1e6,
                rows=rows, warnings=list(plan.warnings), led=plan.led, fast=fast_text(plan),
                auto_arm=plan.auto_arm, button=plan.button,
                brk=plan.brk["pin"] if plan.brk else None,
                complementary=any(p.get("npin") for p in plan.pwm), uart_off=plan.uart_off)


# --------------------------------------------------------- blocos (tela)

def normalize_project(proj: dict, proj_dir: Path) -> dict:
    """Converte projetos antigos (um C-Script, sinais por numero) para o formato em blocos."""
    if proj.get("blocos"):
        return proj
    model = project_path(proj_dir, proj["modelo"])
    cs = pick_cscript(model, proj.get("cscript"))
    name = cs.name
    names = {"in": _cs_names(cs.widths("NumInputs"), "u"),
             "out": _cs_names(cs.widths("NumOutputs"), "y")}

    def conv(spec, kind):
        if isinstance(spec, str):
            return spec if spec.startswith(name + ".") else f"{name}.{spec}"
        t, i = (spec, 0) if isinstance(spec, int) else (int(spec[0]), int(spec[1]))
        for nm, tt, ii in names[kind]:
            if (tt, ii) == (t, i):
                return f"{name}.{nm}"
        return f"{name}.?{t},{i}"

    new = {k: v for k, v in proj.items() if k not in ("modelo", "cscript", "parametros")}
    new["blocos"] = [dict(nome=name, tipo="cscript", modelo=str(model), cscript=cs.path,
                          parametros=proj.get("parametros", {}))]
    new["entradas"] = [dict(e, sinal=conv(e.get("sinal", 0), "in")) for e in proj.get("entradas", [])]
    new["saidas"] = [dict(o, sinal=conv(o.get("sinal", 0), "out"),
                          **({"freq_sinal": conv(o["freq_sinal"], "out")} if o.get("freq_sinal") else {}))
                     for o in proj.get("saidas", [])]
    return new


def describe_block(spec: dict, proj_dir: Path) -> dict:
    """Descricao de um bloco do projeto para a tela (sem lancar erro)."""
    kind = spec.get("tipo", "cscript")
    base = dict(kind=kind, spec={k: v for k, v in spec.items() if k not in ("nome", "parametros")},
                params_user=spec.get("parametros", {}), inputs=[], outputs=[], ts=None,
                problems=[], warnings=[], code={}, params=[], label="")
    try:
        if kind == "coder":
            d = describe_coder(project_path(proj_dir, spec["pasta"]), spec.get("subsistema"),
                               spec.get("nome"))
            base.update(name=spec.get("nome") or d["name"], inputs=d["inputs"], outputs=d["outputs"],
                        ts=d["ts"], problems=d["problems"], warnings=d["warnings"], code=d["code"],
                        label=f"{Path(d['folder']).name.removesuffix('_codegen')}/{d['base']}",
                        info=dict(base=d["base"], folder=d["folder"], files=d["files"],
                                  float_type=d["float_type"]))
            base["spec"]["pasta"] = d["folder"]
            if d["base"]:            # a pasta pode ganhar outro subsistema depois
                base["spec"]["subsistema"] = d["base"]
        else:
            model = project_path(proj_dir, spec["modelo"])
            m = describe_model(model)
            c = next((c for c in m["cscripts"] if c["path"] == spec.get("cscript")
                      or c["name"] == spec.get("cscript")), None)
            if c is None:
                if spec.get("cscript") or len(m["cscripts"]) != 1:
                    raise ConfigError(f"C-Script '{spec.get('cscript')}' nao encontrado em {model.name}.")
                c = m["cscripts"][0]
            base.update(name=spec.get("nome") or c["name"], inputs=[s["name"] for s in c["inputs"]],
                        outputs=[s["name"] for s in c["outputs"]], ts=c["ts"],
                        problems=c["problems"], warnings=c["warnings"], code=c["code"], params=c["params"],
                        label=f"{m['name']}/{c['path']}")
            base["spec"].update(modelo=str(model), cscript=c["path"])
    except (ConfigError, OSError, KeyError) as e:
        base.setdefault("name", spec.get("nome") or "?")
        base["problems"] = [str(e)]
    return base
