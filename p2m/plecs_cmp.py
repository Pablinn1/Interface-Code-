"""Compara uma captura do osciloscópio da placa com uma curva do PLECS.

A curva vem de dois jeitos:
  - o programa pede ao PLECS (XML-RPC) para simular o modelo e salvar o que está num Scope;
  - a pessoa exporta o Scope para CSV e abre o arquivo aqui.

O instante zero da placa não tem relação com o da simulação. Por isso a captura desliza sobre a
curva, de período em período (ou de ponto em ponto, na captura dentro do período), e fica onde a diferença é menor. O mesmo deslocamento vale para todos
os sinais: se um deles estiver atrasado em relação aos outros, isso continua aparecendo.
"""
from __future__ import annotations

import bisect
import csv
import heapq
import http.client
import io
import math
import re
import struct
import sys
import tempfile
import xmlrpc.client
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from .generator import ConfigError
from .plecs_reader import parse_plecs
from .plecs_vars import read_vars

PORT = 1080                      # porta padrão do XML-RPC do PLECS
MAX_CURVES = 24                  # curvas de um Scope (as demais são ignoradas, com aviso)
COARSE = 64                      # amostras usadas na busca do instante
KEEP = 8                         # melhores instantes guardados por par de sinais
MAX_DRAW = 3000                  # pontos por curva mandados para a tela

HELP_RPC = ("Para o programa falar com o PLECS:\n"
            "1. Abra o PLECS.\n"
            "2. No menu File, abra PLECS Preferences.\n"
            "3. Ligue a opção XML-RPC interface e deixe a porta 1080.\n"
            "Sem isso, faça o Build à mão no PLECS, ou exporte o Scope para CSV e use “Abrir curva”.")


@dataclass
class Ref:
    """Curvas do PLECS: um tempo só e um valor por ponto em cada curva."""
    names: list
    t: array
    v: list
    source: str = ""
    notes: list = field(default_factory=list)
    sigs: list = field(default_factory=list)             # nome do sinal no PLECS ("CTRL:3"), sem o do gráfico


# --------------------------------------------------------------- arquivos

class _Reader:
    """Leitura sequencial do .trace (números em big-endian, textos em UTF-16)."""

    def __init__(self, data: bytes):
        self.b, self.p = data, 0

    def u32(self) -> int:
        v = struct.unpack_from(">I", self.b, self.p)[0]
        self.p += 4
        return v

    def f64(self) -> float:
        v = struct.unpack_from(">d", self.b, self.p)[0]
        self.p += 8
        return v

    def text(self) -> str:
        n = self.u32()
        if n == 0xFFFFFFFF:
            return ""
        if n % 2 or n > 4000 or self.p + n > len(self.b):
            raise ValueError("texto inválido")
        s = self.b[self.p:self.p + n].decode("utf-16-be")
        self.p += n
        return s

    def vector(self, size: int | None = None) -> array:
        if self.u32() != 1:
            raise ValueError("tipo de dado desconhecido")
        self.p += 24                                     # máximo, mínimo e um campo zerado
        n = struct.unpack_from(">Q", self.b, self.p)[0]
        self.p += 8
        if n * 8 > len(self.b) - self.p or (size is not None and n != size):
            raise ValueError("tamanho não confere")
        a = array("d")
        a.frombytes(self.b[self.p:self.p + 8 * n])
        if sys.byteorder == "little":
            a.byteswap()
        self.p += 8 * n
        return a


def _labels(plots: list) -> list:
    """Nome de cada curva: 'gráfico: sinal'. Repetidos ganham um número."""
    out, seen = [], {}
    for title, sigs in plots:
        for k, s in enumerate(sigs):
            nm = " ".join((f"{title}: {s}" if title and s else title or s or f"curva {k + 1}").split())
            seen[nm] = seen.get(nm, 0) + 1
            out.append(nm if seen[nm] == 1 else f"{nm} ({seen[nm]})")
    return out


def _find_time(data: bytes, start: int, end: float) -> int:
    """Onde começa o vetor do tempo: 1, máximo, mínimo, 0, tamanho e os valores, do mínimo ao máximo.

    O máximo pode não ser igual ao fim da simulação: num sinal amostrado o último instante vem
    arredondado (1,5999999999999999 no lugar de 1,6) ou é a última amostra antes do fim.
    """
    for k in range(start, min(start + 4096, len(data) - 44)):
        if data[k:k + 4] != b"\0\0\0\1" or data[k + 20:k + 28] != bytes(8):
            continue
        hi, lo = struct.unpack_from(">dd", data, k + 4)
        n = struct.unpack_from(">Q", data, k + 28)[0]
        last = k + 36 + 8 * (n - 1)
        if n and last + 8 <= len(data) and lo <= hi <= end + 1e-9 * abs(end) \
                and struct.unpack_from(">d", data, k + 36)[0] == lo and struct.unpack_from(">d", data, last)[0] == hi:
            return k
    raise ValueError("não achei o tempo")


def read_trace(data: bytes, source: str = "") -> Ref:
    """Lê o arquivo .trace que o Scope do PLECS salva. Com várias curvas guardadas, vale a última."""
    r = _Reader(data)
    try:
        if r.u32() != 2:
            raise ValueError("versão desconhecida")
        plots = []
        for _ in range(_small(r.u32())):
            title = r.text()
            plots.append((title, [r.text() for _ in range(_small(r.u32()))]))
        traces = _small(r.u32())
        if not traces or not any(s for _, s in plots) or r.p >= len(data):
            raise ConfigError("Este Scope está vazio. Rode a simulação no PLECS e tente de novo.")
        t, v = array("d"), []
        for _ in range(traces):
            r.text()
            r.f64()                                      # início e fim da simulação
            end = r.f64()
            r.p = _find_time(data, r.p, end)             # depois do fim vem um cabeçalho de tamanho variável
            t, v = r.vector(), []
            for _, sigs in plots:
                if r.u32() != len(sigs):
                    raise ValueError("número de sinais não confere")
                v += [r.vector(len(t)) for _ in sigs]
        if r.p != len(data):
            raise ValueError("sobraram dados")
    except (ValueError, struct.error, UnicodeDecodeError) as e:
        raise ConfigError("Não reconheci o arquivo .trace do PLECS (pode ser de outra versão). "
                          f"Exporte o Scope para CSV e abra o CSV aqui.\n\nDetalhes tecnicos:\n{e}")
    return _checked(Ref(_labels(plots), t, v, source, sigs=[s for _, sg in plots for s in sg]))


def _small(n: int) -> int:
    if n > 1000:
        raise ValueError("contagem inválida")
    return n


def read_csv(text: str, source: str = "") -> Ref:
    """Lê o CSV exportado de um Scope (ou de uma captura deste programa): tempo na 1ª coluna."""
    text = text.lstrip("\ufeff")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    bare = re.sub(r'"[^"]*"', "", first)                 # separador dentro de aspas não conta
    sep = ";" if ";" in bare else "\t" if "\t" in bare else ","
    num = (lambda s: float(s.replace(",", "."))) if sep != "," else float
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep) if any(c.strip() for c in r)]
    if not rows:
        raise ConfigError("O arquivo está vazio.")
    try:
        [num(c) for c in rows[0]]
        head = ["t"] + [f"curva {k}" for k in range(1, len(rows[0]))]
    except ValueError:
        head, rows = rows[0], rows[1:]
    w = len(head)
    if w < 2 or not rows:
        raise ConfigError("O arquivo precisa ter o tempo na primeira coluna e pelo menos um sinal.")
    t, v = array("d"), [array("d") for _ in range(w - 1)]
    for k, r in enumerate(rows, 2):
        try:
            x = [num(c) if c.strip() else math.nan for c in r[:w]]
        except ValueError:
            raise ConfigError(f"A linha {k} do arquivo não tem só números. Exporte de novo pelo Scope do PLECS.")
        if len(x) != w:
            raise ConfigError(f"A linha {k} do arquivo tem {len(x)} colunas, mas o cabeçalho tem {w}.")
        t.append(x[0])
        for a, b in zip(v, x[1:]):
            a.append(b)
    sigs = [h.strip() for h in head[1:]]
    return _checked(Ref(_labels([("", [s]) for s in sigs]), t, v, source, sigs=sigs))


def _checked(ref: Ref) -> Ref:
    if len(ref.t) < 2:
        raise ConfigError("A curva tem menos de dois pontos.")
    if not all(b >= a for a, b in zip(ref.t, ref.t[1:])):          # NaN também cai aqui
        raise ConfigError("O tempo da curva volta para trás. Exporte de novo, com uma simulação só.")
    if len(ref.v) > MAX_CURVES:
        ref.notes.append(f"O Scope tem {len(ref.v)} curvas; usei as {MAX_CURVES} primeiras.")
        ref.names, ref.v, ref.sigs = (x[:MAX_CURVES] for x in (ref.names, ref.v, ref.sigs))
    return ref


def read_file(path: str | Path) -> Ref:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"Arquivo não encontrado: {p}")
    if p.suffix.lower() == ".trace":
        return read_trace(p.read_bytes(), p.name)
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    return read_csv(text, p.name)


# --------------------------------------------------------------- PLECS

def list_scopes(model: str | Path) -> list:
    """Caminho de cada Scope do modelo, como o PLECS os chama (sem o nome do modelo)."""
    out = []

    def walk(node, prefix):
        for comp in node.children("Component"):
            name = comp.get("Name", "?")
            if comp.get("Type") == "Scope":
                out.append(prefix + name)
            for sch in comp.children("Schematic"):
                walk(sch, prefix + name + "/")

    for top in parse_plecs(Path(model)).children("Plecs"):
        for sch in top.children("Schematic"):
            walk(sch, "")
    return out


def model_vars(model: str | Path, params: dict) -> tuple[dict, list]:
    """Valores da placa que valem para a simulação: só variáveis simples da Initialization do modelo.

    `params`: {"BLOCO.nome": valor}. Devolve (variáveis a mudar, avisos). O que já é igual no modelo fica
    como está: o número de lá tem mais casas que o da placa (32 bits).
    """
    known = {}
    for top in parse_plecs(Path(model)).children("Plecs"):
        known = read_vars(top.get("InitializationCommands"))
    found, notes = {}, []
    for full, val in params.items():
        nm = full.rsplit(".", 1)[-1]
        if not isinstance(val, (int, float)) or not math.isfinite(val) or not isinstance(known.get(nm), float):
            continue
        found.setdefault(nm, []).append(float(val))
    out = {}
    for nm, vals in found.items():
        if any(abs(x - vals[0]) > 1e-6 * abs(vals[0]) for x in vals):
            notes.append(f"{nm} tem valores diferentes em dois blocos da placa: simulei com o do modelo.")
        elif abs(vals[0] - known[nm]) > 1e-6 * abs(known[nm]):
            out[nm] = float(f"{vals[0]:.7g}")
    return out, notes


class _Transport(xmlrpc.client.Transport):
    timeout = 1800

    def make_connection(self, host):
        if not self._connection or host != self._connection[0]:
            self._connection = host, http.client.HTTPConnection(host, timeout=self.timeout)
        return self._connection[1]


def plecs_online(port: int = PORT) -> bool:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        c.connect()
        return True
    except OSError:
        return False
    finally:
        c.close()


def plecs_server(port: int = PORT, timeout: float = 1800):
    """Ligação com o PLECS aberto."""
    if not plecs_online(port):
        raise ConfigError("O PLECS não respondeu.\n" + HELP_RPC)
    tr = _Transport()
    tr.timeout = timeout
    return xmlrpc.client.ServerProxy(f"http://127.0.0.1:{port}/RPC2", transport=tr, allow_none=True)


def rpc_text(e: xmlrpc.client.Fault) -> str:
    """A mensagem do PLECS sem os prefixos do protocolo."""
    return re.sub(r"^method execution error:\s*|^(Simulation|Code generation) error:\s*(Error:\s*)?", "", e.faultString)


def run_plecs(model: str | Path, scope: str, variables: dict, port: int = PORT) -> Ref:
    """Simula no PLECS e devolve as curvas do Scope. Um modelo já aberto é usado como está na tela."""
    model = Path(model).resolve()
    srv = plecs_server(port)
    try:
        srv.plecs.load(str(model).replace("\\", "/"))
        srv.plecs.simulate(model.stem, {"ModelVars": variables} if variables else {})
        with tempfile.TemporaryDirectory(prefix="plecs2mcu_") as d:
            srv.plecs.scope(f"{model.stem}/{scope}", "SaveTraces", d.replace("\\", "/") + "/curva")
            data = (Path(d) / "curva.trace").read_bytes()
    except xmlrpc.client.Fault as e:
        msg = rpc_text(e)
        if "already loaded from different location" in msg:
            raise ConfigError(f"O PLECS está com outro modelo de mesmo nome aberto ({model.stem}), de outra pasta. "
                              "Feche-o no PLECS e tente de novo.")
        if "Cannot find scope" in msg:
            raise ConfigError(f"Não achei o Scope {scope} no modelo que está no PLECS. Se o PLECS estiver com uma janela "
                              "aberta, responda a ela e tente de novo. Se o nome do Scope mudou, salve o modelo antes.")
        raise ConfigError(f"O PLECS não conseguiu simular {model.stem}.\n\nDetalhes tecnicos:\n{msg}")
    except (OSError, http.client.HTTPException, xmlrpc.client.Error) as e:
        raise ConfigError(f"Perdi o contato com o PLECS no meio da simulação.\n\nDetalhes tecnicos:\n{e}")
    ref = read_trace(data, f"{model.stem} · {' '.join(scope.split())}")
    if variables:
        ref.notes.append("Simulado com os valores da placa: " +
                         ", ".join(f"{k} = {v:g}".replace(".", ",") for k, v in variables.items()) + ".")
    return ref


# --------------------------------------------------------------- comparação

def _grid(ref: Ref, step: float) -> tuple[int, list]:
    """Valor de cada curva nos instantes k·step. Devolve (primeiro k, [valores por curva]).

    Num instante com dois pontos (sinal discreto que mudou ali), vale o de depois da mudança: é o que a
    placa calcula naquele período.
    """
    t, eps = ref.t, 1e-6 * step
    k0, k1 = math.ceil((t[0] - eps) / step), math.floor((t[-1] + eps) / step)
    pos, i, last = [], 0, len(t) - 1
    for k in range(k0, k1 + 1):
        x = k * step
        while i < last and t[i + 1] <= x + eps:
            i += 1
        if i == last or t[i] >= x - eps or t[i + 1] <= t[i]:
            pos.append((i, 0.0))
        else:
            pos.append((i, (x - t[i]) / (t[i + 1] - t[i])))
    return k0, [[v[i] if not f else v[i] + (v[i + 1] - v[i]) * f for i, f in pos] for v in ref.v]


def _stats(a: list) -> tuple[float, float, float, float]:
    """(faixa, escala do erro, espalhamento, maior módulo) de um sinal da placa."""
    x = [v for v in a if math.isfinite(v)]
    if not x:
        return 0.0, 1.0, 0.0, 0.0
    lo, hi = min(x), max(x)
    big, m = max(abs(lo), abs(hi)), sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / len(x))
    return hi - lo, max(hi - lo, 1e-3 * big, 1e-12), sd, big


def _by_name(names: list, sigs: list) -> dict:
    """O que os nomes já dizem: {canal: curvas possíveis} (lista vazia: o sinal não está no Scope).

    O PLECS chama a 3ª saída do C-Script CTRL de "CTRL:3" (ou só "CTRL", se ela for a única); na placa ela
    é CTRL.y2. Canal ausente da resposta: os nomes não dizem nada (circuito desenhado, por exemplo).
    """
    out = {}
    for c, nm in enumerate(names):
        same = [g for g, s in enumerate(sigs) if s == nm]     # arquivo salvo por este painel: outra captura
        if same:
            out[c] = same
            continue
        m = re.fullmatch(r"(.+)\.y(\d+)(?:\.\d+)?", nm)
        if not m:
            continue
        blk = re.escape(m.group(1))
        ports = [re.search(rf"(?:^|[\s/]){blk}(?::(\d+))?$", s) for s in sigs]
        if any(ports):
            out[c] = [g for g, q in enumerate(ports) if q and int(q.group(1) or 1) == int(m.group(2)) + 1]
    return out


def compare(cap: dict, ref: Ref, ts: float, pairs: dict | None = None, shift: int | None = None) -> dict:
    """Compara a captura `cap` (do osciloscópio da placa) com `ref`.

    pairs: {canal: índice da curva, ou None para não comparar}; canal ausente = o programa escolhe.
    shift: passo da simulação que cai na 1ª amostra (1 passo = 1 período, ou 1 ponto na captura dentro do período);
    None = o programa procura.
    """
    data, n, dt, pre = cap["data"], cap["n"], cap["dt"], cap["pre"]
    # dentro do período, com gatilho, a 1ª amostra pode cair em qualquer ponto: por isso o passo é o da captura
    step = min(dt, ts)
    d = round(dt / step)                                 # distância entre amostras, em passos
    if abs(d * step - dt) > 1e-3 * step or abs(round(ts / step) * step - ts) > 1e-3 * step:
        raise ConfigError("O passo da captura não combina com o período da tarefa.")
    # a placa manda os tempos com 6 algarismos: em 1 s de simulação isso já desloca a conta em microssegundos
    step = ts / max(1, round(ts / dt))
    dt = d * step
    k0, grid = _grid(ref, step)
    size = len(grid[0])
    if size < 2:
        raise ConfigError("A simulação é mais curta que um período da placa. Aumente o Stop time no PLECS.")
    pairs = {int(c): (None if x is None else int(x)) for c, x in (pairs or {}).items()}
    if any(x is not None and not 0 <= x < len(grid) for x in pairs.values()):
        raise ConfigError("Curva inexistente.")
    st = [_stats(a) for a in data]
    named = _by_name(cap.get("names") or [], ref.sigs)
    taken = {g for gs in named.values() for g in gs}
    free = [g for g in range(len(grid)) if g not in taken]
    opts = {c: ([] if pairs[c] is None else [pairs[c]]) if c in pairs else named.get(c, free) for c in range(len(data))}
    chans = [c for c in opts if opts[c]]
    moving = [c for c in chans if st[c][0] > 1e-4 * st[c][3]]

    # a 1ª amostra pode cair antes do começo da simulação (até o gatilho: a placa ainda não estava armada)
    lo, hi = k0 - pre * d, k0 + size - 1 - (n - 1) * d
    if size - 1 < (n - 1) * d:                           # simulação mais curta que a captura: basta metade
        hi = k0 + size - 1 - (n - 1) // 2 * d
        if hi < lo:
            raise ConfigError(f"A simulação dura {_ms(ref.t[-1] - ref.t[0])} e a captura, {_ms((n - 1) * dt)}. "
                              "Aumente o Stop time no PLECS ou escolha uma janela menor.")

    def rms(c, g, s, idx, stop=math.inf):
        """Erro típico do canal c contra a curva g, relativo à escala do canal."""
        a, b, base, tot, used = data[c], grid[g], s - k0, 0.0, 0
        lim = stop * stop * st[c][1] ** 2 * len(idx) if stop < math.inf else math.inf
        for i in idx:
            j = base + i * d
            if 0 <= j < size:
                e = a[i] - b[j]
                if e == e:                               # ignora amostra inválida (NaN)
                    tot += e * e
                    used += 1
                    if tot > lim:
                        return math.inf
        if used < 2 or used < len(idx) // 3:
            return math.inf
        return math.sqrt(tot / used) / st[c][1] * (len(idx) / used)

    def edge(c, g, s, idx):
        """Como rms, mas com peso maior nos erros grandes: num degrau, um período fora do lugar aparece ali."""
        a, b, base = data[c], grid[g], s - k0
        e = [a[i] - b[base + i * d] for i in idx if 0 <= base + i * d < size]
        e = [x for x in e if x == x]
        return (sum(x ** 4 for x in e) / len(e)) ** 0.25 / st[c][1] if len(e) > 1 else math.inf

    def total(s, idx, err=rms):
        """Nota do instante s (0 = igual, 1 = nada parecido), com cada curva valendo para um sinal só.

        Sem isso, num Scope com uma curva, vários sinais se apoiariam nela e um trecho parado ganharia do certo.
        """
        got, busy, score = set(), set(), 0.0
        for e, c, g in sorted((min(1.0, err(c, g, s, idx)), c, g) for c in moving for g in opts[c]):
            if c not in got and (g not in busy or c in pairs):
                got.add(c)
                busy.add(g)
                score += e
        return score / len(got)

    every = range(n)
    notes = list(ref.notes)
    auto = shift is None
    if not auto:
        s = max(lo, min(hi, int(shift)))
    elif not moving:
        s = hi
        notes.append("Nenhum sinal variou na captura, então não dá para achar o instante: "
                     "comparei com o fim da simulação.")
    else:
        few = sorted({round(k * (n - 1) / (COARSE - 1)) for k in range(COARSE)}) if n > COARSE else list(every)
        few = [few[(k * 29) % len(few)] for k in range(len(few))] if math.gcd(29, len(few)) == 1 else few
        # os que mais ajudam a localizar; com poucas curvas, todos: os primeiros podem nem estar no Scope
        guide = sorted(moving, key=lambda c: -st[c][2] / st[c][1])[:3 if len(grid) > 3 else None]
        cand = set()
        for c in guide:
            for g in opts[c]:
                best = []                                # maior erro no topo: sai quando chega um melhor
                for s in range(lo, hi + 1):
                    e = rms(c, g, s, few, -best[0][0] if len(best) == KEEP else math.inf)
                    if e < math.inf:
                        (heapq.heappushpop if len(best) == KEEP else heapq.heappush)(best, (-e, -s))
                cand |= {-s for _, s in best}
        if not cand:
            cand = {hi}
        top = heapq.nsmallest(6, ((total(s, few), s) for s in cand))
        near = min(12, math.ceil(n / COARSE) * d + 1)      # a busca pula amostras: confere em volta
        around = {x for _, s in top for x in range(max(lo, s - near), min(hi, s + near) + 1)}
        fine = heapq.nsmallest(4, ((total(s, few), s) for s in around))
        q, s = min((total(s, every), s) for _, s in fine)
        # um período para o lado pode quase empatar: atraso pequeno num sinal compensado por outro. Decidem os degraus
        side = [x for x in range(max(lo, s - 2), min(hi, s + 2) + 1) if total(x, every) <= 1.5 * q + 1e-9]
        s = min((total(x, every, edge), x) for x in side)[1]

    rows, base = [dict(ch=c, curve=None, fixed=c in pairs) for c in range(len(data))], s - k0
    offset = (s + pre * d) * step                 # instante da simulação no t = 0 da captura
    fit = sorted((rms(c, g, s, every), c, g) for c in chans for g in opts[c])
    busy = set()
    for q, c, g in fit:                                  # do mais parecido para o menos: uma curva por sinal
        if rows[c]["curve"] is not None or (g in busy and c not in pairs):
            continue
        # os nomes ou a pessoa disseram qual é: vale, mesmo diferente. Senão, só o que se parece
        if c not in pairs and c not in named and q > 0.25 and not q * st[c][1] <= 0.01 * st[c][3]:
            continue
        smp = [grid[g][base + i * d] if 0 <= base + i * d < size else None for i in every]
        diff = [(abs(a - b), i) for i, (a, b) in enumerate(zip(data[c], smp)) if b is not None and math.isfinite(a - b)]
        if not diff:
            continue
        busy.add(g)
        worst, at = max(diff, key=lambda x: x[0])
        rows[c].update(curve=g, max=worst, at=(at - pre) * dt, span=st[c][0], used=len(diff), ref=smp,
                       rms=math.sqrt(sum(e * e for e, _ in diff) / len(diff)),
                       line=_window(ref, g, offset - pre * dt, n * dt, offset))
    used = max((r["used"] for r in rows if "used" in r), default=0)
    if used and used < n:
        notes.append(f"Comparei {used} de {n} amostras: as outras caem fora da simulação.")
    if auto and moving and all(rows[c]["curve"] is None or rows[c]["rms"] > 0.3 * st[c][1] for c in moving):
        notes.append("Não achei na simulação um trecho parecido com a captura. Confira se é o mesmo modelo, "
                     "com os mesmos valores, e se a simulação passa pelo trecho capturado.")
    return dict(seq=cap["seq"], rows=rows, shift=s, lo=lo, hi=hi, auto=auto, offset=offset, notes=notes,
                unit="período" if step >= ts else "ponto",
                curves=ref.names, source=ref.source, start=ref.t[0], end=ref.t[-1])


def _ms(x: float) -> str:
    return (f"{x * 1e3:.4g} ms" if x < 1 else f"{x:.4g} s").replace(".", ",")


def _window(ref: Ref, g: int, t0: float, width: float, zero: float) -> list:
    """Trecho da curva para desenhar, no tempo da captura: [[t...], [v...]]."""
    a = max(0, bisect.bisect_left(ref.t, t0) - 1)
    b = min(len(ref.t), bisect.bisect_right(ref.t, t0 + width) + 1)
    if b - a <= MAX_DRAW:
        idx = range(a, b)
    else:                                                # muitos pontos: menor e maior de cada trecho
        idx, blk, v = [], math.ceil((b - a) / (MAX_DRAW // 2)), ref.v[g]
        for k in range(a, b, blk):
            r = range(k, min(b, k + blk))
            idx += sorted({min(r, key=v.__getitem__), max(r, key=v.__getitem__)})
    return [[ref.t[i] - zero for i in idx], [ref.v[g][i] for i in idx]]
