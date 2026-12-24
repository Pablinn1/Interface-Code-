"""Conexao serial com a placa: telemetria e osciloscopio (protocolo em p2m_main.c).

Inclui um SIMULADOR que fala o mesmo protocolo, para testar a interface sem placa.
"""
from __future__ import annotations

import math
import random
import struct
import threading
import time
from collections import deque

SIM_PORT = "SIMULADOR"
SWD_PORT = "STLINK"          # painel pelo cabo de gravacao (swd_link.py)
BAUD = 115200
SCOPE_END = b"\n#END\n"     # fecha cada captura: se nao vier, algum byte se perdeu


def list_ports() -> list[dict]:
    out = []
    try:
        from serial.tools import list_ports as lp
        for p in lp.comports():
            stlink = (p.vid == 0x0483) or "stlink" in (p.description or "").lower().replace("-", "")
            out.append(dict(port=p.device, desc=p.description or p.device, stlink=stlink))
    except ImportError:
        pass
    out.sort(key=lambda d: (not d["stlink"], d["port"]))
    out.append(dict(port=SWD_PORT, desc="ST-LINK pelo cabo de gravação (SWD), sem porta COM",
                    stlink=False, swd=True))
    out.append(dict(port=SIM_PORT, desc="Simulador (sem placa, para testar a tela)", stlink=False))
    return out


def _floats(txt: str) -> list[float]:
    out = []
    for x in txt.split(","):
        try:
            out.append(float(x))
        except ValueError:
            out.append(float("nan"))
    return out


class SerialLink:
    def __init__(self):
        self.lock = threading.Lock()
        self.ser = None
        self.port = None
        self.thread = None
        self.may_beat = lambda: True    # a interface troca: sem janela, nao segura a placa armada
        self._reset()

    def _reset(self):
        self.info = None
        self.tele = None
        self.tele_at = 0.0
        self.stop_reason = None
        self.log = deque(maxlen=30)
        self.scope = None
        self.scope_seq = 0
        self.armed = False
        self.error = None
        self.legacy = False
        self.fine_refused = 0           # capturas de todos os pontos que a placa recusou
        self.params = None        # [{name, value}] vindos de #PARAM
        self.asked_at = 0.0
        self.swd = None           # placa e ferramentas da conexao pelo ST-LINK

    # ------------------------------------------------------------ conexao
    def connect(self, port: str, sim: dict | None = None, swd: dict | None = None):
        """sim: sinais do simulador; swd: {"board": ..., "settings": ...} para SWD_PORT."""
        self.disconnect()
        self._reset()
        if port == SIM_PORT:
            ser = FakeBoard(**(sim or {}))
        elif port == SWD_PORT:
            if not swd:
                raise RuntimeError("Abra o projeto antes de conectar pelo ST-LINK: o painel "
                                   "precisa saber qual e a placa.")
            from .swd_link import SwdPort
            ser = SwdPort(swd["board"], swd.get("settings"))
            self.swd = swd
        else:
            try:
                import serial
            except ImportError:
                raise RuntimeError("Falta o pacote pyserial. Instale com: pip install pyserial")
            try:
                ser = serial.Serial(port, BAUD, timeout=0.2)
            except serial.SerialException as e:
                msg = str(e)
                if "Access is denied" in msg or "PermissionError" in msg:
                    raise RuntimeError(f"A porta {port} esta ocupada por outro programa "
                                       "(PuTTY, PowerShell, PLECS...). Feche-o e tente de novo.")
                if "FileNotFoundError" in msg:
                    raise RuntimeError(f"A porta {port} nao existe agora: a placa esta sem energia ou "
                                       f"o cabo USB esta solto.\n\nDetalhes tecnicos:\n{msg}")
                raise RuntimeError(f"Nao consegui abrir {port}: {msg}")
        self.ser, self.port = ser, port
        self.thread = threading.Thread(target=self._reader, args=(ser,), daemon=True)
        self.thread.start()
        threading.Thread(target=self._beat, args=(ser,), daemon=True).start()
        self.send("I")

    def _beat(self, ser):
        """Sinal de vida: armada pelo painel, a placa desarma se ficar 1 s sem receber nada
        (cabo solto, PC travado ou programa fechado)."""
        while self.ser is ser:
            time.sleep(0.3)
            if not self.may_beat():
                continue
            try:
                with self.lock:
                    ser.write(b"H\n")
            except Exception:
                pass

    def disconnect(self):
        ser, self.ser, self.port = self.ser, None, None
        if ser:
            try:
                ser.close()
            except Exception:
                pass

    def send(self, cmd: str):
        ser = self.ser
        if not ser:
            raise RuntimeError("Nao conectado a placa.")
        with self.lock:
            ser.write((cmd + "\n").encode("ascii"))

    def drop_scope(self):
        """A placa recebeu outro programa: a captura guardada (ou pedida) nao vale mais. Sem
        isto, os dados antigos apareceriam com os nomes dos sinais novos, na tela e no CSV."""
        self.scope, self.armed = None, False
        self.scope_seq += 1

    def _ask_info(self):
        """Pede a identificacao de novo quando os dados nao combinam com a que temos."""
        if time.time() - self.asked_at > 1.0:
            self.asked_at = time.time()
            try:
                self.send("I")
            except Exception:
                pass

    # ------------------------------------------------------------ leitura
    def _reader(self, ser):
        pending = b""
        try:
            while self.ser is ser:
                chunk = ser.readline()
                if not chunk:
                    continue
                pending += chunk
                if not pending.endswith(b"\n"):
                    continue
                line, pending = pending.decode("utf-8", "replace").strip(), b""
                if line.startswith("#SCOPE|"):
                    self._read_scope(ser, line)
                elif line:
                    self._line(line)
        except Exception as e:  # cabo desconectado, porta sumiu...
            if self.ser is ser:
                self.error = f"A conexao caiu: {e}"
                self.ser = None
                try:            # solta a porta (pelo ST-LINK: fecha o OpenOCD)
                    ser.close()
                except Exception:
                    pass

    def _read_exact(self, ser, n: int, timeout: float = 5.0) -> bytes:
        buf, t0 = b"", time.time()
        while len(buf) < n and time.time() - t0 < timeout and self.ser is ser:
            buf += ser.read(n - len(buf))
        return buf

    def _read_scope(self, ser, header: str):
        try:
            _, n, ch, dt, pre = header.split("|")
            n, ch, dt, pre = int(n), int(ch), float(dt), int(pre)
        except ValueError:
            self.log.append("captura com cabecalho invalido")
            return
        raw = self._read_exact(ser, n * ch * 4)
        ok = len(raw) == n * ch * 4 and self._read_exact(ser, len(SCOPE_END)) == SCOPE_END
        info = self.info
        if not ok or not info or (n, ch) != (info["n"], info["ch"]):
            # byte perdido, placa reiniciada no meio do envio ou outro programa na placa
            self.log.append("captura descartada: chegou incompleta ou nao e deste programa")
            self.armed = False
            self._ask_info()
            return
        vals = struct.unpack(f"<{n * ch}f", raw)
        data = [[vals[i * ch + k] for i in range(n)] for k in range(ch)]
        # os nomes vao junto com os dados: quem exporta nao depende do que a placa roda depois
        self.scope = dict(seq=self.scope_seq + 1, n=n, ch=ch, dt=dt, pre=pre, data=data,
                          names=info["names"][:ch], model=info["model"], at=time.time(),
                          params=[dict(p) for p in self.params or []], tele=dict(self.tele or {}))    # para o relatorio
        self.scope_seq += 1
        self.armed = False

    def _line(self, line: str):
        f = line.split("|")
        if f[0] == "#T" and len(f) >= 8:
            try:
                last = self.tele
                self.tele = dict(count=int(f[1]), calc=float(f[2]), calc_max=float(f[3]),
                                 occ=float(f[4]), overruns=int(f[5]), stopped=f[6] == "1",
                                 values=_floats(f[7]) if f[7] else [],
                                 # firmware antigo nao manda: None = sempre ligada
                                 out=(f[8] == "1") if len(f) > 8 else None,
                                 disarm_reason=(f[9] or None) if len(f) > 9 else None)
                self.tele_at = time.time()
                if not self.tele["stopped"]:
                    self.stop_reason = None
                # reiniciou (talvez com outro programa) ou mandou outra quantidade de sinais
                if (last and self.tele["count"] < last["count"]) or (
                        self.info and len(self.tele["values"]) != min(len(self.info["names"]), 16)):
                    self._ask_info()
            except ValueError:
                pass
        elif f[0] == "#INFO" and len(f) >= 8:
            names = f[7].split(",") if f[7] else []
            try:
                info = dict(model=f[1], board=f[2], ts=float(f[3]), n=int(f[4]),
                            ch=int(f[5]), nu=int(f[6]), names=names,
                            points=int(f[8]) if len(f) > 8 and f[8] else 0)   # pontos por periodo
            except ValueError:
                return self._ask_info()
            if self.info is not None and info != self.info:      # gravaram outro programa
                self.drop_scope()
                self.tele = self.params = None
            self.info = info
        elif f[0] == "#PARAM" and len(f) >= 4:
            names = f[2].split(",") if f[2] else []
            try:
                vals = _floats(f[3]) if f[3] else []
            except ValueError:
                vals = []
            self.params = [dict(name=n, value=vals[k] if k < len(vals) else None)
                           for k, n in enumerate(names)]
        elif f[0] == "#STOP":
            self.stop_reason = f[1] if len(f) > 1 else "?"
        elif f[0] == "#FINE":            # captura de todos os pontos recusada: nao cabe no periodo
            self.armed, self.fine_refused = False, self.fine_refused + 1
        elif f[0] == "#END":
            pass
        else:
            if line.startswith("[p2m]") and "| calc" in line:
                self.legacy = True     # firmware da versao anterior (sem painel)
            self.log.append(line)

    # ------------------------------------------------------------- estado
    def status(self) -> dict:
        alive = self.ser is not None
        silent = alive and (time.time() - self.tele_at > 2.0)
        # link_error, e nao "error": a tela trata "error" como falha do pedido e ignorava o resto,
        # deixando "conectado" e "ARMADA" na tela com o cabo fora
        return dict(connected=alive, port=self.port, link_error=self.error, info=self.info,
                    tele=self.tele, silent=silent, stop_reason=self.stop_reason,
                    log=list(self.log)[-8:], scope_seq=self.scope_seq, armed=self.armed,
                    legacy=self.legacy, params=self.params, fine_refused=self.fine_refused)


# ============================================================== simulador

class FakeBoard:
    """Imita o firmware. Sem projeto: u0 = seno com ruido, y0 = 2*u0 limitado (o exemplo do F303).
    Com projeto: usa os nomes de sinais e o periodo dele; entradas sao senos, cada saida
    imita 2*entrada limitada a 0..3.3 V (so para testar a tela)."""

    def __init__(self, names=None, ts=1e-4, label="C-Script", nu=None, params=None, auto_arm=False):
        self.buf = bytearray()
        self.cv = threading.Condition()
        self.t0 = time.time()
        self.ts = float(ts or 1e-4)
        self.label = str(label or "C-Script").replace("|", "/")
        self.names = [str(n).replace(",", " ").replace("|", " ") for n in (names or ["u0", "y0"])]
        self.nu = max(0, min(int(nu if nu is not None else 1), len(self.names)))
        self.chn = min(len(self.names), 8)         # como no firmware: 8 no osciloscopio, 16 na telemetria
        self.n = min(500, 8192 // (4 * self.chn))
        self.calc_max = 0.0
        self.scope_req = None
        self.closed = False
        self.params = [[str(n).replace(",", "_").replace("|", "_"), float(v)] for n, v in (params or [])]
        self.saved = [list(p) for p in self.params]      # valores gravados: voltam ao reiniciar
        self.out = bool(auto_arm)       # armada (saidas ligadas)
        self.by_host = False
        self.reason = ""
        self.last_rx = time.time()
        self._push(b"\n[p2m] Simulador em PC\n")
        self._info()
        threading.Thread(target=self._run, daemon=True).start()

    def _sig(self, t: float) -> list[float]:
        us = [1.4 + 1.1 * math.sin(2 * math.pi * 50 * (k + 1) * t + k) + 0.25 * math.sin(2 * math.pi * 730 * t)
              + random.gauss(0, 0.01) for k in range(self.nu)]
        base = us or [1.4 + 1.1 * math.sin(2 * math.pi * 50 * t)]
        ys = [min(max(2 * base[k % len(base)], 0.0), 3.3) for k in range(len(self.names) - self.nu)]
        return us + ys

    def _push(self, b: bytes):
        with self.cv:
            self.buf += b
            self.cv.notify_all()

    def _info(self):
        self._push(f"#INFO|{self.label}|PC (simulador)|{self.ts:.6e}|{self.n}|{self.chn}|{self.nu}|"
                   f"{','.join(self.names)}\n".encode())
        self._params()

    def _params(self):
        if self.params:
            names = ",".join(n for n, _ in self.params)
            vals = ",".join(f"{v:.5e}" for _, v in self.params)
            self._push(f"#PARAM|{len(self.params)}|{names}|{vals}\n".encode())

    def _run(self):
        while not self.closed:
            time.sleep(0.25)
            t = time.time() - self.t0
            calc = 0.5 + random.random() * 0.05
            self.calc_max = max(self.calc_max, calc)
            if self.out and self.by_host and time.time() - self.last_rx > 1.0:
                self.out, self.reason = False, "o painel parou de responder (cabo solto, PC ou programa fechado)"
            sig = self._sig(t)
            if not self.out:                 # desarmada: so le as entradas; saidas em 0
                sig = sig[:self.nu] + [0.0] * (len(self.names) - self.nu)
            v = ",".join(f"{x:.5e}" for x in sig[:16])
            self._push(f"#T|{int(t / self.ts)}|{calc:.5e}|{self.calc_max:.5e}|5.2|0|0|{v}|"
                       f"{int(self.out)}|{'' if self.out else self.reason}\n".encode())
            req = self.scope_req
            if req and self._capture(*req) and self.scope_req is req:
                self.scope_req = None

    def _capture(self, decim, ch, lvl, edge, pre, force):
        dt = self.ts * decim
        t = time.time() - self.t0
        series = [self._sig(t + k * dt) for k in range(self.n * 4)]
        start = 0
        if ch >= 0 and not force:
            for k in range(max(pre, 1), len(series) - (self.n - pre)):
                a, b = series[k - 1][ch], series[k][ch]
                if (edge and a < lvl <= b) or (not edge and a > lvl >= b):
                    start = k - pre
                    break
            else:
                return False        # sem disparo: continua armado (o PC pode forcar)
        win = series[start:start + self.n]
        payload = struct.pack(f"<{self.n * self.chn}f", *[x for row in win for x in row[:self.chn]])
        self._push(f"#SCOPE|{self.n}|{self.chn}|{dt:.6e}|{pre}\n".encode() + payload + b"\n#END\n")
        self.pending = None
        return True

    # -- interface parecida com serial.Serial
    def write(self, b: bytes):
        self.last_rx = time.time()
        for cmd in b.decode().split("\n"):
            p = cmd.split()
            if not p:
                continue
            if p[0] == "A":
                if not self.out:
                    self.out, self.by_host, self.reason = True, True, ""
            elif p[0] == "D":
                if self.out:
                    self.out, self.reason = False, "desarmada pelo painel"
            elif p[0] == "Z":
                self.out, self.by_host, self.reason = False, False, ""
                self.t0 = time.time()
                self.params = [list(p) for p in self.saved]
                self._push(b"\n[p2m] Simulador em PC\n")
                self._info()
            elif p[0] == "I":
                self._info()
            elif p[0] == "R":
                self.calc_max = 0.0
            elif p[0] == "P" and len(p) >= 3:
                try:
                    i, v = int(p[1]), float(p[2])
                except ValueError:
                    continue
                if 0 <= i < len(self.params) and math.isfinite(v):
                    self.params[i][1] = v
                self._params()
            elif p[0] == "S" and len(p) >= 6:
                decim, ch, lvl, edge, pre = int(p[1]), int(p[2]), float(p[3]), int(p[4]), int(p[5])
                self.pending = (max(decim, 1), ch, lvl, edge, max(0, min(pre, self.n - 1)) if ch >= 0 else 0)
                self.scope_req = self.pending + (False,)
            elif p[0] == "F" and getattr(self, "pending", None):
                self.scope_req = self.pending + (True,)
            elif p[0] == "X":
                self.pending = self.scope_req = None

    def _take(self, n: int | None) -> bytes:
        with self.cv:
            if not self.buf:
                self.cv.wait(0.2)
            if n is None:
                i = self.buf.find(b"\n")
                n = len(self.buf) if i < 0 else i + 1
            out = bytes(self.buf[:n])
            del self.buf[:n]
            return out

    def readline(self) -> bytes:
        return self._take(None)

    def read(self, n: int) -> bytes:
        return self._take(n)

    def close(self):
        self.closed = True
