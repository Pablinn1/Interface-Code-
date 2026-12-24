"""Código do PLECS Coder em dia com o modelo?

O PLECS só refaz o código quando alguém clica em Build. Quem muda o circuito e esquece grava o código velho
sem perceber. Aqui o programa compara o modelo de agora com o modelo que gerou o código e, se a pessoa pedir,
manda o PLECS gerar de novo (XML-RPC).

Só olhar as datas não basta: o mesmo .plecs guarda o controle em C-Script, e cada ajuste nele deixaria o
código do circuito "velho". Por isso o programa guarda um resumo do que interessa a cada código (o desenho do
subsistema, as variáveis que ele usa e os ajustes do Coder), na primeira vez em que o vê em dia.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import xmlrpc.client
from pathlib import Path

from .coder_reader import CoderModel, read_text
from .generator import ConfigError
from .plecs_cmp import PORT, plecs_online, plecs_server, rpc_text
from .plecs_reader import CODE_SECTIONS, CScript, Node, parse_plecs
from .plecs_vars import ASSIGN, FLOW, _split_top

# muda só a aparência ou a janela: não muda o código
LOOK = {"Position", "Direction", "Flipped", "LabelPosition", "Frame", "Show", "Location", "ZoomFactor", "SliderPosition",
        "ShowBrowser", "BrowserWidth", "Points", "MaskIconFrame", "MaskIconOpaque", "MaskIconRotates", "MaskDisplay",
        "MaskDisplayLang", "MaskDescription", "MaskType", "MaskHelp", "Prompt", "TabName"}
LOOK_VARS = {"DialogGeometry", "HighlightLevel", "IconShape"}
SLACK = 5.0                      # s: arquivos copiados juntos (clone, zip) têm quase a mesma data
SOON = 30.0                      # s: muita gente faz o Build e salva em seguida; pode ter mudado algo ou não
MAX_SEEN = 500
WORD = re.compile(r"[A-Za-z_]\w*")
PARTS = {"desenho": "o desenho", "valores": "os valores da Initialization", "ajustes": "os ajustes do Coder"}


def _name(s) -> str:
    return " ".join(str(s or "").replace("\\n", " ").split())


def _sha(x) -> str:
    return hashlib.sha1(repr(x).encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------- resumo do modelo

def _canon(node: Node) -> list:
    """O conteúdo do bloco sem a aparência e sem depender da ordem em que foi salvo."""
    out = []
    for k, v in node.items:
        if k in LOOK or k == "Annotation":
            continue
        if not isinstance(v, Node):
            out.append((k, str(v).replace("\r\n", "\n").strip()))
        elif k == "Parameter":
            if v.get("Variable") not in LOOK_VARS:
                out.append((k, v.get("Variable"), str(v.get("Value", "")).replace("\r\n", "\n").strip()))
        elif k == "Connection":
            ends = []

            def walk(n):
                if n.get("DstComponent") is not None:
                    ends.append((n.get("DstComponent"), n.get("DstTerminal")))
                for b in n.children("Branch"):
                    walk(b)

            walk(v)
            out.append((k, v.get("Type"), v.get("SrcComponent"), v.get("SrcTerminal"), sorted(ends, key=repr)))
        else:
            out.append((k, _canon(v)))
    return sorted(out, key=repr)


def _values(node: Node) -> list:
    """Textos dos parâmetros de um bloco e dos blocos dentro dele."""
    out = []
    for k, v in node.items:
        if isinstance(v, Node):
            out += _values(v)
        elif k == "Value" or k.startswith("CodeGen"):
            out.append(str(v))
    return out


def _used_vars(commands: str, words: set) -> list:
    """Linhas da Initialization que chegam ao subsistema: as das variáveis usadas e as de que elas dependem."""
    text = re.sub(r"\.\.\.[^\n]*\n", " ", (commands or "").replace("\r\n", "\n"))
    text = "\n".join(re.sub(r"[%#].*", "", ln) for ln in text.split("\n"))
    if FLOW.search(text):                                # if, for...: não dá para separar
        return ["".join(text.split())]
    todo = [(ASSIGN.match(s), "".join(s.split())) for s in _split_top(text, ";\n")]
    keep = {i for i, (m, _) in enumerate(todo) if not m}  # chamadas de função: podem mexer em tudo
    words, before = set(words), -1
    while len(keep) != before:
        before = len(keep)
        for i, (m, _) in enumerate(todo):
            if i not in keep and m and m.group(1).split(".")[0] in words:
                keep.add(i)
                words |= set(WORD.findall(m.group(2)))
    return [s for i, (_, s) in enumerate(todo) if i in keep]


def _find(model: Path, path: list) -> tuple:
    """(topo do arquivo, blocos por onde o caminho passa, subsistema) ou (topo, [], None)."""
    top = next(iter(parse_plecs(model).children("Plecs")), None)
    node, chain = top, []
    for want in path:
        node = next((c for s in (node.children("Schematic") if node else []) for c in s.children("Component")
                     if _name(c.get("Name")) == _name(want)), None)
        if node is None:
            return top, [], None
        chain.append(node)
    return top, chain[:-1], chain[-1] if chain else None


def fingerprint(model: Path, path: list) -> dict | None:
    """Resumo do que, no modelo, decide o código do subsistema `path`. None: não achei o subsistema."""
    top, outer, sub = _find(model, path)
    if sub is None:
        return None
    masks = [("Parameter", p.get("Variable"), p.get("Value")) for c in outer for p in c.children("Parameter")]
    masks += [("MaskInit", c.get("MaskInit")) for c in outer if c.get("MaskInit")]
    words = set(WORD.findall(" ".join(_values(sub) + [str(m[-1]) for m in masks])))
    knobs = lambda n: [(k, v) for k, v in n.items if k.startswith(("CodeGen", "Discretiz")) and not isinstance(v, Node)]
    return dict(desenho=_sha([x for x in _canon(sub) if not str(x[0]).startswith("CodeGen")] + masks),
                valores=_sha(_used_vars(top.get("InitializationCommands"), words)),
                ajustes=_sha(sorted(knobs(sub)) + sorted(knobs(top))))


# --------------------------------------------------------------- código gerado

def _header(m: CoderModel) -> tuple[list, str]:
    """Do comentário no começo do .c: caminho do subsistema (sem o modelo) e quando foi gerado."""
    f = next((c for c in m.c_files if c.stem == m.base), m.c_files[0])
    head = read_text(f)[:1200].split("*/")[0]
    p = re.search(r"file for\s*:\s*(.+)", head)
    w = re.search(r"Generated on\s*:\s*(.+)", head)
    return [x for x in p.group(1).strip().split("/")[1:]] if p else [m.base], w.group(1).strip() if w else ""


def _files(m: CoderModel) -> list:
    return [*m.c_files, *m.h_files]


def _code_key(m: CoderModel) -> str:
    """Identidade do código: o conteúdo, sem o comentário do começo (que tem a data)."""
    return _sha([(f.name, read_text(f).split("*/", 1)[-1]) for f in _files(m)])


def code_id(x: CoderModel | CScript) -> str:
    """Resumo curto do código de um bloco, para reconhecer a mesma versão mais tarde."""
    return (_code_key(x) if isinstance(x, CoderModel) else _sha(sorted((k, v.strip()) for k, v in x.code.items() if v)))[:8]


def build_date(when: str) -> str:
    """'24 Dec 2026 13:22:37', como o PLECS escreve -> '24/12/2026 às 13:22'."""
    m = re.match(r"(\d+) (\w{3})\w* (\d{4}) (\d+:\d+)", when)
    k = "JanFebMarAprMayJunJulAugSepOctNovDec".find(m[2]) if m else -1
    return f"{int(m[1]):02d}/{k // 3 + 1:02d}/{m[3]} às {m[4]}" if k >= 0 else when


def model_of(folder: Path) -> Path | None:
    """O PLECS gera em <modelo>_codegen, ao lado do modelo."""
    p = folder.with_name(folder.name.removesuffix("_codegen") + ".plecs")
    return p if folder.name.endswith("_codegen") and p.is_file() else None


class Seen:
    """O que o programa já viu em dia: {código: resumo do modelo}. Fica na pasta de configurações."""

    def __init__(self, file: Path):
        self.file = file
        try:
            self.d = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}

    def put(self, key: str, fp: dict):
        if self.d.get(key) == fp:
            return
        self.d.pop(key, None)
        self.d[key] = fp
        self.d = dict(list(self.d.items())[-MAX_SEEN:])
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(self.d), encoding="utf-8")
        except OSError:
            pass                                         # sem poder gravar, só volta a olhar as datas


def code_state(m: CoderModel, seen: Seen) -> dict:
    """O código está em dia com o modelo salvo?

    old: parece mais velho que o modelo; why: o que mudou; when: data do Build. soon: o modelo foi salvo estes
    segundos depois do Build; não dá para saber se mudou algo nesse intervalo, então só fica a observação.
    """
    if not m.c_files or not m.base:
        return dict(old=False, soon=0, why="", when="", model=None)
    path, when = _header(m)
    model = model_of(m.folder)
    out = dict(old=False, soon=0, why="", when=when, model=str(model) if model else None, sub="/".join(path))
    fp = fingerprint(model, path) if model else None
    if not fp:
        return out
    key = _code_key(m)
    late = model.stat().st_mtime - min(f.stat().st_mtime for f in _files(m))
    was = seen.d.get(key) or {}
    same = all(was.get(k) == fp[k] for k in PARTS)
    if late <= SLACK:                                    # gerado depois de salvar (ou copiado junto)
        seen.put(key, fp)
    elif same:
        out["soon"] = was.get("soon", 0)
    elif late <= SOON:
        out["soon"] = round(late)
        seen.put(key, dict(fp, soon=round(late)))
    else:
        diff = [PARTS[k] for k in PARTS if was and was.get(k) != fp[k]]
        out.update(old=True, why=(" e ".join(diff) + (" mudaram" if len(diff) > 1 or diff[0] != PARTS["desenho"] else " mudou")
                                  + " depois do último Build") if diff else "o modelo foi salvo depois do último Build")
    return out


# --------------------------------------------------------------- PLECS

def unsaved(cs: CScript, model: Path, port: int = PORT) -> bool:
    """O C-Script que está na tela do PLECS é diferente do arquivo? False se não der para saber."""
    if not plecs_online(port):
        return False
    try:
        srv = plecs_server(port, 1.5)
        now = srv.plecs.get(f"{model.stem}/{cs.path}")   # falha se o modelo não estiver aberto
        srv.plecs.load(str(model).replace("\\", "/"))    # falha se o aberto for outro, de mesmo nome
    except (OSError, xmlrpc.client.Error, ValueError):
        return False
    norm = lambda s: str(s or "").replace("\r\n", "\n").strip()
    return any(norm(now[k]) != norm(cs.code.get(k)) for k in CODE_SECTIONS if k in now) or \
        any(norm(now[k]) != norm(cs.params.get(k)) for k in ("Parameters", "Ts", "NumInputs", "NumOutputs", "NumDiscStates")
            if k in now)


def build(m: CoderModel, seen: Seen, port: int = PORT) -> dict:
    """Manda o PLECS gerar de novo o código deste subsistema, do jeito que o modelo está na tela."""
    path, _ = _header(m)
    model = model_of(m.folder)
    if not model:
        raise ConfigError(f"Não achei o modelo do PLECS ao lado da pasta {m.folder.name}. Gere o código no PLECS "
                          "(Coder → Coder options → Build) e clique em “Ler de novo”.")
    top, _, sub = _find(model, path)
    if sub is None:
        raise ConfigError(f"O modelo {model.name} não tem mais o subsistema {'/'.join(path)}. Se ele mudou de nome, "
                          "gere o código no PLECS, remova este bloco e adicione o novo.")
    srv = plecs_server(port)
    full, before, t0 = f"{model.stem}/{'/'.join(path)}", _code_key(m), time.time()
    try:
        srv.plecs.load(str(model).replace("\\", "/"))
        # com o target de uma placa, o PLECS compilaria e gravaria por conta própria: só o Generic serve
        targets = {sub.get("CodeGenTarget") or top.get("CodeGenTarget"), srv.plecs.get(model.stem).get("CodeGenTarget")
                   if not sub.get("CodeGenTarget") else "Generic"}
        if targets != {"Generic"}:
            raise ConfigError(f"O Coder de {path[-1]} não está no target Generic. No PLECS: Coder → Coder options → "
                              "escolha o subsistema → aba Target → Generic. Salve o modelo e tente de novo.")
        srv.plecs.codegen(full)
    except xmlrpc.client.Fault as e:
        msg = rpc_text(e)
        if "already loaded from different location" in msg:
            raise ConfigError(f"O PLECS está com outro modelo de mesmo nome aberto ({model.stem}), de outra pasta. "
                              "Feche-o no PLECS e tente de novo.")
        if "Invalid path" in msg:
            raise ConfigError(f"O PLECS não gera código para {path[-1]}. Clique com o botão direito no subsistema → "
                              "Subsystem → Execution settings e marque Enable code generation.")
        why = re.search(r"Error:\s*(.+)", msg)              # o resto são os passos do Build
        raise ConfigError(f"O PLECS não conseguiu gerar o código de {path[-1]}: {why.group(1) if why else msg}"
                          f"\n\nDetalhes tecnicos:\n{msg}")
    except (OSError, xmlrpc.client.Error) as e:
        raise ConfigError(f"Perdi o contato com o PLECS no meio do Build.\n\nDetalhes tecnicos:\n{e}")
    if min(f.stat().st_mtime for f in _files(m) if f.stem == m.base) < t0 - 2:
        raise ConfigError(f"O PLECS gerou o código, mas não em {m.folder}. Veja a pasta de saída em Coder → Coder options.")
    after = _code_key(m)
    fp = fingerprint(model, path)
    if fp:
        seen.put(after, fp)
    return dict(name=m.base, seconds=time.time() - t0, changed=after != before)
