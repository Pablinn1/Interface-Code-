"""Leitura de arquivos .plecs (formato texto do PLECS) e extracao de blocos C-Script.

O formato .plecs e uma arvore de blocos:  Chave valor  |  Chave { ... }
Valores podem ser strings "..." continuadas em linhas seguintes (que comecam
com aspas), strings em base64 (prefixo `base64`), listas [ ... ] ou palavras.
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

from .plecs_vars import evaluate, read_vars

# --------------------------------------------------------------------------
# Tokenizer / parser generico
# --------------------------------------------------------------------------

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "0": "\0"}


def _unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append(_ESCAPES.get(s[i + 1], s[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


@dataclass
class Node:
    """Um bloco { } do arquivo. `items` preserva ordem e repeticoes."""
    kind: str
    items: list = field(default_factory=list)  # [(key, value|Node)]

    def get(self, key, default=None):
        for k, v in self.items:
            if k == key:
                return v
        return default

    def children(self, key):
        return [v for k, v in self.items if k == key and isinstance(v, Node)]


class _Parser:
    def __init__(self, text: str):
        self.lines = text.splitlines()

    def parse(self) -> Node:
        self.i = 0
        root = Node("root")
        self._block(root, top=True)
        return root

    def _read_value(self, rest: str):
        """rest = texto apos a chave na linha atual. Consome linhas de continuacao."""
        rest = rest.strip()
        is_b64 = False
        if rest.startswith("base64 "):
            is_b64, rest = True, rest[len("base64 "):].strip()
        if rest.startswith('"'):
            parts = re.findall(r'"((?:[^"\\]|\\.)*)"', rest)
            # linhas seguintes que comecam com aspas continuam a string
            while self.i < len(self.lines) and self.lines[self.i].startswith('"'):
                parts += re.findall(r'"((?:[^"\\]|\\.)*)"', self.lines[self.i])
                self.i += 1
            raw = "".join(parts)
            if is_b64:
                return base64.b64decode(raw).decode("utf-8", errors="replace")
            return _unescape(raw)
        if rest.startswith("[") and "]" not in rest:
            buf = [rest]
            while self.i < len(self.lines) and "]" not in buf[-1]:
                buf.append(self.lines[self.i].strip())
                self.i += 1
            return " ".join(buf)
        return rest

    def _block(self, node: Node, top=False):
        while self.i < len(self.lines):
            line = self.lines[self.i].strip()
            self.i += 1
            if not line:
                continue
            if line == "}":
                return
            m = re.match(r"([A-Za-z_][\w]*)\s*(.*)$", line)
            if not m:
                continue
            key, rest = m.group(1), m.group(2)
            if rest == "{":
                child = Node(key)
                self._block(child)
                node.items.append((key, child))
            else:
                node.items.append((key, self._read_value(rest)))


def parse_plecs(path: str | Path) -> Node:
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:   # modelos antigos/Windows: Latin-1 (cp1252)
        text = raw.decode("cp1252", errors="replace")
    return _Parser(text).parse()


# --------------------------------------------------------------------------
# C-Script
# --------------------------------------------------------------------------

CODE_SECTIONS = ("Declarations", "StartFcn", "OutputFcn", "UpdateFcn",
                 "DerivativeFcn", "TerminateFcn")


@dataclass
class CScript:
    path: str                 # ex.: "F303/C-Script"
    params: dict              # Variable -> Value (setup)
    code: dict                # secao -> codigo C
    vars: dict = field(default_factory=dict)   # variaveis do modelo que o bloco enxerga

    @property
    def name(self):
        return self.path.split("/")[-1]

    def widths(self, key) -> list[int]:
        """NumInputs/NumOutputs: escalar ou vetor -> lista de larguras por terminal."""
        return parse_int_vector(self.params.get(key, "1"), key)

    @property
    def num_disc_states(self) -> int:
        return parse_int_vector(self.params.get("NumDiscStates", "0"), "NumDiscStates")[0]

    @property
    def num_cont_states(self) -> int:
        return parse_int_vector(self.params.get("NumContStates", "0"), "NumContStates")[0]

    @property
    def num_zc(self) -> int:
        return parse_int_vector(self.params.get("NumZCSignals", "0"), "NumZCSignals")[0]

    @property
    def sample_time(self) -> float | None:
        """Periodo discreto do bloco (s). None se nao for numerico/discreto."""
        ts = self.params.get("Ts", "").strip()
        v = evaluate(ts, self.vars)            # numero, conta (1/25e3) ou variavel do modelo (T)
        return v[0] if v and v[0] > 0 else None


def parse_int_vector(text: str, what: str) -> list[int]:
    t = text.strip().strip("[]").replace(",", " ").split()
    try:
        return [int(float(x)) for x in t] or [0]
    except ValueError:
        raise ValueError(
            f"O campo {what} do C-Script usa uma expressao ('{text}'). "
            "Use numeros diretos no bloco ou informe o valor no arquivo de projeto.")


def _mask_vars(comp: Node, env: dict) -> dict:
    """Subsistema com mascara tem as proprias variaveis: os parametros dela (e o que ela calcula)."""
    own = [p for p in comp.children("Parameter") if p.get("Prompt") is not None and p.get("Variable")]
    if not own:
        return env
    inner = {}
    for p in own:
        v = evaluate(p.get("Value", ""), env)
        if v is not None:
            inner[p.get("Variable")] = v[0] if len(v) == 1 else v
    return read_vars(comp.get("MaskInit"), inner)


def _walk(node: Node, prefix: str, out: list, env: dict):
    for comp in node.children("Component"):
        name = comp.get("Name", "?").replace("\n", " ")
        path = f"{prefix}/{name}" if prefix else name
        if comp.get("Type") == "CScript":
            params, code = {}, {}
            for p in comp.children("Parameter"):
                var, val = p.get("Variable"), p.get("Value", "")
                if var in CODE_SECTIONS:
                    code[var] = val
                elif var:
                    params[var] = val
            out.append(CScript(path, params, code, env))
        for sch in comp.children("Schematic"):
            _walk(sch, path, out, _mask_vars(comp, env))


def find_cscripts(path: str | Path) -> list[CScript]:
    root = parse_plecs(path)
    out: list[CScript] = []
    plecs = root.children("Plecs")
    for top in plecs or [root]:
        for sch in top.children("Schematic"):
            _walk(sch, "", out, read_vars(top.get("InitializationCommands")))
    return out
