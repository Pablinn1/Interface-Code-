"""Coder Studio (plecs2mcu) - interface grafica.

Abre uma janela (Edge em modo aplicativo, ou o navegador padrao) servida por um
servidor local em 127.0.0.1. Fecha sozinho quando a janela e fechada.

  python interface.py                 abre a janela
  python interface.py --sem-janela --porta 8765 --token dev   (desenvolvimento)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import select
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p2m import edition, toolchain  # noqa: E402
from p2m.edition import SEEN_FILE, SETTINGS_FILE, WORKSPACE  # noqa: E402
from p2m.serial_link import SIM_PORT, SWD_PORT, SerialLink, list_ports  # noqa: E402
from p2m.generator import (ConfigError, load_board, make_plan, pick_cscript, project_path,  # noqa: E402
                           tunable_params)
from p2m.coder_reader import find_codegen_folder, read_coder_folder  # noqa: E402
from p2m.examples import copy_example, list_examples, read_guide  # noqa: E402
from p2m.plecs_cmp import compare, list_scopes, model_vars, read_file, run_plecs  # noqa: E402
from p2m.plecs_sync import Seen, build, build_date, code_id, code_state, unsaved  # noqa: E402
from p2m.report import save_report, version  # noqa: E402
from p2m.service import (default_output, describe_block, describe_board,  # noqa: E402
                         describe_model, list_coder, normalize_project,
                         list_boards, plan_summary, prepare)

def _finite(o):
    """Troca NaN/infinito por None (null): JSON padrao nao aceita, e o navegador recusaria."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


ROOT = Path(__file__).resolve().parent
UI_DIR = ROOT / "ui"
EXAMPLES = ROOT / "Simple Tests"


# --------------------------------------------------------------- utilidades

def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(**kw):
    s = load_settings()
    s.update(kw)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


def split_error(e: Exception) -> dict:
    msg = str(e)
    if "\n\nDetalhes tecnicos:\n" in msg:
        m, d = msg.split("\n\nDetalhes tecnicos:\n", 1)
        return dict(message=m, details=d)
    return dict(message=msg, details="")


def stamp_of(files: list) -> str:
    return "|".join(str(f.stat().st_mtime_ns) for f in files)


def project_dir(req: dict) -> Path:
    p = req.get("project_path")
    if p:
        return Path(p).resolve().parent
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    return WORKSPACE


_DIALOG = r'''
import sys, tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True)
kind, init, name = sys.argv[1], sys.argv[2], sys.argv[3]
ft = {"curva": [("Curva do Scope", "*.csv *.trace")], "plecs": [("Modelo do PLECS", "*.plecs")], "json": [("Projeto Coder Studio", "*.json")]}
if kind == "save":
    p = filedialog.asksaveasfilename(title="Salvar projeto", defaultextension=".json",
                                     filetypes=ft["json"], initialdir=init or None,
                                     initialfile=name)
elif kind == "folder":
    p = filedialog.askdirectory(title="Pasta gerada pelo PLECS Coder (*_codegen)",
                                initialdir=init or None, mustexist=True)
else:
    p = filedialog.askopenfilename(title="Abrir", filetypes=ft[kind] + [("Todos", "*.*")],
                                   initialdir=init or None)
sys.stdout.write(p or "")
'''


def file_dialog(kind: str, initial: str = "", name: str = "") -> str:
    init_dir = ""
    if initial:
        ip = Path(initial)
        init_dir = str(ip if ip.is_dir() else ip.parent)
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-5] + ".exe"
    r = subprocess.run([exe, "-c", _DIALOG, kind, init_dir, name],
                       capture_output=True, text=True, encoding="utf-8",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout.strip().replace("/", os.sep)


# ---------------------------------------------------------- tarefa (build)

class Job:
    def __init__(self, action: str):
        self.id = secrets.token_hex(4)
        self.action = action
        self.state = "rodando"
        labels = ["Conferir ligações e gerar o código", "Compilar"]
        if action == "gravar":
            labels.append("Gravar na placa")
        self.steps = [dict(label=l, state="pendente") for l in labels]
        self.result: dict = {}
        self.error: dict | None = None
        self.started = time.time()

    def step(self, k: int, state: str):
        self.steps[k]["state"] = state

    def to_json(self):
        return dict(id=self.id, action=self.action, state=self.state, steps=self.steps,
                    result=self.result, error=self.error,
                    elapsed=round(time.time() - self.started, 1))


JOB: Job | None = None
LINK = SerialLink()
JOB_LOCK = threading.Lock()


def run_job(job: Job, proj: dict, pdir: Path):
    k = 0
    try:
        job.step(0, "rodando")
        plan, out = prepare(proj, pdir)
        job.result.update(summary=plan_summary(plan), out=str(out))
        job.step(0, "ok"); k = 1
        job.step(1, "rodando")
        settings = proj.get("ferramentas", {})
        res = toolchain.build(plan.board, out, settings, name="firmware")
        b = plan.board
        job.result.update(flash=res["flash"], ram=res["ram"], flash_kb=b["flash_kb"],
                          ram_kb=b["ram_kb"], warnings=res["warnings"], elf=str(res["elf"]), gcc=res["gcc"])
        job.step(1, "ok")
        if job.action == "gravar":
            k = 2
            job.step(2, "rodando")
            # painel pelo ST-LINK: o OpenOCD dele segura o cabo; solta para gravar
            panel_swd = LINK.port == SWD_PORT
            if panel_swd:
                LINK.disconnect()
            try:
                toolchain.flash(b, res["elf"], settings)
                if LINK.port not in (None, SIM_PORT):
                    LINK.drop_scope()       # mesmo projeto recompilado: a captura e do codigo anterior
            finally:
                if panel_swd:
                    try:
                        LINK.connect(SWD_PORT, swd=dict(board=b, settings=settings))
                    except Exception as e:
                        LINK.error = f"Nao consegui reconectar o painel depois de gravar: {e}"
            job.step(2, "ok")
        job.state = "ok"
    except ConfigError as e:
        job.step(k, "erro")
        job.error = split_error(e)
        job.state = "erro"
    except Exception as e:  # erro inesperado: mostra o traceback nos detalhes
        job.step(k, "erro")
        job.error = dict(message=f"Erro inesperado: {e}", details=traceback.format_exc())
        job.state = "erro"


# ------------------------------------------------------------------ HTTP

class App:
    """Vida da janela. Ela mantem uma resposta aberta (/api/hold) enquanto existe: o navegador
    atrasa ou congela os cronometros de uma janela escondida, mas nao fecha essa conexao."""
    token = ""
    ref = None                       # curva do PLECS para comparar com a captura
    reports = set()                  # pastas e arquivos de relatorio criados nesta sessao
    last_ping = 0.0
    guard = False          # com janela propria: sem ela, para de segurar a placa e encerra
    holds = 0
    lost_at = 0.0          # quando a ultima conexao da janela caiu
    lock = threading.Lock()

    @classmethod
    def window_ok(cls) -> bool:
        """Manda sinal de vida para a placa? Recarregar a pagina derruba a conexao por um instante."""
        return not cls.guard or cls.holds > 0 or time.time() - cls.lost_at < WINDOW_GRACE

    @classmethod
    def window_gone(cls) -> bool:
        return (cls.holds == 0 and cls.last_ping > 0
                and time.time() - max(cls.last_ping, cls.lost_at) > EXIT_AFTER)


WINDOW_GRACE = 4.0         # s sem janela ate a placa deixar de receber sinal de vida (e desarmar)
EXIT_AFTER = 25.0          # s sem janela ate o programa encerrar


class Handler(BaseHTTPRequestHandler):
    server_version = "CoderStudio"

    def log_message(self, fmt, *args):  # silencioso
        pass

    # -- respostas
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        try:
            body = json.dumps(obj, ensure_ascii=False, allow_nan=False)
        except ValueError:    # NaN/infinito de um sinal: o navegador nao le; vira null
            body = json.dumps(_finite(obj), ensure_ascii=False, allow_nan=False)
        self._send(code, body.encode("utf-8"), "application/json; charset=utf-8")

    # -- GET: arquivos da interface
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            path = "/index.html"
        f = (UI_DIR / path.lstrip("/")).resolve()
        if UI_DIR.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"nao encontrado", "text/plain")
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}.get(
            f.suffix, "application/octet-stream")
        data = f.read_bytes()
        if f.name == "index.html":
            data = data.replace(b"{{NOME}}", edition.NAME.encode("utf-8")).replace(b"{{ETIQUETA}}", edition.TAG.encode("utf-8"))
        self._send(200, data, ctype)

    # -- POST: API
    def do_POST(self):
        if self.headers.get("X-Token") != App.token:
            return self._json(dict(error=dict(message="acesso negado")), 403)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(dict(error=dict(message="pedido invalido")), 400)
        name = urlparse(self.path).path.removeprefix("/api/")
        if name == "hold":
            return self._hold()
        fn = getattr(self, "api_" + name, None)
        if not fn:
            return self._json(dict(error=dict(message="funcao desconhecida")), 404)
        try:
            self._json(fn(req))
        except ConfigError as e:
            self._json(dict(error=split_error(e)))
        except (KeyError, ValueError) as e:
            self._json(dict(error=dict(message=f"Dado invalido: {e}", details="")))
        except Exception as e:
            self._json(dict(error=dict(message=f"Erro inesperado: {e}",
                                       details=traceback.format_exc())))

    def _hold(self):
        """Fica aberta enquanto a janela existir. Fechou a janela: o soquete fecha na hora."""
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with App.lock:
            App.holds += 1
        App.last_ping = time.time()
        try:
            while True:
                self.wfile.write(b".")
                self.wfile.flush()
                if select.select([self.connection], [], [], 2.0)[0] and not self.connection.recv(64):
                    break
        except OSError:
            pass
        finally:
            with App.lock:
                App.holds -= 1
                if App.holds == 0:
                    App.lost_at = time.time()

    # -- API
    def api_ping(self, req):
        App.last_ping = time.time()
        return dict(ok=True)

    def api_start(self, req):
        s = load_settings()
        return dict(boards=list_boards(), last_project=s.get("last_project"),
                    last_model=s.get("last_model"), last_coder=s.get("last_coder"),
                    report_author=s.get("report_author", ""),
                    workspace=str(WORKSPACE))

    def api_board(self, req):
        return describe_board(req["id"])

    def api_browse(self, req):
        return dict(path=file_dialog(req["kind"], req.get("initial", ""), req.get("name", "")))

    def api_model(self, req):
        d = describe_model(req["path"])
        save_settings(last_model=d["path"])
        return d

    def api_coder(self, req):
        subs = list_coder(req["path"])
        if not subs[0]["base"] and subs[0]["problems"]:
            raise ConfigError(subs[0]["problems"][0])
        save_settings(last_coder=subs[0]["folder"])
        return dict(folder=subs[0]["folder"], subs=subs)

    def api_open_project(self, req):
        p = Path(req["path"])
        proj = json.loads(p.read_text(encoding="utf-8"))
        if proj.get("modelo"):
            proj["modelo"] = str(project_path(p.parent, proj["modelo"]))
        proj = normalize_project(proj, p.parent)
        save_settings(last_project=str(p))
        return dict(project=proj, path=str(p))

    def api_blocks(self, req):
        pdir = project_dir(req)
        return dict(blocks=[describe_block(b, pdir) for b in req.get("blocos", [])])

    def api_save_project(self, req):
        p = Path(req["path"])
        if p.suffix.lower() != ".json":
            p = p.with_suffix(".json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(req["project"], indent=2, ensure_ascii=False), encoding="utf-8")
        save_settings(last_project=str(p))
        return dict(path=str(p))

    def api_validate(self, req):
        proj = req["project"]
        plan = make_plan(proj, project_dir(req))
        s = plan_summary(plan)
        s["out"] = str(project_dir(req) / default_output(proj))
        return s

    def api_run(self, req):
        global JOB
        with JOB_LOCK:
            if JOB and JOB.state == "rodando":
                return dict(error=dict(message="Já existe uma compilação em andamento.",
                                       details=""))
            JOB = Job("gravar" if req.get("action") == "gravar" else "compilar")
            threading.Thread(target=run_job, args=(JOB, req["project"], project_dir(req)),
                             daemon=True).start()
            return JOB.to_json()

    def api_job(self, req):
        return JOB.to_json() if JOB else dict(state="nenhum")

    def api_open_folder(self, req):
        p = Path(req["path"])
        if not p.is_dir():
            raise ConfigError("A pasta ainda nao existe. Compile primeiro.")
        os.startfile(p)  # noqa: S606 - abre no Explorer, pedido pelo usuario
        return dict(ok=True)


    # -- painel ao vivo
    def api_ports(self, req):
        s = load_settings()
        return dict(ports=list_ports(), connected=LINK.port, last=s.get("last_port"))

    def api_connect(self, req):
        sim = None
        if req["port"] == SIM_PORT and req.get("project"):
            try:   # o simulador imita os sinais do projeto aberto
                plan = make_plan(req["project"], project_dir(req))
                shown = plan.panel_inputs()
                sim = dict(names=[s.name for s in shown + plan.y], ts=plan.ts,
                           label=plan.label, nu=len(shown), auto_arm=plan.auto_arm,
                           params=[(q["name"], q["value"]) for q in tunable_params(plan)])
            except Exception:
                sim = None
        swd = None
        if req["port"] == SWD_PORT and req.get("project"):
            proj = req["project"]
            swd = dict(board=load_board(proj.get("placa", "")), settings=proj.get("ferramentas", {}))
        try:
            LINK.connect(req["port"], sim, swd)
        except RuntimeError as e:
            raise ConfigError(str(e))
        save_settings(last_port=req["port"])
        return LINK.status()

    def api_disconnect(self, req):
        LINK.disconnect()
        return LINK.status()

    def api_live(self, req):
        return LINK.status()

    def _cmd(self, cmd):
        try:
            LINK.send(cmd)
        except (RuntimeError, OSError) as e:
            raise ConfigError(str(e))

    def api_scope_arm(self, req):
        decim = max(1, int(req.get("decim", 1)))
        ch = int(req.get("trig_ch", -1))
        lvl = float(req.get("level", 0.0))
        edge = 1 if req.get("edge", "subida") == "subida" else 0
        pre = max(0, int(req.get("pre", 0)))
        fine = " 1" if req.get("fine") else ""       # todos os pontos do circuito no periodo
        self._cmd(f"S {decim} {ch} {lvl:.7g} {edge} {pre}{fine}")
        LINK.armed = True
        return dict(ok=True)

    def api_scope_force(self, req):
        self._cmd("F")
        return dict(ok=True)

    def api_scope_cancel(self, req):
        self._cmd("X")
        LINK.armed = False
        return dict(ok=True)

    def api_arm(self, req):
        """Liga as saidas. Os blocos recomecam do estado inicial."""
        self._cmd("A")
        return dict(ok=True)

    def api_disarm(self, req):
        self._cmd("D")
        return dict(ok=True)

    def api_reboot(self, req):
        """Reinicia a placa (sai de uma parada por falha). Volta desarmada."""
        self._cmd("Z")
        return dict(ok=True)

    def api_reset_max(self, req):
        self._cmd("R")
        return dict(ok=True)

    def api_param(self, req):
        """Muda um parametro na placa (fica na RAM: volta ao valor gravado ao resetar)."""
        i = int(req["index"])
        v = float(req["value"])
        if not math.isfinite(v):
            raise ConfigError("Valor invalido.")
        self._cmd(f"P {i} {v:.9g}")
        return dict(ok=True)

    def api_scope_data(self, req):
        return LINK.scope or dict(seq=0)

    # -- exemplos e guia
    def api_examples(self, req):
        return dict(examples=list_examples(EXAMPLES, WORKSPACE))

    def api_example_copy(self, req):
        return dict(path=str(copy_example(EXAMPLES, req["id"], WORKSPACE)))

    def api_guide(self, req):
        return read_guide(Path(req["path"]))

    def api_project_folder(self, req):
        p = Path(req["path"]).parent
        if not p.is_dir():
            raise ConfigError("A pasta do projeto nao existe mais.")
        os.startfile(p)  # noqa: S606 - abre no Explorer, pedido pelo usuario
        return dict(ok=True)

    def api_open_model(self, req):
        """Abre no PLECS um modelo do projeto (sem `path`: o primeiro)."""
        ms = self._models(req)
        want = [p for p in ms if not req.get("path") or p == Path(req["path"])]
        if not want:
            raise ConfigError("Nao achei o modelo do PLECS deste projeto.")
        try:
            os.startfile(want[0])  # noqa: S606 - um .plecs do projeto, pedido pelo usuario
        except OSError as e:
            raise ConfigError(f"O Windows nao conseguiu abrir {want[0].name}. O PLECS esta instalado?\n\nDetalhes tecnicos:\n{e}")
        return dict(ok=True)

    # -- em dia com o PLECS
    def _coder(self, pdir, b):
        return read_coder_folder(find_codegen_folder(project_path(pdir, b["pasta"])), b.get("subsistema"), b.get("nome"))

    def api_sync(self, req):
        """Cada bloco esta em dia com o modelo? stamp muda quando os arquivos do bloco mudam."""
        pdir, seen, out = project_dir(req), Seen(SEEN_FILE), []
        for b in req["project"].get("blocos", []):
            r = dict(name=b.get("nome"), old=False, soon=0, unsaved=False, why="", when="", stamp="")
            out.append(r)
            try:
                if b.get("tipo") == "coder":
                    m = self._coder(pdir, b)
                    r.update(code_state(m, seen), stamp=stamp_of([*m.c_files, *m.h_files]))
                else:
                    p = project_path(pdir, b["modelo"])
                    r["stamp"] = stamp_of([p])
                    r["unsaved"] = unsaved(pick_cscript(p, b.get("cscript")), p)
            except (ConfigError, OSError, KeyError, ValueError):
                pass                                 # o passo 1 ja mostra o problema do bloco
        return dict(blocks=out)

    def api_plecs_build(self, req):
        """Pede ao PLECS o codigo novo dos blocos `names`."""
        pdir, seen, done = project_dir(req), Seen(SEEN_FILE), []
        for b in req["project"].get("blocos", []):
            if b.get("tipo") == "coder" and b.get("nome") in req["names"]:
                done.append(dict(build(self._coder(pdir, b), seen), name=b.get("nome")))
        return dict(done=done)

    # -- comparacao com o PLECS
    def _models(self, req) -> list:
        """Modelos do PLECS de onde sairam os blocos do projeto."""
        pdir, out = project_dir(req), []
        for b in req["project"].get("blocos", []):
            if b.get("modelo"):
                p = project_path(pdir, b["modelo"])
            else:                                    # <modelo>_codegen fica ao lado do modelo
                f = project_path(pdir, b.get("pasta", ""))
                p = f.with_name(f.name.removesuffix("_codegen") + ".plecs")
            if p.is_file() and p not in out:
                out.append(p)
        return out

    def api_plecs_info(self, req):
        """Os modelos do projeto, com os Scopes de cada um."""
        return dict(models=[dict(path=str(p), name=p.stem, scopes=list_scopes(p)) for p in self._models(req)])

    def _set_ref(self, ref):
        App.ref = ref
        return dict(source=ref.source, curves=ref.names)

    def api_plecs_run(self, req):
        """Simula no PLECS com os parametros da placa (os dos C-Scripts) e guarda a curva do Scope."""
        variables, notes = {}, []
        st = LINK.status()
        if req.get("live") and st.get("params"):
            plan = make_plan(req["project"], project_dir(req))
            if st["info"] and st["info"]["model"] != plan.label and st["port"] != SIM_PORT:
                notes.append("A placa roda outro projeto: simulei com os valores do modelo.")
            else:
                mine = {q["name"] for q in tunable_params(plan) if q["kind"] == "cscript"}
                variables, notes = model_vars(req["model"], {q["name"]: q["value"] for q in st["params"]
                                                             if q["name"] in mine})
        ref = run_plecs(req["model"], req["scope"], variables)
        ref.notes += notes
        return self._set_ref(ref)

    def api_plecs_file(self, req):
        return self._set_ref(read_file(req["path"]))

    def api_compare(self, req):
        cap, st = LINK.scope, LINK.status()
        if not App.ref:
            raise ConfigError("Busque primeiro a curva do PLECS.")
        if not cap or cap["seq"] != req["seq"] or not st["info"]:
            raise ConfigError("Esta captura já não vale mais. Faça outra.")
        # o período do projeto é o exato; o da serial vem com 6 algarismos
        ts, own = st["info"]["ts"], req.get("ts")
        return compare(cap, App.ref, own if own and abs(own - ts) <= 1e-5 * ts else ts, req.get("pairs"), req.get("shift"))

    # -- relatorio
    def api_report(self, req):
        """Pasta do teste: relatorio, figura, dados e copia do projeto, com a captura que esta na tela."""
        cap, st, pdir, proj = LINK.scope, LINK.status(), project_dir(req), req["project"]
        if not cap or cap["seq"] != req["seq"] or not st["info"]:
            raise ConfigError("Esta captura já não vale mais. Faça outra.")
        plan = make_plan(proj, pdir)
        if cap["model"] != plan.label:
            raise ConfigError(f"A captura é de {cap['model']}, mas o projeto aberto é {plan.label}. Abra o projeto que está na placa.")
        cmp = compare(cap, App.ref, plan.ts, req.get("pairs"), req.get("shift")) if req.get("compare") and App.ref else None
        warn = ["Captura forçada: o gatilho não disparou, então o zero do tempo é um instante qualquer."] if req.get("forced") else []
        sources, seen = [], Seen(SEEN_FILE)
        for b in plan.blocks:
            if b.coder:
                s = code_state(b.coder, seen)
                sources.append(dict(name=b.name, kind=b.kind, file=b.coder.folder.name + "/" + b.coder.base, text={},
                                    code=f"gerado em {build_date(s['when'])}, resumo {code_id(b.coder)}" if s["when"] else f"resumo {code_id(b.coder)}"))
                if s["old"]:
                    warn.append(f"O código de {b.name} podia estar antigo: {s['why']}.")
            else:
                model = next(project_path(pdir, x["modelo"]) for x in proj["blocos"] if x.get("nome") == b.name)
                sources.append(dict(name=b.name, kind=b.kind, file=f"{model.name} → {b.cs.path}", code=f"resumo {code_id(b.cs)}",
                                    text={k: v for k, v in b.cs.code.items() if v and v.strip()}))
        board = {p["name"]: p["value"] for p in cap["params"]}
        params = []
        for q in tunable_params(plan):
            v = board.get(q["name"])
            params.append(dict(name=q["name"], value=v, flash=q["value"],
                               live=v is not None and abs(v - q["value"]) > 1e-6 * max(abs(v), abs(q["value"]))))
        save_settings(report_author=req.get("author", ""))
        out = save_report(dict(title=req["title"], author=req.get("author", ""), notes=req.get("notes", ""), cap=cap, info=st["info"],
                               tele=cap["tele"], plan=plan, cmp=cmp, params=params, hidden=req.get("hidden", []),
                               trigger=req.get("trigger", ""), chart=req["chart"], figure=req["figure"], sources=sources,
                               pins={p["pin"]: p["conn"] for p in describe_board(proj.get("placa", "nucleo_f401re"))["pins"] if p.get("conn")},
                               warnings=warn, version=version(ROOT), simulator=st["port"] == SIM_PORT), proj, pdir)
        App.reports |= {out["folder"], out["html"], out["pdf"]}
        return out

    def api_report_open(self, req):
        if req["path"] not in App.reports or not Path(req["path"]).exists():
            raise ConfigError("O relatório não está mais lá.")
        os.startfile(req["path"])  # noqa: S606 - relatorio criado por este programa, pedido pelo usuario
        return dict(ok=True)


# ------------------------------------------------------------------ janela

def open_window(url: str):
    edge = [Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe"
            for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    exe = next((str(e) for e in edge if e.is_file()), None) or shutil.which("msedge") \
        or shutil.which("chrome")
    if exe:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1320,900"])
    else:
        webbrowser.open(url)


def watchdog(server: ThreadingHTTPServer):
    """Encerra o servidor depois que a janela e fechada (nunca no meio de uma gravacao)."""
    while True:
        time.sleep(2)
        if App.window_gone() and not (JOB and JOB.state == "rodando"):
            server.shutdown()
            return


def main():
    ap = argparse.ArgumentParser(description="Interface do Coder Studio")
    ap.add_argument("--porta", type=int, default=0)
    ap.add_argument("--token", default="")
    ap.add_argument("--sem-janela", action="store_true")
    a = ap.parse_args()
    App.token = a.token or secrets.token_urlsafe(16)
    server = ThreadingHTTPServer(("127.0.0.1", a.porta), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/?t={App.token}"
    print(f"{edition.NAME}: interface em {url}", flush=True)
    LINK.may_beat = App.window_ok
    if not a.sem_janela:
        App.guard = True
        App.lost_at = time.time() + 60          # tempo para o navegador abrir
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
        open_window(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        LINK.disconnect()    # solta a porta / o ST-LINK (painel pelo cabo SWD)


if __name__ == "__main__":
    main()
