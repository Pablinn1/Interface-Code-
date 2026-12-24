"""Enxuga o codigo dos circuitos desenhados (PLECS Coder, target Generic).

O PLECS escreve a conta do circuito de um jeito que serve para qualquer tamanho: guarda so os
numeros diferentes de zero das matrizes e, a cada passo, percorre tabelas para descobrir quem
multiplica quem. Num circuito pequeno, procurar nas tabelas custa muito mais que as contas.

Aqui as tabelas sao lidas uma vez, no computador, e a MESMA conta e escrita por extenso, uma
versao para cada estado das chaves:

    for (i...) { x[i] = 0; for (j...) x[i] += Ad[j]*prevX[col[j]]; ... }

        vira

    switch (topologia) {
    case 0: s = 0.94f*prevX[0]; s = s + -0.21f*prevX[1]; ... x[0] = s;

A ordem das somas nao muda, entao o resultado e o mesmo, bit por bit (docs/teste_enxuga.py). A unica
diferenca possivel e um zero sair como -0, que e o mesmo numero.
So e trocado o que bate exatamente com o formato conhecido; qualquer diferenca (outra versao do
PLECS, tabela que nao e constante...) deixa o trecho como o PLECS escreveu.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# contas por extenso ocupam flash: acima disto (somando os estados das chaves) o trecho fica como veio
MAX_TERMS = 6000

MARK = "enxugado por plecs2mcu"
HEADER = f"""/* {MARK}: as tabelas do circuito viraram contas por extenso. Mesmas contas, na
 * mesma ordem, mesmo resultado. Para usar o codigo original: "enxugar_coder": false no projeto. */
#pragma GCC diagnostic ignored "-Wunused-const-variable"
#pragma GCC diagnostic ignored "-Wunused-variable"
#pragma GCC diagnostic ignored "-Wmaybe-uninitialized"
#if defined(__FP_FAST_FMAF)
#define P2M_MAC(s, a, b) __builtin_fmaf((a), (b), (s))   /* igual ao que o gcc faz no laco original */
#else
#define P2M_MAC(s, a, b) ((s) + (a)*(b))
#endif
"""


@dataclass
class FastReport:
    loops: int = 0                 # lacos de matriz escritos por extenso
    calls: int = 0                 # tabelas de funcoes trocadas por switch
    terms: int = 0                 # multiplicacoes escritas
    topologies: int = 1            # estados das chaves
    state: int = 0                 # numeros guardados de um ponto para o outro
    one_loop: bool = False         # existe <base>_points(): os pontos do periodo num laco so
    kept: list[str] = field(default_factory=list)     # o que ficou como estava, e por que

    @property
    def changed(self) -> bool:
        return bool(self.loops or self.calls)


def _tpl(c: str) -> str:
    """Trecho de C -> expressao regular que ignora espacos e quebras de linha.
    @nome@ casa com um identificador (e o mesmo nome, com o mesmo identificador)."""
    seen, out, prev = set(), [], ""
    for tok in re.findall(r"@\w+@|\w+|[^\w\s]", c):
        if tok.startswith("@"):
            nm = tok[1:-1]
            pat = rf"(?P={nm})" if nm in seen else rf"(?P<{nm}>\w+)"
            seen.add(nm)
        else:
            pat = re.escape(tok)
        word = tok[0].isalnum() or tok[0] in "_@"
        out.append((r"\s+" if word and prev == "w" else r"\s*") + pat)
        prev = "w" if word else "p"
    return "".join(out)[3:]


def _split(s: str) -> list[str]:
    return [t for t in (x.strip() for x in s.split(",")) if t]


class _Tables:
    """Tabelas constantes do arquivo. So as declaradas 'static const' entram."""

    def __init__(self, src: str):
        def grab(rx):
            out = {}
            for m in re.finditer(rx, src):
                out[m.group(1)] = None if m.group(1) in out else _split(m.group(2))
            return {k: v for k, v in out.items() if v is not None}      # repetida: nao confia

        self.ints = {}
        for k, v in grab(r"static\s+const\s+size_t\s+(\w+)\s*\[\s*\d*\s*\]\s*=\s*\{([^{}]*)\}\s*;").items():
            if all(t.isdigit() for t in v):
                self.ints[k] = [int(t) for t in v]
        self.data = grab(r"static\s+const\s+(?:float|double)\s+(\w+)\s*\[\s*\d*\s*\]\s*(?:_ALIGN\s*)?="
                         r"\s*\{([^{}]*)\}\s*;")
        self.sel = grab(r"static\s+const\s+(?:size_t|float|double)\s*\*\s*const\s+(\w+)\s*\[\s*\d*\s*\]\s*="
                        r"\s*\{([^{}]*)\}\s*;")
        self.fns = {m.group(2): (m.group(1), int(m.group(3)), _split(m.group(4))) for m in re.finditer(
            r"static\s+(void|size_t)\s*\(\s*\*\s*const\s+(\w+)\s*\[\s*(\d+)\s*\]\s*\)\s*\(\s*\)\s*="
            r"\s*\{([^{}]*)\}\s*;", src)}

    def matrix(self, row_sel: str, col_sel: str, data_sel: str, nrows: int):
        """[topologia] -> chave unica e linhas [(coeficiente, coluna), ...]; None se nao fechar."""
        r, c, d = self.sel.get(row_sel), self.sel.get(col_sel), self.sel.get(data_sel)
        if not r or not c or not d or not len(r) == len(c) == len(d):
            return None
        out = []
        for rn, cn, dn in zip(r, c, d):
            rp, ci, da = self.ints.get(rn), self.ints.get(cn), self.data.get(dn)
            if rp is None or ci is None or da is None or len(rp) != nrows + 1 or rp[0] != 0:
                return None
            nnz = rp[-1]
            if any(b < a for a, b in zip(rp, rp[1:])) or nnz > len(ci) or nnz > len(da):
                return None
            if any(not re.fullmatch(r"-?\d+(\.\d*)?([eE][-+]?\d+)?f?", t) for t in da):
                return None
            out.append(((rn, cn, dn), [[(da[j], ci[j]) for j in range(rp[i], rp[i + 1])]
                                       for i in range(nrows)]))
        return out


_BLOCK = _tpl("""{ const size_t *rowPtr = @row@[@topo@]; const size_t *colIdx = @col@[@topo@]; size_t j;
                   for (j = rowPtr[i]; j < rowPtr[i+1]; ++j) *(@dst@+i) += @data@[j]*@vec@[colIdx[j]]; }""")
_BLOCK_ANY = re.sub(r"\?P<\w+>", "?:", re.sub(r"\(\?P=\w+\)", r"\\w+", _BLOCK))
_LOOP = re.compile(r"for\s*\(\s*i\s*=\s*0\s*;\s*i\s*<\s*(?P<n>\d+)\s*;\s*\+\+i\s*\)\s*\{\s*"
                   r"(?P<out>\w+)\s*\[\s*i\s*\]\s*=\s*0\s*;\s*(?P<blocks>(?:" + _BLOCK_ANY + r"\s*)+)\}")
_METER = re.compile(r"for\s*\(\s*i\s*=\s*0\s*;\s*i\s*<\s*(?P<n>\d+)\s*;\s*\+\+i\s*\)\s*\{\s*" +
                    _tpl("@dst@[@idx@[i]] = @src@[i]; }"))
_FUNC = re.compile(r"^static\s+void\s+(\w+)\s*\(([^)]*)\)\s*\{(.*?)^\}", re.S | re.M)


def _function(src: str, pos: int):
    """Funcao 'static void' que contem a posicao."""
    for m in _FUNC.finditer(src):
        if m.start(3) <= pos < m.end(3):
            return m
    return None


def _data_table(src: str, fn, alias: str, topo: str) -> str | None:
    """Tabela por tras do nome local usado no laco (ex.: Ad_data -> PLANTA_PM0_Ad_data).

    Ou o nome aponta direto para tabela[topologia], ou vem de um argumento da funcao; nesse caso
    todas as chamadas precisam passar a mesma tabela, com a topologia atual."""
    body = fn.group(3)
    direct = re.findall(rf"\b{alias}\s*=\s*_ASSUME_ALIGNED\s*\(\s*(\w+)\s*\[\s*{topo}\s*\]\s*\)\s*;", body)
    arg = re.findall(rf"\b{alias}\s*=\s*_ASSUME_ALIGNED\s*\(\s*(\w+)\s*\)\s*;", body)
    if len(re.findall(rf"\b{alias}\s*=[^=]", body)) != 1:
        return None
    if len(direct) == 1:
        return direct[0]
    if len(arg) != 1:
        return None
    params = [re.search(r"(\w+)\s*$", p).group(1) for p in fn.group(2).split(",") if p.strip()]
    if arg[0] not in params:
        return None
    k, seen = params.index(arg[0]), set()
    for c in re.finditer(rf"\b{fn.group(1)}\s*\(([^()]*)\)\s*;", src):
        a = c.group(1).split(",")
        m = re.fullmatch(rf"\s*(\w+)\s*\[\s*{topo}\s*\]\s*", a[k]) if len(a) == len(params) else None
        if not m:
            return None
        seen.add(m.group(1))
    n_refs = len(re.findall(rf"\b{fn.group(1)}\b", src))
    n_calls = len(re.findall(rf"\b{fn.group(1)}\s*\([^()]*\)\s*;", src))
    return seen.pop() if len(seen) == 1 and n_refs == n_calls + 1 else None


def _coef(t: str) -> str:
    return f"({t})" if t.startswith("-") else t


def _write_case(rows, out: str, ftype: str, ind: str) -> str:
    """rows[i] = lista de (coeficiente, vetor, coluna), na ordem do laco original."""
    lines = []
    for i, terms in enumerate(rows):
        if not terms:
            lines.append(f"{ind}{out}[{i}] = 0;")
            continue
        c, v, k = terms[0]
        lines.append(f"{ind}s = {_coef(c)}*{v}[{k}];")
        lines += [f"{ind}s = P2M_MAC(s, {_coef(c)}, {v}[{k}]);" for c, v, k in terms[1:]]
        lines.append(f"{ind}{out}[{i}] = s;")
    return "\n".join(lines)


def _expand_loops(src: str, tb: _Tables, rep: FastReport, ftype: str) -> str:
    edits = []
    for m in _LOOP.finditer(src):
        fn = _function(src, m.start())
        blocks = [b.groupdict() for b in re.finditer(_BLOCK, m.group("blocks"))]
        name = fn.group(1) if fn else "?"
        topo = blocks[0]["topo"]
        if not fn or any(b["topo"] != topo or b["dst"] != m.group("out") or b["vec"] == m.group("out")
                         for b in blocks):
            rep.kept.append(f"{name}: laco em formato desconhecido")
            continue
        n, mats = int(m.group("n")), []
        for b in blocks:
            t = _data_table(src, fn, b["data"], topo)
            mats.append(tb.matrix(b["row"], b["col"], t, n) if t else None)
        if any(x is None for x in mats) or len({len(x) for x in mats}) != 1:
            rep.kept.append(f"{name}: tabelas em formato desconhecido")
            continue
        groups: dict[tuple, list[int]] = {}
        for k in range(len(mats[0])):              # estados das chaves com as mesmas matrizes: um caso so
            groups.setdefault(tuple(x[k][0] for x in mats), []).append(k)
        cases, terms = [], 0
        for ks in groups.values():
            rows = [[(c, b["vec"], col) for b, x in zip(blocks, mats) for c, col in x[ks[0]][1][i]]
                    for i in range(n)]
            terms += sum(map(len, rows))
            cases.append((ks, rows))
        if rep.terms + terms > MAX_TERMS:
            rep.kept.append(f"{name}: circuito grande demais ({terms} contas, somando os estados das chaves)")
            continue
        rep.terms += terms
        rep.loops += 1
        rep.topologies = max(rep.topologies, len(mats[0]))
        if len(cases) == 1:
            body = _write_case(cases[0][1], m.group("out"), ftype, "      ")
            new = f"{{\n      {ftype} s;\n      (void)i;\n{body}\n   }}"
        else:
            txt = []
            for k, (ks, rows) in enumerate(cases):
                lab = " ".join(f"case {t}:" for t in ks)
                lab = "default:   /* " + lab.rstrip(":") + " */" if k == len(cases) - 1 else lab
                txt.append(f"   {lab}\n{_write_case(rows, m.group('out'), ftype, '      ')}\n      break;")
            new = f"{{\n   {ftype} s;\n   (void)i;\n   switch ({topo})\n   {{\n" + "\n".join(txt) + "\n   }\n   }"
        edits.append((m.start(), m.end(), new))
    return _apply(src, edits)


def _expand_meters(src: str) -> str:
    """y[meterIdx[i]] = y[i], com a lista de posicoes conhecida."""
    edits = []
    for m in _METER.finditer(src):
        fn = _function(src, m.start())
        if not fn:
            continue
        d = re.findall(rf"const\s+size_t\s+{m.group('idx')}\s*\[\s*\d*\s*\]\s*=\s*\{{([\d\s,]*)\}}\s*;", fn.group(3))
        idx = _split(d[0]) if len(d) == 1 else []
        if len(idx) != int(m.group("n")):
            continue
        edits.append((m.start(), m.end(), "\n   ".join(
            f"{m.group('dst')}[{t}] = {m.group('src')}[{i}];" for i, t in enumerate(idx))))
    return _apply(src, edits)


def _expand_calls(src: str, tb: _Tables, rep: FastReport) -> str:
    """tabela_de_funcoes[k]() -> switch, para o compilador poder juntar tudo."""
    for name, (ret, n, fns) in tb.fns.items():
        call = re.compile(rf"\b{name}\s*\[\s*(\w+)\s*\]\s*\(\s*\)")
        decl = re.search(rf"static\s+{ret}\s*\(\s*\*\s*const\s+{name}\s*\[[^;]*;", src)
        if n != len(fns) or not decl or len(call.findall(src)) + 1 != len(re.findall(rf"\b{name}\b", src)):
            rep.kept.append(f"{name}: tabela de funcoes em formato desconhecido")
            continue
        groups: dict[str, list[int]] = {}
        for k, f in enumerate(fns):
            groups.setdefault(f, []).append(k)
        lines, last = [], len(groups) - 1
        for g, (f, ks) in enumerate(groups.items()):
            lab = "default:" if g == last else " ".join(f"case {k}:" for k in ks)
            lines.append(f"   {lab} " + (f"return {f}();" if ret == "size_t" else f"{f}(); break;"))
        sw = f"static inline {ret} {name}_sel(size_t k)\n{{\n   switch (k)\n   {{\n" + "\n".join(lines) + "\n   }\n}"
        src = src[: decl.end()] + "\n" + sw + src[decl.end():]
        head = decl.end() + 1 + len(sw)
        src = src[:head] + call.sub(rf"{name}_sel(\1)", src[head:])
        rep.calls += 1
    return src


def _const_masks(src: str) -> str:
    """Tabelas de estados das chaves que ninguem escreve: 'const' deixa o compilador resolve-las antes."""
    for name in re.findall(r"static\s+size_t\s+(\w+_(?:conduction|direction)Masks)\s*\[\s*\d+\s*\]\s*=\s*\{", src):
        uses = len(re.findall(rf"\b{name}\b", src))
        reads = len(re.findall(rf"\b{name}\s*\[\s*\w+\s*\](?!\s*(?:[-+*/|&^]?=[^=]|\+\+|--))", src))
        if uses == reads + 1:                # fora a declaracao, todos os usos sao leituras
            src = re.sub(rf"static\s+size_t\s+{name}\b", f"static const size_t {name}", src)
    return src


# ------------------------------------------------------- todos os pontos num laco so

_CODE_ONLY = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', re.S)
_STATIC = re.compile(r"^static\s+(?!const\b|inline\b|void\b)([\w ]+?)\s+(\*\s*_RESTRICT\s+)?(\w+)\s*((?:\[\s*\w+\s*\])*)"
                     r"\s*(?:_ALIGN)?\s*(?:=\s*([^;]*))?;[ \t]*\n", re.M)
_STATIC_FN = re.compile(r"^static\s+(?:inline\s+)?(void|size_t|int|bool|char|float)\s+(\w+)\s*\(([^)]*)\)\s*(?=\{)", re.M)


def _small_copies(src: str) -> str:
    """memcpy de poucos numeros -> um a um (o compilador consegue manter em registrador)."""
    def one(m):
        n = int(m.group(3))
        if n > 32:
            return m.group(0)
        return "{ " + " ".join(f"{m.group(1)}[{i}] = {m.group(2)}[{i}];" for i in range(n)) + " }"
    return re.sub(r"\bmemcpy\s*\(\s*(\w+)\s*,\s*(\w+)\s*,\s*(\d+)\s*\*\s*sizeof\s*\(\s*float\s*\)\s*\)\s*;", one, src)


class _Memory:
    """O que precisa ser guardado de um ponto para o outro.

    Percorre o codigo de um ponto na ordem em que ele roda, entrando nas funcoes. Um valor sempre
    escrito antes de ser lido e so rascunho; se ha qualquer duvida (escrito dentro de um 'if', indice
    variavel, endereco usado), ele e tratado como estado e e guardado."""
    KEY = re.compile(r"^(if|else|for|while|do|switch|case|default|return|break|continue|goto)\b")

    def __init__(self, sizes: dict[str, int], fns: dict[str, str]):
        self.sizes, self.fns, self.first, self.stack = sizes, fns, {}, []
        names = sorted({k.split(".")[0] for k in sizes}, key=len, reverse=True)
        self.rx = re.compile(r"(?<![\w.])(" + "|".join(names) + r")\b(?:\s*\.\s*(\w+))?(?:\s*\[\s*(\w+)\s*\])?")
        self.call = re.compile(r"\b(" + "|".join(fns or ["@"]) + r")\s*\(")

    def _cells(self, m) -> list[str]:
        key = m.group(1) + (f".{m.group(2)}" if m.group(2) else "")
        if key not in self.sizes:              # estrutura inteira de uma vez
            return [f"{k}[{i}]" for k, n in self.sizes.items() if k.split(".")[0] == m.group(1) for i in range(n)]
        if m.group(3) and m.group(3).isdigit():
            return [f"{key}[{m.group(3)}]"]
        return [f"{key}[{i}]" for i in range(self.sizes[key])]

    def _read(self, text: str, cond: bool):
        for m in self.rx.finditer(text):
            for cell in self._cells(m):
                self.first.setdefault(cell, "R")
        for m in self.call.finditer(text):
            if m.group(1) in self.stack:
                raise ValueError("funcao recursiva")
            self.stack.append(m.group(1))
            self.run(self.fns[m.group(1)], cond, True)
            self.stack.pop()

    def run(self, code: str, cond: bool = False, callee: bool = False):
        blocks, start, par = [], 0, 0          # blocks: cada '{' aberto depende de uma condicao?
        for k, ch in enumerate(code):
            par += (ch == "(") - (ch == ")")
            if par or ch not in "{};":
                continue
            st, start = re.sub(r"^\s*(?:(?:case\s+\w+|default)\s*:\s*)+", "", code[start:k]).strip(), k + 1
            now = cond or any(blocks)
            if ch == "{":
                if st.endswith("="):           # inicializador de tabela local: nao e bloco
                    st = ""
                self._read(st, True)
                blocks.append(bool(st))
                continue
            w = None if self.KEY.match(st) else self.rx.match(st)
            rest = st[w.end():].lstrip() if w else ""
            if w and rest.startswith("=") and not rest.startswith("=="):
                self._read(rest[1:], now)
                cells = self._cells(w)
                if not now and len(cells) == 1:
                    self.first.setdefault(cells[0], "W")
                elif len(cells) != 1:
                    self._read(st, now)
            else:
                self._read(st, now)
            if callee and now and re.match(r"return\b", st):
                cond = True                    # daqui em diante a funcao pode ja ter saido
            if ch == "}" and blocks:
                blocks.pop()

    def state(self) -> list[str]:
        return [f"{k}[{i}]" for k, n in self.sizes.items() for i in range(n) if self.first.get(f"{k}[{i}]") == "R"]


def _one_loop(src: str, base: str, outputs: list[str], rep: FastReport, header: str) -> str | None:
    """Cria <base>_points(n, saidas): calcula n pontos seguidos com o estado do circuito em
    variaveis locais, que o compilador mantem nos registradores. As variaveis 'static' do arquivo
    viram campos de uma estrutura S; cada funcao recebe S. <base>_step() continua existindo (1 ponto).

    So vale se ninguem guarda o endereco dessas variaveis (elas mudam de lugar durante o laco)."""
    X = f"{base}_X"
    ptrs = [m.group(3) for m in _STATIC.finditer(src) if m.group(2)]
    alias = {}
    for p in ptrs:                             # <base>_PM0_x = &<base>_X.<base>_PM0_x[0]
        a = re.findall(rf"^[ \t]*{p}\s*=\s*&\s*{X}\.(\w+)\s*\[\s*0\s*\]\s*;[ \t]*\n", src, re.M)
        if len(a) != 1 or len(re.findall(rf"(?<![\w.]){p}\s*=[^=]", src)) != 1:
            return None
        alias[p] = a[0]
        src = re.sub(rf"^[ \t]*{p}\s*=\s*&\s*{X}\.\w+\s*\[\s*0\s*\]\s*;[ \t]*\n", "", src, flags=re.M)
    # um memset(&X, 0, ...) na partida nao guarda endereco; qualquer outro '&variavel' impede
    code = _CODE_ONLY.sub(" ", src)
    code = re.sub(r"\bmemset\s*\(\s*&\s*\w+", "memset(", code)
    if re.search(r"(?<!&)&\s*(?=\w)(?!&)", re.sub(r"[\w)\]]\s*&\s*(?=[\w(])", " ", code)) or "(*" in re.sub(
            r"static\s+(?:void|size_t)\s*\(\s*\*\s*const[^;]*;", " ", code):
        return None
    globs = {}                                 # X e B: tipo e nome, tirados da definicao
    for kind, tail in (("ModelStates", "X"), ("BlockOutputs", "B")):
        d = re.search(rf"^{base}_{kind}\s+{base}_{tail}\s*(?:_ALIGN)?\s*;[ \t]*\n", src, re.M)
        if d:
            globs[f"{base}_{tail}"] = f"{base}_{kind}"
            src = src[: d.start()] + src[d.end():]
    fields, init, names = [], [], []
    sizes, scalar = {}, set()                  # valores do estado: quantos numeros cada um tem
    for n, t in list(globs.items()) + [(f"{base}_Y", f"{base}_ExternalOutputs")]:
        d = re.search(r"typedef\s+struct\s*\{([^{}]*)\}\s*" + t + r"\s*;", _CODE_ONLY.sub(" ", header), re.S)
        if not d:
            return None
        for decl in d.group(1).split(";"):
            f = re.fullmatch(r"\s*(\w+(?:\s+\w+)*)\s+(\w+)\s*(?:\[\s*(\d+)\s*\])?\s*", decl)
            if not f:
                if decl.strip():
                    return None
                continue
            sizes[f"{n}.{f.group(2)}"] = int(f.group(3) or 1)
            if not f.group(3):
                scalar.add(f"{n}.{f.group(2)}")
    for m in list(_STATIC.finditer(src)):
        ctype, name, dims, val = m.group(1), m.group(3), m.group(4), m.group(5)
        if name in alias:
            continue
        fields.append(f"   {ctype} s_{name}{dims};")   # s_: o nome original vira uma macro
        names.append(name)
        if dims and not re.fullmatch(r"\[\s*\d+\s*\]", dims):
            return None
        sizes[name] = int(re.sub(r"\D", "", dims) or 1)
        if not dims:
            scalar.add(name)
        if val:
            init.append(f".s_{name} = {val}")
    src = _STATIC.sub("", src)
    for p, f in alias.items():                 # o ponteiro some: usa direto o campo para onde apontava
        src = re.sub(rf"(?<![\w.]){p}\b", f"{X}.{f}", src)
    ro = [(t, f"{base}_{n}") for t, n in (("ExternalInputs", "U"), ("Parameters", "P"))
          if re.search(rf"^{base}_{t}\s+{base}_{n}\b", src, re.M)]
    if not re.search(rf"^{base}_ExternalOutputs\s+{base}_Y\s*(?:_ALIGN)?\s*;", src, re.M):
        return None
    err = f"{base}_errorStatus"
    fields += [f"   {t} s_{n};" for n, t in globs.items()]
    # o que passa de um ponto para o outro (o resto e rascunho e nao precisa ser copiado)
    plain = _CODE_ONLY.sub(" ", src)
    bodies = {m.group(1): m.group(2) for m in re.finditer(
        r"^static\s+(?:inline\s+)?(?:void|size_t|int|bool|char|float)\s+(\w+)\s*\([^)]*\)\s*\{(.*?)^\}", plain, re.S | re.M)}
    sb = re.search(rf"^void\s+{base}_step\s*\(\s*void\s*\)\s*\{{(.*?)^\}}", plain, re.S | re.M)
    if not sb or set(bodies) != {m.group(2) for m in _STATIC_FN.finditer(plain)}:
        return None
    mem = _Memory(sizes, bodies)
    try:
        mem.run(sb.group(1))
    except ValueError:
        return None
    cell = lambda c: c[:-3] if c.endswith("[0]") and c[:-3] in scalar else c
    keep = [cell(c) for c in mem.state()]
    y_all = [cell(f"{k}[{i}]") for k, n in sizes.items() if k.startswith(f"{base}_Y.") for i in range(n)]
    sure = {cell(c) for c, v in mem.first.items() if v == "W"}
    keep_g = [c for c in keep if not c.startswith(f"{base}_Y.")]
    keep_y = [c for c in y_all if c not in sure]
    rep.state = len(keep_g)
    used = lambda n: sorted(set(re.findall(rf"(?<![\w.]){n}\s*(\.\s*\w+(?:\s*\[\s*\d+\s*\])?)", plain)))
    # funcoes do circuito: recebem S e sao sempre embutidas no laco
    fns = [m.group(2) for m in _STATIC_FN.finditer(src)]
    src = _STATIC_FN.sub(lambda m: f"static inline __attribute__((always_inline)) {m.group(1)} {m.group(2)}("
                         + ("P2M_S" if m.group(3).strip() in ("", "void") else "P2M_S, " + m.group(3).strip())
                         + ")\n", src)
    for f in fns:
        src = re.sub(rf"\b{f}\s*\((?!P2M_S)\s*\)", f"{f}(S)", src)
        src = re.sub(rf"\b{f}\s*\((?!P2M_S|S\))\s*", f"{f}(S, ", src)
    step = re.search(rf"^void\s+{base}_step\s*\(\s*void\s*\)\s*\{{(.*?)^\}}", src, re.S | re.M)
    ini = re.search(rf"^void\s+{base}_initialize\s*\(([^)]*)\)\s*\{{", src, re.M)
    if not step or not ini:
        return None
    body = step.group(1)
    # dentro do laco, entradas, parametros, saidas e erro tambem sao copias locais
    local = {n: f"(S->{n})" for _, n in ro} | {f"{base}_Y": f"(S->{base}_Y)", err: f"(S->{err})"}
    big = [f"   {base}_{t} {n};" for t, n in ro] + [f"   {base}_ExternalOutputs {base}_Y;", f"   const char *{err};"]
    decl = ("/* estado do circuito: durante o laco dos pontos ele fica numa copia local (registradores) */\n"
            "typedef struct\n{\n" + "\n".join(fields + big) + f"\n}} {base}_AllState;\n"
            f"static {base}_AllState {base}_G" + (" = {" + ", ".join(init) + "}" if init else "") + ";\n"
            f"#define P2M_S {base}_AllState * const _RESTRICT S\n"
            + "".join(f"#define {n} (S->s_{n})\n" for n in names + list(globs)))
    # as macros so podem valer depois do ultimo uso "de verdade" dos nomes: logo apos os includes
    inc = list(re.finditer(r"^#include[^\n]*\n", src, re.M))
    if not inc:
        return None
    point = (f"static inline __attribute__((always_inline)) void {base}_point(P2M_S)\n{{{body}}}\n")
    loop = [f"void {base}_points(int n, float *rec)   /* rec: {len(outputs)} saida(s) de cada ponto, na ordem */", "{",
            f"   {base}_AllState L;"]
    if any(re.search(rf"(?<![\w.]){n}\b(?!\s*\.)", re.sub(rf"^{base}_\w+\s+{n}\b", " ", plain, flags=re.M))
           for _, n in ro):
        return None                            # entradas ou parametros usados em bloco, e nao campo a campo
    loop += [f"   L.s_{c} = {base}_G.s_{c};" for c in keep_g] + [f"   L.{c} = {c};" for c in keep_y]
    loop += [f"   L.{n}{f} = {n}{f};" for _, n in ro for f in used(n)]
    loop += [f"   L.{err} = {err};", "   do", "   {", f"      {base}_point(&L);"]
    loop += [f"      rec[{j}] = (float)L.{base}_Y.{o};" for j, o in enumerate(outputs)]
    loop += [f"      rec += {len(outputs)};", "   } while (--n > 0);",
             *[f"   {c} = L.{c};" for c in y_all], f"   {err} = L.{err};",
             *[f"   {base}_G.s_{c} = L.s_{c};" for c in keep_g], "}", "",
             f"void {base}_step(void)", "{", f"   float rec[{max(len(outputs), 1)}];", f"   {base}_points(1, rec);", "}"]
    defs = "".join(f"#define {n} {v}\n" for n, v in local.items())
    undef = "".join(f"#undef {n}\n" for n in local)
    # funcoes do circuito podem ler U, P e gravar erro: valem as copias locais tambem nelas
    first_fn = min((m.start() for m in re.finditer(r"^static inline __attribute__\(\(always_inline\)\)", src, re.M)),
                   default=None)
    src = src[: step.start()] + "@STEP@" + src[step.end():]
    ini = re.search(rf"^void\s+{base}_initialize\s*\(([^)]*)\)\s*\{{", src, re.M)
    src = src[: ini.end()] + f"\n   {base}_AllState * const S = &{base}_G;\n   (void)S;" + src[ini.end():]
    ini = re.search(rf"^void\s+{base}_initialize\b", src, re.M)
    # partida: usa as variaveis globais de erro, entradas e parametros
    head_ini = src.index("@STEP@")
    if first_fn is not None and first_fn < ini.start():
        # definicoes globais (U, Y, P, erro, sampleTime...) que ficam entre as funcoes e a partida
        g0 = re.search(rf"^(?:{base}_(?:ExternalInputs|ExternalOutputs|Parameters)\s|const char \* {err})", src, re.M)
        if not g0 or g0.start() < first_fn or g0.start() > ini.start():
            return None
        src = src[:first_fn] + defs + src[first_fn: g0.start()] + undef + src[g0.start():]
        head_ini = src.index("@STEP@")
    if head_ini < src.index(f"void {base}_initialize"):
        return None
    src = src.replace("@STEP@", defs + point + undef + "\n".join(loop))
    k = inc[-1].end()
    if src[:k].count("#include") != len(inc):
        return None
    # <base>_terminate e a partida podem citar as variaveis: precisam de S
    term = re.search(rf"^void\s+{base}_terminate\s*\(\s*void\s*\)\s*\{{", src, re.M)
    if term:
        src = src[: term.end()] + f"\n   {base}_AllState * const S = &{base}_G;\n   (void)S;" + src[term.end():]
    rep.one_loop = True
    return src[:k] + decl + src[k:]


def _apply(src: str, edits) -> str:
    for a, b, new in sorted(edits, reverse=True):
        src = src[:a] + new + src[b:]
    return src


def speed_up(src: str, base: str = "", outputs: list[str] | None = None, header: str = "") -> tuple[str, FastReport]:
    """Codigo do PLECS -> (codigo enxuto, relatorio). Sem nada a trocar, devolve o mesmo texto.

    base e outputs (campos de <base>_Y): se dados, tenta tambem juntar os pontos num laco so."""
    rep = FastReport()
    src0, src = src, src.replace("\r\n", "\n")
    tb = _Tables(src)
    if not tb.sel and not tb.fns:
        return src0, rep                     # sem circuito eletrico
    ftype = "double" if re.search(r"static\s+const\s+double\s+\w+", src) else "float"
    if ftype == "double":
        rep.kept.append("o codigo usa double")
        return src0, rep
    src = _expand_loops(src, tb, rep, ftype)
    src = _expand_meters(src)
    src = _expand_calls(src, tb, rep)
    if not rep.changed:
        return src0, rep
    src = _small_copies(_const_masks(src))
    if base and outputs and not rep.kept:
        src = _one_loop(src, base, outputs, rep, header) or src
    return HEADER + src, rep
