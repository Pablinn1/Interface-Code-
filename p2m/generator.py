"""Monta o plano do firmware: blocos de codigo (C-Script / PLECS Coder) + E/S da placa.

Um projeto tem uma lista de blocos. Cada bloco tem entradas e saidas com nome.
Entradas vem de pinos ou da saida de outro bloco; saidas vao para pinos.
Todos os blocos rodam na mesma tarefa de tempo real (periodo Ts), na ordem das ligacoes.
"""
from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .coder_reader import CoderModel, find_codegen_folder, read_coder_folder
from .plecs_vars import evaluate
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
    sub: int = 1                    # pontos por periodo: vezes que o circuito roda em cada tarefa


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
    pwmin: list = field(default_factory=list)    # PWM de fora medido por um timer
    pwm: list = field(default_factory=list)
    pwmtim: dict = field(default_factory=dict)   # nome -> {arr, center, phase, fvar, dead}
    dout: list = field(default_factory=list)
    links: list = field(default_factory=list)    # (Signal destino u, Signal origem y)
    order: list = field(default_factory=list)    # indices dos blocos na ordem de execucao
    warnings: list = field(default_factory=list)
    led: str | None = None
    task_psc: int = 0              # prescaler do timer da tarefa (timer de 16 bits)
    sync: dict | None = None       # tarefa e ADC comandados por um PWM (vale/pico)
    auto_arm: bool = False         # liga as saidas sozinha ao energizar (sem painel)
    button: str | None = None      # botao da placa que desarma (se o pino estiver livre)
    wdg: tuple = (2, 500)          # watchdog (IWDG): prescaler (PR) e recarga (RLR)
    brk: dict | None = None        # entrada de break por hardware do timer avancado (TIM1)
    uart_off: bool = False         # pinos da serial usados por outra coisa: painel so pelo ST-LINK
    fast: dict = field(default_factory=dict)     # bloco do Coder -> relatorio do codigo enxugado

    @property
    def points(self) -> int:
        """Pontos por periodo da captura fina (0: nenhum bloco roda mais de uma vez por periodo)."""
        return max((b.sub for b in self.blocks if b.sub > 1), default=0)

    def panel_inputs(self) -> list:
        """Entradas mostradas no painel: as que vem de outro bloco repetem a saida de origem."""
        linked = {dst.flat for dst, _ in self.links}
        return [s for s in self.u if s.flat not in linked]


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

# portas de GPIO que o firmware de cada familia liga (clock)
_GPIO_PORTS = {"stm32f4": "ABCH", "stm32f1": "ABC"}


def _pin_name(board: dict, pin: str) -> str:
    raw = str(pin).strip().upper()
    conn = board.get("connectors", {})
    pin = conn.get(raw, raw)
    ex = next(iter(conn), "A0")
    if not re.fullmatch(r"P[A-H]\d{1,2}", pin) or int(pin[2:]) > 15:
        raise ConfigError(f"Pino '{raw}' invalido. Use nomes como PA0 ou {ex}.")
    ports = board.get("gpio_ports") or _GPIO_PORTS.get(board.get("family", "stm32f4"), "ABCH")
    if pin[1] not in ports:
        raise ConfigError(f"Pino '{raw}': a porta GPIO{pin[1]} nao e usada nesta placa "
                          f"(portas: {', '.join('P' + x for x in ports)}).")
    if board.get("pins_listed_only") and pin not in conn.values():
        raise ConfigError(f"Pino '{raw}' nao existe nos conectores de {board['name']}.")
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


def user_param(text: str) -> list[float] | None:
    """Valor digitado: '0,01' ou '0.01' (decimal), '1 2 3' ou '[1, 2, 3]' (vetor). None = invalido."""
    t = text.strip()
    if "," in t and not t.startswith("["):
        # fora de colchetes a virgula e decimal; '0,01' nao pode virar o vetor [0, 1]
        if not re.fullmatch(r"[+-]?\d*,\d+(?:[eE][+-]?\d+)?", t):
            return None
        t = t.replace(",", ".")
    elif re.search(r"\d,\d", t) and re.search(r"\d\s*[;\s]\s*[+-]?\d", t):
        return None            # '[0,5 1,5]': a virgula separa ou e decimal? recusa em vez de adivinhar
    return numeric_param(t)


def _eval_params(cs: CScript, user: dict, who: str) -> list[list[float]]:
    out = []
    for raw in param_exprs(cs):
        if raw in user and user[raw] not in (None, ""):
            v = user[raw]
            vals = user_param(v) if isinstance(v, str) else \
                [float(x) for x in (v if isinstance(v, list) else [v])]
            if vals is None:
                raise ConfigError(f"{who}: o valor do parametro '{raw}' nao e valido: {v}. "
                                  "Use 0,01 ou 0.01 para um numero e [0.5 1.5] para um vetor.")
            out.append(vals)
            continue
        vals = numeric_param(raw)
        if vals is None:
            vals = evaluate(raw, cs.vars)          # variavel definida no proprio modelo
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


def project_path(proj_dir: Path, p: str) -> Path:
    """Modelo (.plecs) ou pasta do Coder citados no projeto. Relativo: a partir da pasta do
    projeto. Caminho que nao existe (projeto levado para outro computador): usa o de mesmo
    nome ao lado do projeto, se houver."""
    q = (proj_dir / p).resolve()
    if not q.exists():
        near = proj_dir / Path(p).name
        if near.exists():
            return near.resolve()
    return q


def _load_block(spec: dict, proj_dir: Path, warnings: list) -> Block:
    kind = spec.get("tipo", "cscript")
    if kind == "cscript":
        model = project_path(proj_dir, spec["modelo"])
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
        folder = find_codegen_folder(project_path(proj_dir, spec["pasta"]))
        m = read_coder_folder(folder, spec.get("subsistema"), spec.get("nome"))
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
        raise ConfigError(f"Ha mais de uma {kind} chamada '{name}'; use bloco.sinal.")
    raise ConfigError(f"Nao existe {kind} chamada '{name}'.")


def project_label(blocks: list[Block]) -> str:
    return " + ".join(b.label for b in blocks)


_C_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)


def _uses_current_time(cs: CScript | None) -> bool:
    """O codigo do C-Script le CurrentTime (fora de comentarios)?"""
    if cs is None:
        return False
    return any(re.search(r"\bCurrentTime\b", _C_COMMENT.sub(" ", code or ""))
               for code in cs.code.values())


def current_time_limits(ts: float, frac: float = 0.10) -> tuple[float, float]:
    """Na placa, CurrentTime = (float)passos * (float)Ts, em float de 32 bits. Na faixa
    [2^k, 2^(k+1)) s, os floats vizinhos distam u = 2^(k-23); cada passo avanca floor(q)*u ou
    ceil(q)*u, com q = Ts/u (exato enquanto passos < 2^24, o que vale ate o tempo parar).
    Retorna (idade em que um intervalo medido com CurrentTime erra mais que frac,
             idade em que o tempo fica parado num passo), em segundos.
    Conferido contra simulacao direta em docs/currenttime_float32.py."""
    ts_f = struct.unpack("f", struct.pack("f", ts))[0]
    t_err = None
    for k in range(-30, 64):
        u = 2.0 ** (k - 23)
        q = ts_f / u
        if q < 1:                                  # passo menor que u: alguns passos nao andam
            return (t_err if t_err is not None else 2.0 ** k), 2.0 ** k
        lo, hi = math.floor(q) * u, math.ceil(q) * u
        if t_err is None and max(ts / lo - 1, 1 - ts / hi) > frac:
            t_err = 2.0 ** k
    return float("inf"), float("inf")


def _fmt_duration(sec: float) -> str:
    if sec < 120:
        return f"{sec:.0f} s"
    if sec < 3600:
        return f"{sec / 60:.1f} min".replace(".", ",")
    return f"{sec / 3600:.1f} h".replace(".", ",")


# ------------------------------------------------------------------ plano

MAX_POINTS = 100


def _points(ts: float | None, step: float | None) -> int:
    """Quantas vezes o passo `step` cabe no periodo `ts` (0 se nao for um numero inteiro)."""
    if not ts or not step:
        return 0
    n = round(ts / step)
    return n if 1 <= n <= MAX_POINTS and abs(ts - n * step) <= 1e-6 * ts else 0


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
        slow = max((b.ts for b in blocks if b.ts), default=None)
        if coder_ts and all(_points(slow, t) for t in coder_ts):
            ts = slow                      # o circuito roda varias vezes dentro do periodo do controle
    if not ts:
        raise ConfigError("Nao consegui ler o periodo (Sample time). Informe o periodo da tarefa.")
    for b in blocks:
        if b.kind == "coder" and b.ts:
            n = _points(ts, b.ts)
            if not n:
                raise ConfigError(
                    f"Bloco {b.name}: o codigo foi gerado para {b.ts * 1e6:g} us, mas a tarefa roda a "
                    f"{ts * 1e6:g} us. Os dois precisam ser iguais, ou o da tarefa um multiplo inteiro do "
                    f"bloco (de 2 a {MAX_POINTS} vezes): ai o circuito e calculado varias vezes por periodo. "
                    f"No PLECS, o que vale e o 'Discretization step size' em "
                    f"Coder > Coder options (nao o Sample time do subsistema); blocos discretos dentro "
                    f"dele com periodo fixo (Transfer Fcn, PID) tambem. Ajuste e gere de novo.")
            b.sub = n
        if b.kind == "cscript" and not b.ts and not proj.get("periodo"):
            warnings.append(f"{b.name}: nao consegui ler o Sample time ('{b.cs.params.get('Ts', '').strip()}'); "
                            f"vai rodar a {ts * 1e6:g} us, o periodo dos outros blocos. Se no PLECS for outro, "
                            f"digite o periodo da tarefa.")
        if b.kind == "cscript" and b.ts and abs(b.ts - ts) > 1e-6 * ts:     # o Coder escreve o periodo em float
            warnings.append(f"{b.name}: Sample time do bloco e {b.ts * 1e6:g} us, mas vai rodar a "
                            f"{ts * 1e6:g} us (SampleTimePeriod se ajusta).")
        if b.kind == "cscript" and _uses_current_time(b.cs):
            t_err, t_stop = current_time_limits(ts)
            warnings.append(
                f"{b.name}: usa CurrentTime, que na placa e float de 32 bits e perde precisao com o "
                f"tempo armado. Um intervalo medido com ele (CurrentTime - t_anterior) passa de 10 % "
                f"de erro apos ~{_fmt_duration(t_err)}; apos ~{_fmt_duration(t_stop)} o tempo fica "
                f"parado em alguns passos (intervalo zero: divisao por zero) e um seno feito com ele "
                f"distorce. Para seno, use oscilador por rotacao ou acumulador de fase; para "
                f"intervalos, conte passos (README, 'CurrentTime na placa').")
    clk = board["timer_clk_mhz"] * 1e6
    counts = clk * ts
    arr = round(counts) - 1
    if arr < 50 or abs(counts - round(counts)) / counts > 1e-6:
        raise ConfigError(f"O periodo {ts:g}s nao e exato com o clock de {clk/1e6:g} MHz "
                          f"({counts:.3f} contagens). Escolha um periodo multiplo de "
                          f"{1/clk*1e9:.3f} ns e maior que {51/clk*1e6:.2f} us.")
    task_psc = 0
    top = 2 ** board.get("task_timer_bits", 32)
    if arr + 1 > top:          # timer de 16 bits: divide o clock (prescaler) sem perder exatidao
        n = arr + 1
        div = next((d for d in range(2, 65537) if n % d == 0 and n // d <= top), None)
        if div is None:
            raise ConfigError(f"O periodo {ts:g}s e longo demais para o timer de "
                              f"{board.get('task_timer_bits')} bits desta placa. Use um periodo menor "
                              "ou um valor 'redondo' (ex.: 1 ms, 2 ms, 5 ms).")
        task_psc, arr = div - 1, n // div - 1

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
    plan.task_psc = task_psc

    # ---- entradas: pino ou saida de outro bloco
    used: dict[str, str] = {}
    fed: dict[int, str] = {}
    uart = board["uart"]

    def claim(pin, who):
        if pin in board.get("reserved", {}):
            # serial opcional (Blue Pill): os pinos ficam livres e o painel vai pelo ST-LINK
            if not (uart.get("optional") and pin in (uart["tx"], uart["rx"])):
                raise ConfigError(f"{who}: o pino {pin} esta reservado ({board['reserved'][pin]}).")
            plan.uart_off = True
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
        fed[s.flat] = f"o pino {pin}"
        if fn == "pwm":
            _pwm_input(plan, board, clk, e, s, who, pin, claim)
            continue
        claim(pin, who)
        if fn == "analogica":
            if pin not in board["analog_in"]:
                ok = ", ".join(board["analog_in"])
                raise ConfigError(f"{who}: {pin} nao tem ADC. Pinos analogicos: {ok}")
            lim_lo, lim_hi = _limits(who, e.get("limite"))
            plan.ain.append(dict(pin=pin, ch=board["analog_in"][pin], sig=s,
                                 scale=float(e.get("escala", 1.0)),
                                 offset=float(e.get("offset", 0.0)),
                                 lim_lo=lim_lo, lim_hi=lim_hi))
        elif fn == "digital":
            res = e.get("resistor") or "nenhum"
            if res not in PULLS:
                raise ConfigError(f"{who}: resistor '{res}' desconhecido. Use nenhum, pull-up ou pull-down.")
            pull = PULLS[res]
            plan.din.append(dict(pin=pin, sig=s, invert=int(bool(e.get("invertido"))), pull=pull))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use analogica, digital, pwm ou bloco).")
    if len(plan.ain) > 4:
        raise ConfigError("A placa le no maximo 4 entradas analogicas sincronizadas "
                          "(grupo injetado do ADC). Reduza para 4.")

    # ---- saidas para pinos
    chan_used: dict[tuple, dict] = {}
    for o in proj.get("saidas", []):
        s = _resolve(y, o.get("sinal", 0), "saida", single)
        who = f"saida {s.name}"
        pin = _pin_name(board, o["pino"])
        claim(pin, who)
        fn = o.get("funcao", "pwm")
        if fn in PWM_FUNCS:
            _pwm_output(plan, board, clk, o, s, who, pin, fn, claim, chan_used,
                        lambda nm: _resolve(y, nm, "saida", single))
        elif fn == "digital":
            if pin == board.get("button"):
                raise ConfigError(f"{who}: o pino {pin} e o do botao da placa, que o liga ao GND quando "
                                  "apertado (curto na saida). Use outro pino.")
            plan.dout.append(dict(pin=pin, sig=s, thr=float(o.get("limiar", 0.5))))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use pwm, pwm_complementar, "
                              "pwm_fase, analogica ou digital).")

    _check_phase(plan)

    # ---- protecao por hardware (break do timer avancado)
    if proj.get("break"):
        _break_input(plan, board, proj["break"], claim)
    if any(p.get("npin") for p in plan.pwm) and not plan.brk and board.get("break_in"):
        plan.warnings.append(
            "PWM complementar sem break por hardware: contra curto ou sobrecorrente, so a "
            "protecao por software (reage em ate 1 periodo da tarefa). Ligue a saida de falha "
            f"do driver ou um comparador de corrente num pino de break ({', '.join(board['break_in'])}).")
    if plan.uart_off:
        plan.warnings.append(
            f"os pinos {uart['tx']}/{uart['rx']} da serial ({uart['usart']}) foram usados no projeto: a "
            "serial da placa fica desligada e o painel ao vivo funciona so pelo ST-LINK "
            "(cabo de gravacao).")

    for s in u:
        if s.flat not in fed:
            plan.warnings.append(f"entrada {s.name} nao esta ligada a nada: fica em 0.")
    if plan.sync:
        _apply_sync(plan, board, clk)

    plan.order = _exec_order(plan)
    led = board.get("led")
    plan.led = led if led and led not in used else None
    plan.auto_arm = bool(proj.get("armar_ao_ligar", False))
    plan.wdg = _watchdog(board, plan.ts)
    btn = board.get("button")
    if btn and btn in used:
        plan.warnings.append(f"o botao da placa ({btn}) esta em uso como pino: ele nao vai "
                             "desarmar as saidas.")
    plan.button = btn if btn and btn not in used else None
    return plan


def _watchdog(board: dict, ts: float) -> tuple[int, int]:
    """IWDG: reinicia a placa se a tarefa ficar ~3 periodos sem rodar (no minimo 0,25 s).

    Conta com o oscilador LSI no maximo da tolerancia, para nunca reiniciar sem motivo.
    """
    lsi_max = 60000.0 if board.get("family") == "stm32f1" else 47000.0
    want = max(0.25, 3 * ts)
    for pr in range(7):                       # LSI / 4, 8, ..., 256
        rlr = math.ceil(want * lsi_max / (4 << pr))
        if rlr <= 4095:
            return pr, rlr
    raise ConfigError(f"O periodo {ts:g}s e longo demais para o watchdog da placa "
                      f"(maximo ~{4095 * 256 / lsi_max / 3:.1f} s).")


def _limits(who: str, lim) -> tuple[float | None, float | None]:
    """'limite': [min, max] em unidades reais (depois de escala e offset); null = sem limite."""
    if lim is None:
        return None, None
    if not isinstance(lim, (list, tuple)) or len(lim) != 2:
        raise ConfigError(f"{who}: 'limite' deve ser [minimo, maximo] (use null para nao ter um dos lados).")
    out = []
    for v in lim:
        if v is None or v == "":
            out.append(None)
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = float("nan")
        if not math.isfinite(f):
            raise ConfigError(f"{who}: limite de protecao invalido ({v}).")
        out.append(f)
    lo, hi = out
    if lo is not None and hi is not None and lo >= hi:
        raise ConfigError(f"{who}: o limite minimo ({lo:g}) precisa ser menor que o maximo ({hi:g}).")
    return lo, hi


PULLS = {"nenhum": 0, "pull-up": 1, "pull-down": 2}
PWM_FUNCS = ("pwm", "analogica", "pwm_complementar", "pwm_fase")
CARRIERS = ("triangular", "dente")
BRK_LEVELS = ("baixo", "alto")
DEAD_MAX_TICKS = 1008          # maior tempo morto que o campo DTG do timer representa


def complementary_pairs(board: dict) -> dict[str, list[str]]:
    """Pino do canal (CHx) -> pinos que podem ser a saida complementar dele (CHxN)."""
    out: dict[str, list[str]] = {}
    for pin, v in board["pwm_out"].items():
        ns = [n for n, w in board.get("pwm_out_n", {}).items()
              if (w["timer"], w["ch"]) == (v["timer"], v["ch"])]
        if ns:
            out[pin] = ns
    return out


def dead_time_dtg(ticks: int) -> tuple[int, int]:
    """Tempo morto em contagens do clock do timer -> (campo DTG do TIMx_BDTR, contagens reais).

    Formato igual no F1 e no F4 (com CKD = 0): 0..127 contagens de 1 em 1, 128..254 de 2 em 2,
    256..504 de 8 em 8 e 512..1008 de 16 em 16. Arredonda para cima: nunca menos que o pedido.
    """
    if not 1 <= ticks <= DEAD_MAX_TICKS:
        raise ValueError(f"tempo morto fora da faixa: {ticks} contagens")
    if ticks <= 127:
        return ticks, ticks
    if ticks <= 254:
        n = -(-ticks // 2)
        return 0x80 | (n - 64), 2 * n
    if ticks <= 504:
        n = -(-ticks // 8)
        return 0xC0 | (n - 32), 8 * n
    n = -(-ticks // 16)
    return 0xE0 | (n - 32), 16 * n


def _dead_time(who: str, raw, clk: float, period_ticks: int) -> dict:
    if raw is None or raw == "":
        raise ConfigError(
            f"{who}: informe o tempo morto (tempo_morto, em segundos; ex.: 1e-6 = 1 us). Ele impede "
            "que as duas chaves do braco conduzam juntas: use o que pedem o driver e as chaves "
            "(MOSFET: em geral 0,2 a 1 us; IGBT: 1 a 3 us).")
    try:
        dt = float(raw)
    except (TypeError, ValueError):
        dt = float("nan")
    if not math.isfinite(dt) or dt <= 0:
        raise ConfigError(f"{who}: tempo morto invalido ({raw}); precisa ser maior que zero.")
    ticks = max(1, math.ceil(dt * clk - 1e-6))
    if ticks > DEAD_MAX_TICKS:
        raise ConfigError(f"{who}: tempo morto de {dt * 1e6:g} us e maior que o maximo do timer "
                          f"({DEAD_MAX_TICKS / clk * 1e6:.1f} us).")
    dtg, real = dead_time_dtg(ticks)
    if 2 * real >= period_ticks:
        raise ConfigError(f"{who}: o tempo morto ({real / clk * 1e6:.3g} us) ocupa metade do periodo "
                          "do PWM ou mais: as chaves quase nao ligariam. Use um tempo morto menor ou "
                          "um PWM mais lento.")
    return dict(dtg=dtg, ticks=real, s=real / clk, frac=real / period_ticks)


def _pwm_reload(who: str, clk: float, freq: float, carrier: str) -> int:
    """Frequencia -> valor do ARR do timer (16 bits), conferindo os limites.

    triangular: conta 0..ARR..0 (2 x ARR contagens por periodo); dente: 0..ARR (ARR + 1);
    fase: 0..ARR duas vezes por periodo (cada canal troca de nivel uma vez por volta).
    """
    div = 1 if carrier == "dente" else 2
    arr = round(clk / freq / div) - (0 if carrier == "triangular" else 1)
    with_ = "com fase pelo codigo" if carrier == "fase" else f"com portadora {carrier}"
    if arr > 65535:
        raise ConfigError(f"{who}: {freq:g} Hz e baixo demais para o timer de 16 bits "
                          f"(minimo {math.ceil(clk / div / 65536)} Hz {with_}).")
    if arr < 20:
        what = "a fase" if carrier == "fase" else "o duty"
        raise ConfigError(f"{who}: {freq:g} Hz e alto demais: {what} ficaria com menos de "
                          f"20 degraus (maximo ~{clk / div / 21 / 1e3:.0f} kHz).")
    return arr


def _freq_range(who: str, o: dict, freq: float) -> tuple[float, float]:
    """'faixa_freq': [minima, maxima] em Hz, obrigatoria quando a frequencia vem do codigo."""
    r = o.get("faixa_freq")
    try:
        lo, hi = (float(x) for x in r)
    except (TypeError, ValueError):
        lo = hi = float("nan")
    if not (math.isfinite(lo) and math.isfinite(hi) and 0 < lo < hi):
        raise ConfigError(
            f"{who}: a frequencia vem do codigo; informe a faixa permitida em Hz, a menor e a maior "
            "(faixa_freq, ex.: [80000, 150000]). Fora dela a placa usa o limite mais proximo: escolha "
            "valores que o conversor aguenta.")
    if not lo <= freq <= hi:
        raise ConfigError(f"{who}: a frequencia ao armar ({freq:g} Hz) precisa estar dentro da faixa "
                          f"permitida ({lo:g} a {hi:g} Hz).")
    return lo, hi


def _check_phase(plan: Plan):
    """Saidas com fase: a fase e entre elas, entao todas no mesmo timer (o mesmo contador)."""
    ph = [p for p in plan.pwm if p["fn"] == "pwm_fase"]
    if not ph:
        return
    tims = sorted({p["timer"] for p in ph})
    if len(tims) > 1:
        raise ConfigError(
            "PWM com fase: todas as saidas tem de ficar em pinos do mesmo timer, porque a fase e medida "
            "entre elas. Agora: " + ", ".join(f"{p['sig'].name} em {p['pin']} ({p['timer']})" for p in ph) + ".")
    if len({p["ch"] for p in ph}) == 1:
        plan.warnings.append(
            f"saida {ph[0]['sig'].name}: PWM com fase sozinho: a fase so existe em relacao a outra "
            "saida do mesmo timer. Assim ele e uma onda quadrada de 50 % e o valor da fase nao muda nada.")


PWM_MEASURES = {"duty": "duty (0 a 1)", "frequencia": "frequencia (Hz)"}
PWM_IN_FMIN = 2000.0           # menor frequencia esperada, se o projeto nao disser


def pwm_in_pins(board: dict) -> dict[str, dict]:
    """Pinos que medem um PWM de fora: canal 1 ou 2 de um timer que nao seja o da tarefa."""
    out = dict(board.get("pwm_in", {}))          # primeiro os timers que nao fazem falta as saidas
    out.update({p: v for p, v in board["pwm_out"].items()
                if v["ch"] <= 2 and v["timer"] != board["task_timer"]})
    return out


def _conn(board: dict, pin: str) -> str:
    """Nome impresso na placa (A0), se houver."""
    return next((c for c, p in board.get("connectors", {}).items() if p == pin), pin)


def _spare_text(board: dict, text: str, busy: set) -> str:
    """', <text> PA0 ou PA1 (TIM5)' com os pinos de medida num timer que nenhuma saida usa."""
    free = [(p, v["timer"]) for p, v in board.get("pwm_in", {}).items() if v["timer"] not in busy]
    return f", {text} {' ou '.join(_conn(board, p) for p, _ in free)} ({free[0][1]}, livre)" if free else ""


def _pwm_input(plan: Plan, board: dict, clk: float, e: dict, s: Signal, who: str, pin: str, claim):
    """Entrada que mede um PWM de fora. O timer do pino mede sozinho e fica so para isso."""
    pins = pwm_in_pins(board)
    if pin not in pins:
        raise ConfigError(f"{who}: {pin} nao mede PWM (precisa ser o canal 1 ou 2 de um timer). "
                          f"Pinos que medem: {', '.join(_conn(board, p) for p in pins)}.")
    info, what = pins[pin], e.get("medir") or "duty"
    if what not in PWM_MEASURES:
        raise ConfigError(f"{who}: medir '{what}' desconhecido. Use {' ou '.join(PWM_MEASURES)}.")
    res = e.get("resistor") or ("pull-up" if e.get("invertido") else "pull-down")
    if res not in PULLS:
        raise ConfigError(f"{who}: resistor '{res}' desconhecido. Use nenhum, pull-up ou pull-down.")
    raw = e.get("freq_min")
    try:
        fmin = PWM_IN_FMIN if raw in (None, "") else float(raw)
    except (TypeError, ValueError):
        fmin = float("nan")
    if not (math.isfinite(fmin) and 1 <= fmin <= clk / 200):
        raise ConfigError(f"{who}: menor frequencia do PWM invalida ({raw}). Informe em Hz, de 1 a "
                          f"{clk / 200:g} (ex.: 2000).")
    need = 1.25 * clk / fmin                     # conta ate 1,25 periodo na menor frequencia
    full = 2 ** info.get("bits", 16) - 1
    psc = max(0, math.ceil(need / full) - 1)
    if full > 65535:                             # 32 bits: tambem nao da a volta entre duas leituras
        need = min(full, max(need, 4 * plan.ts * clk))
    this = dict(pin=pin, timer=info["timer"], ch=info["ch"], af=info["af"], pull=PULLS[res], res=res,
                invert=int(bool(e.get("invertido"))),
                vary=int(bool(e.get("freq_varia"))), psc=psc, top=min(full, math.ceil(need / (psc + 1))),
                fmin=fmin, tick=(psc + 1) / clk, duty=None, frequencia=None)
    prev = next((q for q in plan.pwmin if q["timer"] == info["timer"]), None)
    if prev and prev["pin"] != pin:
        raise ConfigError(f"{who} ({pin}): o {info['timer']} ja mede o PWM do pino {_conn(board, prev['pin'])}, e cada timer "
                          "mede um pino so. Use um pino de outro timer" +
                          _spare_text(board, "por exemplo", {q["timer"] for q in plan.pwmin}) + ".")
    if prev is None:
        claim(pin, who)
        plan.pwmin.append(this)
        prev = this
    elif prev[what]:
        raise ConfigError(f"{who}: {prev[what].name} ja recebe a mesma medida do pino {pin}. Ligue as duas "
                          "dentro do bloco.")
    elif any(prev[k] != this[k] for k in ("pull", "invert", "vary", "psc", "top")):
        raise ConfigError(f"{who}: duty e frequencia do mesmo pino ({pin}) precisam ter os mesmos ajustes "
                          "(menor frequencia, frequencia variavel, invertido e resistor).")
    prev[what] = s


def _pwm_output(plan: Plan, board: dict, clk: float, o: dict, s: Signal, who: str, pin: str,
                fn: str, claim, chan_used: dict, find_out):
    """Saida PWM: duty direto, tensao media (PWM + RC), par complementar com tempo morto ou
    onda de 50 % com fase. A frequencia e fixa ou vem de uma saida de bloco (freq_sinal)."""
    phase = fn == "pwm_fase"
    comp = fn == "pwm_complementar" or (phase and bool(o.get("pino_n")))
    if fn == "analogica" and board.get("has_dac"):
        plan.warnings.append(f"{who}: placa tem DAC, mas o gerador ainda usa PWM+RC.")
    if pin not in board["pwm_out"]:
        ok = ", ".join(board["pwm_out"])
        raise ConfigError(f"{who}: {pin} nao tem PWM. Pinos com PWM: {ok}")
    info = board["pwm_out"][pin]
    tim, ch = info["timer"], info["ch"]
    if tim == board["task_timer"]:
        raise ConfigError(f"{who}: {tim} e usado para o relogio da tarefa.")
    busy = next((q for q in plan.pwmin if q["timer"] == tim), None)
    if busy:
        raise ConfigError(f"{who} ({pin}): o {tim} esta ocupado medindo o PWM de fora no pino {_conn(board, busy['pin'])}, e "
                          "quem mede precisa do timer inteiro. Use uma saida de outro timer" +
                          _spare_text(board, "ou meca o PWM em", {tim} | {p["timer"] for p in plan.pwm}) + ".")
    npin = naf = None
    if comp:
        pairs = complementary_pairs(board)
        if pin not in pairs:
            ok = "; ".join(f"{p} com {' ou '.join(n)}" for p, n in pairs.items())
            raise ConfigError(f"{who}: {pin} ({tim} CH{ch}) nao tem saida complementar. " +
                              (f"Pares nesta placa: {ok}." if ok
                               else "Esta placa ainda nao tem PWM complementar."))
        if tim != "TIM1":
            raise ConfigError(f"{who}: o firmware so faz PWM complementar no TIM1 (este pino e do {tim}).")
        opts = pairs[pin]
        if not o.get("pino_n"):
            raise ConfigError(f"{who}: falta o pino complementar (pino_n) de {pin}: use "
                              f"{' ou '.join(opts)}.")
        npin = _pin_name(board, o["pino_n"])
        if npin not in opts:
            raise ConfigError(f"{who}: {npin} nao e a saida complementar de {pin} ({tim} CH{ch}N): "
                              f"use {' ou '.join(opts)}.")
        claim(npin, f"{who} (complementar)")
        naf = board["pwm_out_n"][npin]["af"]
    try:
        freq = float(o.get("freq_pwm", 20000))
    except (TypeError, ValueError):
        freq = 0.0
    if not freq > 0 or not math.isfinite(freq):
        raise ConfigError(f"{who}: frequencia do PWM invalida ({o.get('freq_pwm')}).")
    if phase:
        carrier = "fase"
    else:
        carrier = o.get("portadora") or ("dente" if fn == "analogica" else "triangular")
        if carrier not in CARRIERS:
            raise ConfigError(f"{who}: portadora '{carrier}' desconhecida. Use triangular ou dente.")
    center = carrier == "triangular"
    parr = _pwm_reload(who, clk, freq, carrier)
    fvar, parr_min = None, parr
    if o.get("freq_sinal"):
        fs = find_out(o["freq_sinal"])
        if fs.flat == s.flat:
            raise ConfigError(f"{who}: o mesmo sinal nao pode ser {'a fase' if phase else 'o duty'} e a "
                              "frequencia. Use outra saida do bloco para a frequencia.")
        flo, fhi = _freq_range(who, o, freq)
        _pwm_reload(who, clk, flo, carrier)              # a menor cabe no timer?
        parr_min = _pwm_reload(who, clk, fhi, carrier)    # periodo mais curto que pode acontecer
        fvar = dict(sig=fs, lo=flo, hi=fhi, div=1 if carrier == "dente" else 2, sub=0 if center else 1)
    short = {"triangular": 2 * parr_min, "dente": parr_min + 1, "fase": 2 * (parr_min + 1)}[carrier]
    dead = _dead_time(who, o.get("tempo_morto"), clk, short) if comp else None
    prev = plan.pwmtim.get(tim)
    key = lambda v: (v["arr"], v["center"], bool(v.get("phase")),
                     (v["fvar"]["sig"].flat, v["fvar"]["lo"], v["fvar"]["hi"]) if v.get("fvar") else None)
    this = dict(arr=parr, center=center)
    if phase:
        this["phase"] = True
    if fvar:
        this["fvar"] = fvar
    if prev and key(prev) != key(this):
        o1 = next(p for p in plan.pwm if p["timer"] == tim)
        if bool(prev.get("phase")) != phase:
            raise ConfigError(f"{who} ({pin}): o {tim} ja e usado por {o1['sig'].name} ({o1['pin']}), e um "
                              "timer nao mistura PWM com fase e PWM comum. Use um pino de outro timer.")
        kind = "" if phase else f" com portadora {'triangular' if prev['center'] else 'dente'}"
        raise ConfigError(f"{who} ({pin}): o {tim} ja esta em {freq_text(o1)}{kind}, por causa da saida "
                          f"{o1['sig'].name} ({o1['pin']}). As saidas do mesmo timer tem de ter a mesma "
                          "frequencia e a mesma portadora: iguale as duas ou use um pino de outro timer.")
    first_dead = bool(dead) and not (prev and prev.get("dead"))
    if dead and not first_dead and prev["dead"]["dtg"] != dead["dtg"]:
        raise ConfigError(f"{who}: o {tim} tem um tempo morto so para todos os canais, e outra saida "
                          f"complementar dele usa {prev['dead']['s'] * 1e6:.3g} us. Use o mesmo valor.")
    t = plan.pwmtim.setdefault(tim, this)
    if dead:
        t["dead"] = dead
    lo, hi = ([0.0, 180.0] if phase else
              o.get("faixa", [0.0, board["adc_vref"] if fn == "analogica" else 1.0]))
    if float(lo) == float(hi):
        raise ConfigError(f"{who}: a faixa vai de {lo} a {hi}; os dois valores precisam ser "
                          "diferentes (o primeiro vira 0 % e o segundo 100 %).")
    # um canal do timer tem um so registrador de duty: dois pinos dele so com o mesmo sinal
    mine = (s.flat, float(lo), float(hi), fn)
    used_ch = chan_used.setdefault((tim, ch), dict(mine=mine, who=who, pin=pin))
    if used_ch["mine"] != mine:
        raise ConfigError(f"{who} ({pin}): o canal CH{ch} do {tim} ja e usado por {used_ch['who']} "
                          f"({used_ch['pin']}); cada canal tem um duty so.")
    plan.pwm.append(dict(pin=pin, sig=s, timer=tim, ch=ch, af=info["af"], lo=float(lo),
                         hi=float(hi), fn=fn, freq=freq, npin=npin, naf=naf, dead=dead, fvar=fvar,
                         step_deg=180 / (parr_min + 1) if phase else None))
    if first_dead and dead["frac"] > 0.05:
        plan.warnings.append(
            f"{who}: o tempo morto ({dead['s'] * 1e6:.3g} us) e {dead['frac'] * 100:.1f} % do periodo "
            f"do PWM{' na maior frequencia' if fvar else ''}: cada saida do par fica ligada "
            f"~{dead['frac'] * 100:.1f} % do periodo a menos que o duty pedido. Confira se precisa de tanto.")
    if first_dead and dead["s"] < 100e-9:
        plan.warnings.append(
            f"{who}: tempo morto muito curto ({dead['s'] * 1e9:.0f} ns). Confira o atraso do driver e o "
            "tempo de desligamento das chaves: curto demais = as duas conduzem juntas por um instante.")
    sync = o.get("sincronizar") or ""
    if sync:
        if sync not in SYNC_POINTS:
            raise ConfigError(f"{who}: sincronizar '{sync}' desconhecido. Use "
                              f"{' ou '.join(SYNC_POINTS)}.")
        if fvar:
            raise ConfigError(f"{who}: o ADC sincronizado precisa de PWM com frequencia fixa (a tarefa dura "
                              "um numero inteiro de periodos dele). Tire a sincronia ou fixe a frequencia.")
        if phase:
            raise ConfigError(f"{who}: o PWM com fase nao comanda o ADC. Tire a sincronia.")
        if not center:
            raise ConfigError(f"{who}: para sincronizar o ADC, use a portadora triangular "
                              "(com dente de serra nao ha um ponto fixo longe do chaveamento).")
        if plan.sync:
            raise ConfigError(f"{who} ({pin}): so um PWM pode comandar a tarefa e o ADC; "
                              f"{plan.sync['who']} ({plan.sync['pin']}) ja faz isso.")
        plan.sync = dict(timer=tim, point=sync, parr=parr, who=who, pin=pin, freq=freq)


def freq_text(p: dict) -> str:
    """'20 kHz' ou '80 a 150 kHz (vem de CTRL.y1)'."""
    v = p.get("fvar")
    if not v:
        return f"{p['freq'] / 1e3:g} kHz"
    return f"{v['lo'] / 1e3:g} a {v['hi'] / 1e3:g} kHz (vem de {v['sig'].name})"


def _break_input(plan: Plan, board: dict, br, claim):
    """Entrada de break: desliga por hardware, na hora, as saidas do timer avancado."""
    if not isinstance(br, dict) or not br.get("pino"):
        raise ConfigError('break: informe o pino (ex.: {"pino": "PB12", "ativo": "baixo"}).')
    bins = board.get("break_in", {})
    if not bins:
        raise ConfigError(f"break: a placa {board['name']} ainda nao tem entrada de break.")
    pin = _pin_name(board, br["pino"])
    if pin not in bins:
        raise ConfigError(f"break: {pin} nao e entrada de break. Pinos de break nesta placa: "
                          f"{', '.join(bins)}.")
    claim(pin, "entrada de break")
    level = br.get("ativo") or "baixo"
    if level not in BRK_LEVELS:
        raise ConfigError(f"break: 'ativo' deve ser baixo ou alto (recebi '{level}').")
    res = br.get("resistor") or ("pull-up" if level == "baixo" else "pull-down")
    if res not in PULLS:
        raise ConfigError(f"break: resistor '{res}' desconhecido. Use nenhum, pull-up ou pull-down.")
    tim = bins[pin]["timer"]
    if tim != "TIM1":
        raise ConfigError(f"break: o firmware so usa o break do TIM1 (este pino e do {tim}).")
    if tim not in plan.pwmtim:
        pins = ", ".join(p for p, v in board["pwm_out"].items() if v["timer"] == tim)
        raise ConfigError(f"break: ele desliga as saidas PWM do {tim}, mas nenhuma saida do projeto "
                          f"usa o {tim} (pinos dele: {pins}).")
    plan.brk = dict(pin=pin, af=bins[pin]["af"], timer=tim, level=level, high=level == "alto",
                    res=res, pull=PULLS[res])
    others = [p["pin"] for p in plan.pwm if p["timer"] != tim] + [d["pin"] for d in plan.dout]
    if others:
        plan.warnings.append(
            f"break: so as saidas do {tim} desligam na hora, pelo hardware; {', '.join(others)} "
            "desligam pelo software logo depois (no maximo 1 periodo da tarefa).")


SYNC_POINTS = ("vale", "pico")
SYNC_DESC ={"vale": "no vale da portadora (meio do pulso ligado)",
             "pico": "no pico da portadora (meio do pulso desligado)"}


def _apply_sync(plan: Plan, board: dict, clk: float):
    """Tarefa e ADC andando junto com um PWM de portadora triangular.

    O timer da tarefa vira escravo do timer do PWM (parte no mesmo instante) e o periodo
    da tarefa e um numero inteiro de periodos do PWM: toda amostra cai no mesmo ponto da
    portadora (vale = contador em 0, pico = contador no topo), longe do chaveamento.
    """
    sy = plan.sync
    who, tim = sy["who"], sy["timer"]
    itr = board.get("task_timer_itr", {}).get(tim)
    if itr is None:
        ok = ", ".join(board.get("task_timer_itr", {})) or "nenhum"
        raise ConfigError(f"{who}: nesta placa o {tim} nao consegue comandar o {board['task_timer']} "
                          f"(timers que conseguem: {ok}). Use um pino de outro timer.")
    psc1 = plan.task_psc + 1
    task_ticks = (plan.task_arr + 1) * psc1        # periodo da tarefa em ciclos do timer
    pwm_ticks = 2 * sy["parr"]                       # periodo do PWM triangular
    if task_ticks % pwm_ticks:
        ts_txt = f"{plan.ts * 1e3:g} ms" if plan.ts >= 1e-3 else f"{plan.ts * 1e6:g} us"
        tp_us = pwm_ticks / clk * 1e6
        # frequencias que cabem um numero inteiro de vezes no periodo (as mais proximas)
        n0 = max(1, round(sy["freq"] * task_ticks / clk))
        good = [clk * n / task_ticks for n in range(max(1, n0 - 5000), n0 + 5000)
                if task_ticks % (2 * n) == 0 and 20 <= task_ticks // (2 * n) <= 65535]
        good.sort(key=lambda f: abs(f - sy["freq"]))
        sug = ", ".join(f"{f / 1e3:.4g} kHz" for f in sorted(good[:4], reverse=True)) or "nenhuma"
        raise ConfigError(
            f"{who}: para sincronizar, o periodo da tarefa ({ts_txt}) precisa ser um numero "
            f"inteiro de periodos do PWM ({tp_us:.4g} us). Frequencias de PWM que servem com este "
            f"periodo: {sug}. Ou use um periodo da tarefa multiplo de {tp_us:.4g} us.")
    # O ADC segue a tensao do pino durante a amostragem e so a congela no FIM dela: esse e o
    # instante da leitura. As entradas sao lidas uma depois da outra; o disparo e adiantado
    # para que os instantes de leitura fiquem centrados no ponto escolhido (com uma entrada,
    # exatamente nele). Medido na F401 (README, "ADC sincronizado"): do disparo a leitura
    # vao a amostragem + ~36 ns, que ficam como atraso.
    n_ain = len(plan.ain)
    smp, conv = _adc_timing(board)
    spread = (n_ain - 1) * conv if n_ain else 0.0    # da primeira a ultima leitura
    ahead = smp + spread / 2 if n_ain else 0.0       # do disparo ate o ponto escolhido
    lead = round(ahead * clk)
    point = 0 if sy["point"] == "vale" else sy["parr"]
    off = (point - lead) % task_ticks            # ciclos do inicio ate o 1o disparo
    k = round(off / psc1) % (plan.task_arr + 1)  # com prescaler: erro < 1 passo (desprezivel)
    tp = pwm_ticks / clk
    # Margem para o ruido do chaveamento: nenhuma borda da amostragem da 1a entrada em diante.
    # O lado que manda e o de antes do ponto (2 x ahead de largura de pulso).
    dlim = min(100.0, 2 * ahead / tp * 100)      # duty minimo (vale); no pico, 100 - dlim
    sy.update(itr=int(itr), n=task_ticks // pwm_ticks,
              cnt0=(plan.task_arr + 1 - k) % (plan.task_arr + 1),
              n_ain=n_ain, smp_us=smp * 1e6, conv_us=conv * 1e6, dlim=math.ceil(dlim - 1e-9))
    if n_ain and dlim > 25:
        cond = (f"duty de pelo menos {sy['dlim']} %" if sy["point"] == "vale"
                else f"duty de no maximo {100 - sy['dlim']} %")
        what = (f"a amostragem da entrada analogica leva {smp * 1e6:.1f} us" if n_ain == 1
                else f"as {n_ain} entradas analogicas levam {(smp + spread) * 1e6:.1f} us para serem lidas")
        plan.warnings.append(
            f"{who}: {what} e o PWM tem periodo de "
            f"{tp * 1e6:.1f} us: a leitura so fica longe do chaveamento com {cond}. "
            + ("Use um PWM mais lento." if n_ain == 1
               else "Use menos entradas analogicas ou um PWM mais lento."))


def _adc_timing(board: dict) -> tuple[float, float]:
    """(amostragem, conversao completa) de um canal, em segundos, como o firmware configura.

    Tem de bater com P2M_ADC_SMP (emitter._clock_lines) e com o prescaler do ADC no firmware.
    """
    c = board["clock"]
    apb2 = board["sysclk_mhz"] * 1e6 / c.get("apb2_div", 1)
    if board.get("family") == "stm32f1":
        f = apb2 / c["adc_div"]
        return 28.5 / f, (28.5 + 12.5) / f      # SMP 28,5 ciclos + 12,5 de conversao
    f = apb2 / 4                                 # F4: PCLK2/4
    return 56 / f, (56 + 12) / f                 # SMP 56 ciclos + 12 de conversao


MAX_PARAMS = 32


def tunable_params(plan: Plan) -> list[dict]:
    """Parametros que o painel pode mudar com a placa rodando.

    C-Script: cada elemento dos 'Parameters' do bloco. PLECS Coder: os campos float
    de <base>_P (parametros nao inline, ex.: o valor de um Constant).
    Cada item: name (como aparece no painel), ref (expressao C do endereco), value.
    """
    out: list[dict] = []
    clean = lambda s: re.sub(r"[|,=;\s]+", "_", s).strip("_") or "p"
    for b in plan.blocks:
        if b.kind == "cscript":
            exprs = param_exprs(b.cs)
            for j, vals in enumerate(b.params):
                raw = exprs[j] if j < len(exprs) else ""
                label = raw if re.fullmatch(r"[A-Za-z_]\w*", raw) else f"p{j + 1}"
                for i, v in enumerate(vals):
                    nm = label if len(vals) == 1 else f"{label}[{i}]"
                    out.append(dict(name=clean(f"{b.name}.{nm}"), ref=f"&p2m_cs{b.cs_index}_p{j}[{i}]"
                                    if b.cs_index >= 0 else None, value=float(v), block=b.name,
                                    kind="cscript", cs=b, j=j))
        elif b.coder:
            init = _coder_param_values(b.coder)
            for k, prm in enumerate(b.coder.params):
                if prm.ctype != "float":
                    continue
                out.append(dict(name=clean(f"{b.name}.{prm.name}"), ref=f"&{b.coder.base}_P.{prm.cexpr}",
                                value=init[k] if k < len(init) else 0.0, block=b.name, kind="coder"))
    return out[:MAX_PARAMS]


def _coder_param_values(m: CoderModel) -> list[float]:
    """Valores iniciais de <base>_P lidos do .c gerado (so para o simulador e a tela)."""
    for c in m.c_files:
        txt = c.read_text(encoding="utf-8", errors="replace")
        g = re.search(re.escape(m.base) + r"_Parameters\s+" + re.escape(m.base) + r"_P\s*=\s*\{(.*?)\};",
                      txt, re.S)
        if g:
            body = re.sub(r"/\*.*?\*/", " ", g.group(1), flags=re.S)
            nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", body)
            return [float(x) for x in nums]
    return []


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
