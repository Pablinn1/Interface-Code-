"""Monta o plano do firmware: blocos de codigo (C-Script / PLECS Coder) + E/S da placa.

Um projeto tem uma lista de blocos. Cada bloco tem entradas e saidas com nome.
Entradas vem de pinos ou da saida de outro bloco; saidas vao para pinos.
Todos os blocos rodam na mesma tarefa de tempo real (periodo Ts), na ordem das ligacoes.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .coder_reader import CoderModel, find_codegen_folder, read_coder_folder
from .plecs_reader import CScript, find_cscripts

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """Erro de configuracao com mensagem amigavel em portugues."""


@dataclass
class Block:
    name: str
    kind: str                       # "cscript" | "coder"
    ts: float | None
    ins: list[tuple[str, int, int]]   # (nome local, terminal, indice)
    outs: list[tuple[str, int, int]]
    label: str                      # origem, ex.: "Testes/F303/C-Script"
    cs: CScript | None = None
    params: list = field(default_factory=list)
    coder: CoderModel | None = None
    u_off: int = 0
    y_off: int = 0
    cs_index: int = -1              # numero do C-Script no firmware (cscript_<k>.c)


@dataclass
class Signal:
    flat: int          # indice no vetor global (p2m_u ou p2m_y)
    name: str          # nome global (com "bloco." quando ha varios blocos)
    block: Block
    local: str
    terminal: int
    index: int


@dataclass
class Plan:
    board: dict
    blocks: list[Block]
    ts: float
    task_arr: int
    u: list[Signal]
    y: list[Signal]
    label: str = ""
    ain: list = field(default_factory=list)
    din: list = field(default_factory=list)
    pwm: list = field(default_factory=list)
    pwmtim: dict = field(default_factory=dict)   # nome -> {arr, center}
    dout: list = field(default_factory=list)
    links: list = field(default_factory=list)    # (Signal destino u, Signal origem y)
    order: list = field(default_factory=list)    # indices dos blocos na ordem de execucao
    warnings: list = field(default_factory=list)
    led: str | None = None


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
        raise ConfigError(f"Nenhum bloco C-Script encontrado em {model.name}.")
    if wanted:
        for c in found:
            if c.path == wanted or c.name == wanted:
                return c
        lst = "\n  ".join(c.path for c in found)
        raise ConfigError(f"C-Script '{wanted}' nao encontrado em {model.name}. Existem:\n  {lst}")
    if len(found) > 1:
        lst = "\n  ".join(c.path for c in found)
        raise ConfigError(f"{model.name} tem mais de um C-Script; diga qual usar:\n  {lst}")
    return found[0]


# ------------------------------------------------------------- utilidades

def _pin_name(board: dict, pin: str) -> str:
    pin = str(pin).strip().upper()
    pin = board.get("connectors", {}).get(pin, pin)
    if not re.fullmatch(r"P[A-H]\d{1,2}", pin):
        raise ConfigError(f"Pino '{pin}' invalido. Use nomes como PA0 ou A0/D7.")
    return pin


def _port_pin(pin: str):
    return f"GPIO{pin[1]}", int(pin[2:])


def _cs_names(widths: list[int], prefix: str) -> list[tuple[str, int, int]]:
    out = []
    for t, w in enumerate(widths):
        for i in range(w):
            nm = f"{prefix}{t}" if (len(widths) == 1 and w == 1) else f"{prefix}{t}.{i}"
            out.append((nm, t, i))
    return out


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


def _eval_params(cs: CScript, user: dict, who: str) -> list[list[float]]:
    out = []
    for raw in param_exprs(cs):
        if raw in user and user[raw] not in (None, ""):
            v = user[raw]
            vals = numeric_param(v) if isinstance(v, str) else \
                [float(x) for x in (v if isinstance(v, list) else [v])]
            if vals is None:
                raise ConfigError(f"{who}: o valor do parametro '{raw}' nao e numerico: {v}")
            out.append(vals)
            continue
        vals = numeric_param(raw)
        if vals is not None:
            out.append(vals)
        else:
            raise ConfigError(
                f"{who}: o parametro '{raw}' do C-Script depende do PLECS. Informe o valor "
                f"(na tela, passo 1; no projeto: \"parametros\": {{\"{raw}\": 1.0}}).")
    return out


# --------------------------------------------------------------- projeto

def block_specs(proj: dict) -> list[dict]:
    """Lista de blocos do projeto. Projetos antigos (um C-Script) viram um bloco."""
    if proj.get("blocos"):
        return proj["blocos"]
    if proj.get("modelo"):
        return [dict(tipo="cscript", modelo=proj["modelo"], cscript=proj.get("cscript"),
                     parametros=proj.get("parametros", {}))]
    raise ConfigError("O projeto nao tem nenhum bloco de codigo (C-Script ou PLECS Coder).")


def _load_block(spec: dict, proj_dir: Path, warnings: list) -> Block:
    kind = spec.get("tipo", "cscript")
    if kind == "cscript":
        model = (proj_dir / spec["modelo"]).resolve()
        cs = pick_cscript(model, spec.get("cscript"))
        who = f"C-Script {cs.path}"
        if cs.num_cont_states or cs.num_zc:
            raise ConfigError(f"{who}: usa estados continuos ou zero-crossings, que so existem "
                              "na simulacao. Reescreva em tempo discreto (DiscState).")
        try:
            ins = _cs_names(cs.widths("NumInputs"), "u")
            outs = _cs_names(cs.widths("NumOutputs"), "y")
        except ValueError as e:
            raise ConfigError(f"{who}: {e}")
        b = Block(spec.get("nome") or cs.name, "cscript", cs.sample_time, ins, outs,
                  f"{model.stem}/{cs.path}", cs=cs)
        b.params = _eval_params(cs, spec.get("parametros", {}), who)
        return b
    if kind == "coder":
        folder = find_codegen_folder(proj_dir / spec["pasta"])
        m = read_coder_folder(folder)
        hard = [p for p in m.problems if not p.startswith("aviso")]
        if hard:
            raise ConfigError(f"Codigo do PLECS Coder em {folder}:\n  - " + "\n  - ".join(hard))
        warnings += [f"{m.base}: {p}" for p in m.problems if p.startswith("aviso")]
        ins = [(p.name, k, 0) for k, p in enumerate(m.inputs)]
        outs = [(p.name, k, 0) for k, p in enumerate(m.outputs)]
        label = folder.name[:-len("_codegen")] if folder.name.endswith("_codegen") else folder.name
        return Block(spec.get("nome") or m.base, "coder", m.ts, ins, outs,
                     f"{label}/{m.base}", coder=m)
    raise ConfigError(f"Tipo de bloco '{kind}' desconhecido (use cscript ou coder).")


def _resolve(sigs: list[Signal], spec, kind: str, single: bool) -> Signal:
    if isinstance(spec, (int, list, tuple)):          # formato antigo: terminal / [t, i]
        if not single:
            raise ConfigError(f"Com varios blocos, indique o {kind} pelo nome (bloco.sinal).")
        t, i = (spec, 0) if isinstance(spec, int) else (int(spec[0]), int(spec[1]))
        for s in sigs:
            if s.terminal == t and s.index == i:
                return s
        raise ConfigError(f"O C-Script nao tem {kind} no terminal {t}, indice {i}.")
    name = str(spec)
    for s in sigs:
        if s.name == name or f"{s.block.name}.{s.local}" == name:
            return s
    matches = [s for s in sigs if s.local == name]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ConfigError(f"Ha mais de um {kind} chamado '{name}'; use bloco.sinal.")
    raise ConfigError(f"Nao existe {kind} chamado '{name}'.")


def project_label(blocks: list[Block]) -> str:
    return " + ".join(b.label for b in blocks)


# ------------------------------------------------------------------ plano

def make_plan(proj: dict, proj_dir: Path) -> Plan:
    board = load_board(proj.get("placa", "nucleo_f401re"))
    warnings: list[str] = []
    blocks = [_load_block(s, proj_dir, warnings) for s in block_specs(proj)]

    names = [b.name for b in blocks]
    for n in set(names):
        if names.count(n) > 1:
            raise ConfigError(f"Dois blocos com o mesmo nome '{n}'. De nomes diferentes.")
    bases = [b.coder.base for b in blocks if b.coder]
    for n in set(bases):
        if bases.count(n) > 1:
            raise ConfigError(f"Dois codigos do PLECS Coder com o mesmo nome '{n}'. Renomeie um "
                              "dos subsistemas no PLECS e gere de novo.")

    # ---- periodo da tarefa
    ts = proj.get("periodo")
    if not ts:
        coder_ts = [b.ts for b in blocks if b.kind == "coder" and b.ts]
        ts = coder_ts[0] if coder_ts else next((b.ts for b in blocks if b.ts), None)
    if not ts:
        raise ConfigError("Nao consegui ler o periodo (Sample time). Informe o periodo da tarefa.")
    for b in blocks:
        if b.kind == "coder" and b.ts and abs(b.ts - ts) > 1e-9 * max(ts, 1e-12) + 1e-12:
            raise ConfigError(
                f"Bloco {b.name}: o codigo foi gerado para {b.ts * 1e6:g} us, mas a tarefa roda a "
                f"{ts * 1e6:g} us. No PLECS, ajuste o Sample time do subsistema e gere de novo.")
        if b.kind == "cscript" and b.ts and abs(b.ts - ts) > 1e-9 * ts:
            warnings.append(f"{b.name}: Sample time do bloco e {b.ts * 1e6:g} us, mas vai rodar a "
                            f"{ts * 1e6:g} us (SampleTimePeriod se ajusta).")
    clk = board["timer_clk_mhz"] * 1e6
    counts = clk * ts
    arr = round(counts) - 1
    if arr < 50 or abs(counts - round(counts)) / counts > 1e-6:
        raise ConfigError(f"O periodo {ts:g}s nao e exato com o clock de {clk/1e6:g} MHz "
                          f"({counts:.3f} contagens). Escolha um periodo multiplo de "
                          f"{1/clk*1e9:.3f} ns e maior que {51/clk*1e6:.2f} us.")

    # ---- sinais globais
    single = len(blocks) == 1
    u: list[Signal] = []
    y: list[Signal] = []
    for b in blocks:
        b.u_off, b.y_off = len(u), len(y)
        for nm, t, i in b.ins:
            u.append(Signal(len(u), nm if single else f"{b.name}.{nm}", b, nm, t, i))
        for nm, t, i in b.outs:
            y.append(Signal(len(y), nm if single else f"{b.name}.{nm}", b, nm, t, i))
    plan = Plan(board, blocks, ts, arr, u, y, label=project_label(blocks), warnings=warnings)

    # ---- entradas: pino ou saida de outro bloco
    used: dict[str, str] = {}
    fed: dict[int, str] = {}

    def claim(pin, who):
        if pin in board.get("reserved", {}):
            raise ConfigError(f"{who}: o pino {pin} esta reservado ({board['reserved'][pin]}).")
        if pin in used:
            raise ConfigError(f"{who}: o pino {pin} ja esta em uso por {used[pin]}.")
        used[pin] = who

    for e in proj.get("entradas", []):
        s = _resolve(u, e.get("sinal", 0), "entrada", single)
        who = f"entrada {s.name}"
        if s.flat in fed:
            raise ConfigError(f"{who}: ja recebe {fed[s.flat]}; cada entrada tem uma so origem.")
        fn = e.get("funcao", "analogica")
        if fn == "bloco":
            src = _resolve(y, e.get("origem", ""), "saida", single)
            plan.links.append((s, src))
            fed[s.flat] = f"a saida {src.name}"
            continue
        pin = _pin_name(board, e["pino"])
        claim(pin, who)
        fed[s.flat] = f"o pino {pin}"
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
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use analogica, digital ou bloco).")
    if len(plan.ain) > 4:
        raise ConfigError("O STM32F4 le no maximo 4 entradas analogicas sincronizadas "
                          "(grupo injetado do ADC). Reduza para 4.")

    # ---- saidas para pinos
    for o in proj.get("saidas", []):
        s = _resolve(y, o.get("sinal", 0), "saida", single)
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
            lo, hi = o.get("faixa", [0.0, board["adc_vref"] if fn == "analogica" else 1.0])
            plan.pwm.append(dict(pin=pin, sig=s, timer=info["timer"], ch=info["ch"],
                                 af=info["af"], lo=float(lo), hi=float(hi), fn=fn, freq=freq))
        elif fn == "digital":
            plan.dout.append(dict(pin=pin, sig=s, thr=float(o.get("limiar", 0.5))))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use pwm, analogica ou digital).")

    for s in u:
        if s.flat not in fed:
            plan.warnings.append(f"entrada {s.name} nao esta ligada a nada: fica em 0.")

    plan.order = _exec_order(plan)
    led = board.get("led")
    plan.led = led if led and led not in used else None
    return plan


def _exec_order(plan: Plan) -> list[int]:
    """Ordem dos blocos: quem fornece roda antes de quem recebe. Lacos usam o valor anterior."""
    n = len(plan.blocks)
    idx = {id(b): k for k, b in enumerate(plan.blocks)}
    deps = {k: set() for k in range(n)}
    for dst, src in plan.links:
        a, b = idx[id(src.block)], idx[id(dst.block)]
        if a != b:
            deps[b].add(a)
    order, done = [], set()
    while len(order) < n:
        ready = [k for k in range(n) if k not in done and deps[k] <= done]
        if not ready:      # laco entre blocos: quebra na ordem da lista
            k = next(k for k in range(n) if k not in done)
            plan.warnings.append(
                f"Laco entre blocos: {plan.blocks[k].name} usa valores do passo anterior "
                "(atraso de 1 periodo) de quem roda depois dele.")
            ready = [k]
        order.append(ready[0]); done.add(ready[0])
    return order
