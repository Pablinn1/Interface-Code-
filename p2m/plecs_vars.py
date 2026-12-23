"""Variaveis definidas no proprio modelo do PLECS (Simulation Parameters > Initialization).

Quem escreve o Sample time como 'T' e os parametros como 'Vref, Kp, Ki' nao precisa digitar os
valores de novo: aqui sao lidas as linhas simples 'nome = conta'. O resto (if, for, funcoes proprias,
plecs('set', ...)) nao e interpretado: a variavel fica desconhecida e o programa pede o valor.
Nada e executado: so contas com numeros, nomes ja lidos e as funcoes da lista abaixo.
"""
from __future__ import annotations

import ast
import math
import operator
import re

FUNCS = {"sqrt": math.sqrt, "exp": math.exp, "log": math.log, "log10": math.log10, "sin": math.sin,
         "cos": math.cos, "tan": math.tan, "atan": math.atan, "abs": abs, "round": round,
         "floor": math.floor, "ceil": math.ceil, "min": min, "max": max}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FLOW = re.compile(r"^\s*(if|for|while|switch|function|do|unwind_protect|try)\b", re.M)
ASSIGN = re.compile(r"^\s*([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*=(?!=)\s*(.+?)\s*$", re.S)


def _split_top(s: str, seps: str) -> list[str]:
    """Separa por `seps` fora de parenteses e colchetes."""
    out, cur, depth = [], "", 0
    for ch in s:
        depth += (ch in "([") - (ch in ")]")
        if ch in seps and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [x for x in (p.strip() for p in out + [cur]) if x]


def _num(node, env: dict) -> float:
    if isinstance(node, ast.Expression):
        return _num(node.body, env)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _num(node.operand, env)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _num(node.left, env), _num(node.right, env)
        if isinstance(node.op, ast.Pow):
            if abs(b) > 100:
                raise ValueError("expoente grande demais")
            return float(a ** b)
        if type(node.op) in OPS:
            return OPS[type(node.op)](a, b)
    if isinstance(node, (ast.Name, ast.Attribute)):
        v = env[ast.unparse(node)]                   # p.L: estrutura do PLECS, guardada com o ponto
        if isinstance(v, list):
            raise ValueError("vetor no meio da conta")
        return v
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS \
            and not node.keywords:
        return float(FUNCS[node.func.id](*(_num(a, env) for a in node.args)))
    raise ValueError("conta nao suportada")


def evaluate(expr: str, env: dict | None = None) -> list[float] | None:
    """Valor de uma expressao simples, sempre como lista ([v] se for um numero). None: nao da para saber."""
    env = {"pi": math.pi, **(env or {})}
    e = (expr or "").strip()
    try:
        if e.startswith("[") and e.endswith("]"):
            body = e[1:-1].strip()
            if ";" in body or "[" in body:
                return None
            # so espaco como separador e ambiguo com contas ('[a -b]'): exige numeros ou nomes simples
            parts = _split_top(body, ",") if "," in body else body.split()
            if "," not in body and any(p[-1] in "+-*/^(" or p[0] in "*/^)" for p in parts):
                return None
            vals = [evaluate(p, env) for p in parts]
            return None if any(v is None or len(v) != 1 for v in vals) else [v[0] for v in vals]
        if isinstance(env.get(e), list):
            return list(env[e])
        v = _num(ast.parse(re.sub(r"\.?\^", "**", e), mode="eval"), env)
        return [v] if math.isfinite(v) else None
    except (ValueError, KeyError, SyntaxError, ZeroDivisionError, OverflowError, TypeError, RecursionError,
            MemoryError):
        return None


def read_vars(commands: str | None, env: dict | None = None) -> dict:
    """{nome: numero ou lista} das linhas 'nome = conta' dos comandos de inicializacao."""
    out = dict(env or {})
    text = re.sub(r"\.\.\.[^\n]*\n", " ", (commands or "").replace("\r\n", "\n"))    # linha continuada
    text = "\n".join(re.sub(r"[%#].*", "", ln) for ln in text.split("\n"))
    if FLOW.search(text):                    # o valor dependeria de decisoes: melhor nao adivinhar
        return dict(env or {})
    for st in _split_top(text, ";\n"):
        m = ASSIGN.match(st)
        if not m:
            continue
        v = evaluate(m.group(2), out)
        if v is None:
            out.pop(m.group(1), None)        # redefinida com algo que nao sei ler: o valor antigo nao vale
        else:
            out[m.group(1)] = v[0] if len(v) == 1 else v
    return out
