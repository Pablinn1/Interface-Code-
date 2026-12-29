"""Leitura do codigo gerado pelo PLECS Coder com o target Generic.

Formato (PLECS 5):
  <base>.h : typedef struct {...} <base>_ExternalInputs;  extern <base>_ExternalInputs <base>_U;
             typedef struct {...} <base>_ExternalOutputs; extern <base>_ExternalOutputs <base>_Y;
             void <base>_initialize(float time); void <base>_step(void); void <base>_terminate(void);
  <base>.c : const float <base>_sampleTime = 0.0001f;
  outros .c/.h (ex.: <base>_0.c de C-Scripts internos) sao copiados e compilados juntos.

Dois subsistemas do mesmo modelo saem na MESMA pasta (<modelo>_codegen): CTRL.c, CTRL_0.c,
PLANTA.c... Cada um e um bloco, com os arquivos dele (coder_bases, _own_files).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

INT_TYPES = {"int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t", "uint32_t",
             "int", "unsigned", "char", "short", "long"}


@dataclass
class CoderPort:
    cexpr: str      # expressao C do campo, ex.: "Entrada" ou "Vec[2]"
    ctype: str      # float, double, bool, int32_t...
    name: str       # nome amigavel (do PLECS), ex.: "Entrada" ou "Vec[2]"


@dataclass
class CoderModel:
    folder: Path
    base: str = ""
    ts: float | None = None
    float_type: str = "float"
    init_arg: str = ""            # "float" -> initialize(0.0f); "" -> initialize()
    inputs: list[CoderPort] = field(default_factory=list)
    outputs: list[CoderPort] = field(default_factory=list)
    c_files: list[Path] = field(default_factory=list)
    h_files: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    has_params: bool = False
    params: list[CoderPort] = field(default_factory=list)   # <base>_P (ajustaveis)
    bases: list[str] = field(default_factory=list)          # subsistemas gerados nesta pasta

    @property
    def cscript_files(self) -> list[Path]:
        """Codigo dos C-Scripts de dentro do subsistema (<base>_0.c, <base>_1.c...)."""
        return [c for c in self.c_files if re.fullmatch(re.escape(self.base) + r"_\d+", c.stem)]

    @property
    def title(self) -> str:
        return self.base or self.folder.name


def read_text(p: Path) -> str:
    raw = p.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _clean_name(s: str) -> str:
    s = re.sub(r"[|,\r\n\t]+", " ", s).strip()
    return s


def _parse_struct(header: str, base: str, kind: str) -> list[CoderPort]:
    m = re.search(r"typedef\s+struct\s*\{([^{}]*)\}\s*" + re.escape(base) + "_" + kind + r"\s*;",
                  header, re.S)
    if not m:
        return []
    out: list[CoderPort] = []
    for line in m.group(1).splitlines():
        f = re.match(r"\s*(?:const\s+)?(\w+)\s+(\w+)\s*(?:\[\s*(\d+)\s*\])?\s*;\s*(?:/\*\s*(.*?)\s*\*/)?",
                     line)
        if not f:
            continue
        ctype, cname, size, comment = f.group(1), f.group(2), f.group(3), f.group(4) or ""
        nice = _clean_name(comment.rsplit("/", 1)[-1]) if comment else cname
        nice = nice or cname
        if size:
            for i in range(int(size)):
                out.append(CoderPort(f"{cname}[{i}]", ctype, f"{nice}[{i}]"))
        else:
            out.append(CoderPort(cname, ctype, nice))
    # nomes repetidos (ex.: duas portas com o mesmo rotulo): usa o nome C
    seen: dict[str, int] = {}
    for p in out:
        seen[p.name] = seen.get(p.name, 0) + 1
    for p in out:
        if seen[p.name] > 1:
            p.name = p.cexpr
    return out


def _library_block_names(folder: Path) -> set[str] | None:
    """Nomes dos blocos de biblioteca (Type Reference) no .plecs ao lado da pasta *_codegen."""
    if not folder.name.endswith("_codegen"):
        return None
    model = folder.with_name(folder.name[: -len("_codegen")] + ".plecs")
    if not model.is_file():
        return None
    txt = read_text(model)
    return set(re.findall(r"Type\s+Reference\s*\n(?:[^\n]*\n){0,3}?\s*Name\s+\"([^\"]*)\"", txt))


def _unconnected_blocks(code: str, library: set[str] | None) -> list[str]:
    """Blocos com entrada sem fio: o PLECS escreve <base>_UNCONNECTED (= 0) no lugar dela.

    Blocos da biblioteca (ex.: Discrete PID como PI) usam isso por dentro para os termos
    desligados; isso e normal e fica de fora."""
    found: list[str] = []
    for hit in re.finditer(r"\b\w+_UNCONNECTED\b", code):
        line_start = code.rfind("\n", 0, hit.start()) + 1
        if code.startswith("#define", line_start):
            continue
        # o comentario logo antes do uso diz qual bloco e: /* Tipo : 'Sub/Bloco' ... */
        start = code.rfind("/*", 0, hit.start())
        comment = code[start: code.find("*/", start)] if start >= 0 else ""
        paths = re.findall(r":\s*'([^']+)'", comment)
        if "gateSignalBuffer" in code[line_start: hit.start()]:      # diodo, ou inversor em "Sub-cycle average"
            name = "chave do circuito sem sinal de gate (normal em diodo e no inversor em 'Sub-cycle average')"
        elif not paths:
            name = "(bloco nao identificado)"
        else:
            parts = paths[0].split("/")
            inner = parts[1:-1]                      # subsistemas por onde o bloco passa
            if library is not None:
                if any(p in library for p in inner):
                    continue
            elif inner:                              # sem o .plecs: so o nivel de cima
                continue
            name = paths[0].replace("\\n", " ")
        if name not in found:
            found.append(name)
    return found


def coder_bases(folder: Path) -> dict[str, str]:
    """Subsistemas com codigo na pasta: {base: texto do .h que declara <base>_step(void)}."""
    out: dict[str, str] = {}
    for h in sorted(folder.glob("*.h")):
        txt = read_text(h)
        s = re.search(r"void\s+(\w+)_step\s*\(\s*void\s*\)\s*;", txt)
        if s:
            out.setdefault(s.group(1), txt)
    return out


def _own_files(files: list[Path], base: str, bases: list[str]) -> list[Path]:
    """Arquivos de um subsistema: os dele e os que nao sao de nenhum outro."""
    def owner(stem: str) -> str | None:
        hits = [b for b in bases if stem == b or stem.startswith(b + "_")]
        return max(hits, key=len) if hits else None
    return [f for f in files if owner(f.stem) in (None, base)]


def read_coder_folder(folder: str | Path, sub: str | None = None, hint: str | None = None) -> CoderModel:
    """Le o codigo de um subsistema. `sub`: qual deles, se a pasta tiver mais de um; sem `sub`
    (projeto antigo), vale o que tiver o nome do bloco (`hint`)."""
    folder = Path(folder)
    m = CoderModel(folder=folder)
    if not folder.is_dir():
        m.problems.append(f"pasta nao encontrada: {folder}")
        return m
    m.c_files = sorted(folder.glob("*.c"))
    m.h_files = sorted(folder.glob("*.h"))
    if not m.c_files:
        m.problems.append("a pasta nao tem arquivos .c gerados pelo PLECS Coder")
        return m

    # descobre o modelo principal: o .h que declara <base>_step(void)
    found = coder_bases(folder)
    m.bases = list(found)
    if not found:
        m.problems.append("nao achei a funcao <modelo>_step() nos arquivos .h; "
                          "esta pasta foi gerada pelo PLECS Coder?")
        return m
    if sub and sub not in found:
        m.problems.append(f"a pasta nao tem o codigo do subsistema '{sub}' (tem: {', '.join(found)}). "
                          "Gere o codigo dele de novo no PLECS.")
        return m
    if not sub and len(found) > 1 and hint not in found:
        m.problems.append(f"a pasta tem o codigo de mais de um subsistema ({', '.join(found)}): "
                          "escolha qual usar (no projeto: \"subsistema\").")
        return m
    m.base = sub or (next(iter(found)) if len(found) == 1 else hint)
    header = found[m.base]
    if len(found) > 1:
        m.c_files = _own_files(m.c_files, m.base, m.bases)
        m.h_files = _own_files(m.h_files, m.base, m.bases)

    b = m.base
    ft = re.search(r"typedef\s+(\w+)\s+" + re.escape(b) + r"_FloatType\s*;", header)
    m.float_type = ft.group(1) if ft else "float"
    ini = re.search(r"void\s+" + re.escape(b) + r"_initialize\s*\(([^)]*)\)", header)
    arg = ini.group(1).strip() if ini else "void"
    m.init_arg = "" if arg in ("", "void") else arg.split()[0]
    m.inputs = _parse_struct(header, b, "ExternalInputs")
    m.outputs = _parse_struct(header, b, "ExternalOutputs")
    m.has_params = bool(re.search(re.escape(b) + r"_Parameters\s*;", header))
    if m.has_params:
        m.params = _parse_struct(header, b, "Parameters")

    all_c = "\n".join(read_text(c) for c in m.c_files)
    st = re.search(r"const\s+(?:float|double)\s+" + re.escape(b) +
                   r"_sampleTime\s*=\s*([-+0-9.eE]+)\s*f?\s*;", all_c)
    if st:
        m.ts = float(st.group(1))
    else:
        m.problems.append("nao achei o periodo de amostragem (<modelo>_sampleTime)")

    # codigo gerado para uma placa (TSP) em vez do target Generic
    tsp = [p.name for p in m.c_files if p.name.endswith(("_hal.c", "_main.c"))]
    if tsp or "plx_hal.h" in all_c:
        m.problems.append("este codigo foi gerado para uma placa (TSP), nao com o target "
                          "Generic. No PLECS: Coder > Coder options > Target: Generic.")
    if not m.outputs:
        m.problems.append("o subsistema nao tem saidas (Signal Outport): nada a enviar a placa")
    loose = _unconnected_blocks(all_c, _library_block_names(folder))
    if loose:
        m.problems.append("aviso: ha entrada de bloco desligada no modelo do PLECS (fio solto); "
                          "o PLECS usa 0 no lugar dela. Confira: " + ", ".join(loose) + ".")
    if m.float_type == "double":
        m.problems.append("aviso: o codigo usa double, que e lento no Cortex-M4"
                          + (", e os parametros dele nao podem ser mudados ao vivo no painel" if m.params
                             else "") + ". No PLECS, escolha ponto flutuante 'float' nas opcoes do Coder.")
    return m


def find_codegen_folder(path: str | Path) -> Path:
    """Aceita a pasta *_codegen ou o proprio .plecs (procura <modelo>_codegen ao lado)."""
    p = Path(path)
    if p.is_file() and p.suffix.lower() == ".plecs":
        cand = p.with_name(p.stem + "_codegen")
        return cand
    if p.is_file():
        return p.parent
    return p
