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
    task_psc: int = 0              # prescaler do timer da tarefa (timer de 16 bits)
    sync: dict | None = None       # tarefa e ADC comandados por um PWM (vale/pico)
    auto_arm: bool = False         # liga as saidas sozinha ao energizar (sem painel)
    button: str | None = None      # botao da placa que desarma (se o pino estiver livre)
    wdg: tuple = (2, 500)          # watchdog (IWDG): prescaler (PR) e recarga (RLR)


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
                f"{ts * 1e6:g} us. No PLECS, o que vale e o 'Discretization step size' em "
                f"Coder > Coder options (nao o Sample time do subsistema); blocos discretos dentro "
                f"dele com periodo fixo (Transfer Fcn, PID) tambem. Ajuste e gere de novo.")
        if b.kind == "cscript" and b.ts and abs(b.ts - ts) > 1e-9 * ts:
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
            lim_lo, lim_hi = _limits(who, e.get("limite"))
            plan.ain.append(dict(pin=pin, ch=board["analog_in"][pin], sig=s,
                                 scale=float(e.get("escala", 1.0)),
                                 offset=float(e.get("offset", 0.0)),
                                 lim_lo=lim_lo, lim_hi=lim_hi))
        elif fn == "digital":
            pulls = {"nenhum": 0, "pull-up": 1, "pull-down": 2}
            res = e.get("resistor") or "nenhum"
            if res not in pulls:
                raise ConfigError(f"{who}: resistor '{res}' desconhecido. Use nenhum, pull-up ou pull-down.")
            pull = pulls[res]
            plan.din.append(dict(pin=pin, sig=s, invert=int(bool(e.get("invertido"))), pull=pull))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use analogica, digital ou bloco).")
    if len(plan.ain) > 4:
        raise ConfigError("A placa le no maximo 4 entradas analogicas sincronizadas "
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
            try:
                freq = float(o.get("freq_pwm", 20000))
            except (TypeError, ValueError):
                freq = 0.0
            if not freq > 0:
                raise ConfigError(f"{who}: frequencia do PWM invalida ({o.get('freq_pwm')}).")
            center = o.get("portadora", "triangular" if fn == "pwm" else "dente") == "triangular"
            div = 2 if center else 1
            parr = round(clk / freq / div) - (0 if center else 1)
            fmin = clk / div / 65536
            if parr > 65535:
                raise ConfigError(f"{who}: {freq:g} Hz e baixo demais para o timer de 16 bits "
                                  f"(minimo {fmin:.0f} Hz com portadora "
                                  f"{'triangular' if center else 'dente'}).")
            if parr < 20:
                raise ConfigError(f"{who}: {freq:g} Hz e alto demais: o duty ficaria com menos de "
                                  f"20 degraus (maximo ~{clk / div / 20 / 1e3:.0f} kHz).")
            prev = plan.pwmtim.get(info["timer"])
            if prev and (prev["arr"], prev["center"]) != (parr, center):
                raise ConfigError(f"{who}: {info['timer']} ja foi configurado com outra "
                                  "frequencia/portadora por outra saida do mesmo timer.")
            plan.pwmtim[info["timer"]] = dict(arr=parr, center=center)
            lo, hi = o.get("faixa", [0.0, board["adc_vref"] if fn == "analogica" else 1.0])
            if float(lo) == float(hi):
                raise ConfigError(f"{who}: a faixa vai de {lo} a {hi}; os dois valores precisam ser "
                                  "diferentes (o primeiro vira 0 % e o segundo 100 %).")
            plan.pwm.append(dict(pin=pin, sig=s, timer=info["timer"], ch=info["ch"],
                                 af=info["af"], lo=float(lo), hi=float(hi), fn=fn, freq=freq))
            sync = o.get("sincronizar") or ""
            if sync:
                if sync not in SYNC_POINTS:
                    raise ConfigError(f"{who}: sincronizar '{sync}' desconhecido. Use "
                                      f"{' ou '.join(SYNC_POINTS)}.")
                if not center:
                    raise ConfigError(f"{who}: para sincronizar o ADC, use a portadora triangular "
                                      "(com dente de serra nao ha um ponto fixo longe do chaveamento).")
                if plan.sync:
                    raise ConfigError(f"{who} ({pin}): so um PWM pode comandar a tarefa e o ADC; "
                                      f"{plan.sync['who']} ({plan.sync['pin']}) ja faz isso.")
                plan.sync = dict(timer=info["timer"], point=sync, parr=parr, who=who, pin=pin,
                                 freq=freq)
        elif fn == "digital":
            plan.dout.append(dict(pin=pin, sig=s, thr=float(o.get("limiar", 0.5))))
        else:
            raise ConfigError(f"{who}: funcao '{fn}' desconhecida (use pwm, analogica ou digital).")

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


SYNC_POINTS = ("vale", "pico")
SYNC_DESC = {"vale": "no vale da portadora (meio do pulso ligado)",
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
    # As entradas analogicas sao lidas uma depois da outra; o disparo e adiantado para
    # que a janela de leitura fique centrada no ponto escolhido (vale ou pico).
    n_ain = len(plan.ain)
    smp, conv = _adc_timing(board)
    span = (n_ain - 1) * conv + smp if n_ain else 0.0
    lead = round(span / 2 * clk)
    point = 0 if sy["point"] == "vale" else sy["parr"]
    off = (point - lead) % task_ticks            # ciclos do inicio ate o 1o disparo
    k = round(off / psc1) % (plan.task_arr + 1)  # com prescaler: erro < 1 passo (desprezivel)
    tp = pwm_ticks / clk
    dlim = min(100.0, span / tp * 100)           # duty minimo (vale) para caber no pulso
    sy.update(itr=int(itr), n=task_ticks // pwm_ticks,
              cnt0=(plan.task_arr + 1 - k) % (plan.task_arr + 1),
              n_ain=n_ain, span_us=span * 1e6, dlim=dlim)
    if n_ain and span > tp / 4:
        cond = (f"duty de pelo menos {dlim:.0f} %" if sy["point"] == "vale"
                else f"duty de no maximo {100 - dlim:.0f} %")
        what = (f"a entrada analogica leva {span * 1e6:.1f} us para ser lida" if n_ain == 1
                else f"as {n_ain} entradas analogicas levam {span * 1e6:.1f} us para serem lidas")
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
