"""Painel pelo ST-LINK: o mesmo protocolo da serial, pelo cabo de gravacao (SWD).

O firmware tem um canal no formato SEGGER RTT no inicio da RAM (secao .p2m_rtt).
O OpenOCD le e escreve esse canal com a placa rodando e o entrega numa porta TCP
local; esta classe imita a interface de serial.Serial (readline/read/write/close),
entao o resto do painel nao muda. Serve para placas sem porta COM, como a Blue Pill
com ST-LINK V2 avulso (original ou paralelo).
"""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import threading
import time
from collections import deque

from . import toolchain

SWD_PORT = "STLINK"
RTT_ADDR = 0x20000000        # secao .p2m_rtt do linker
RTT_SEARCH = 256             # bytes procurados a partir de RTT_ADDR
RTT_UP_WR = 36               # posicao de wr do canal placa -> PC (rd vem logo depois)


def _tie_to_us(proc):
    """Windows: poe o OpenOCD num "job" que o sistema encerra junto com este programa.
    Sem isso, fechar a janela a forca deixaria o OpenOCD segurando o ST-LINK, e a
    proxima gravacao falharia com "ST-LINK ocupado"."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic),
                        ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000      # KILL_ON_JOB_CLOSE
        if (k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k32.AssignProcessToJobObject(job, int(proc._handle))):
            return job      # o handle fica aberto ate este programa terminar
        k32.CloseHandle(job)
    except Exception:
        pass
    return None


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class SwdPort:
    """Conexao com a placa pelo ST-LINK, com cara de porta serial."""

    def __init__(self, board: dict, settings: dict | None = None):
        tools = toolchain.find_tools(settings or {})
        ocd = tools["openocd"]
        if not ocd.exists():
            raise RuntimeError(f"OpenOCD nao encontrado em {ocd}.")
        self.board = board
        self.log = deque(maxlen=80)
        self.buf = bytearray()
        self.resync = True       # pode comecar no meio de uma linha: descarta ate o '\n'
        self.sock = None
        self.tcl = None
        self.closed = False
        self._close_lock = threading.Lock()
        self._job = None
        self.tcl_port, self.rtt_port = _free_port(), _free_port()

        cfgs = board["openocd_cfg"]
        cfgs = [cfgs] if isinstance(cfgs, str) else list(cfgs)
        cmd = [str(ocd), "-s", str(tools["openocd_scripts"])]
        for c in board.get("openocd_pre", []):
            cmd += ["-c", c]
        for c in cfgs:
            cmd += ["-f", c]
        cmd += ["-c", "gdb_port disabled", "-c", "telnet_port disabled",
                "-c", f"tcl_port {self.tcl_port}", "-c", "init",
                "-c", f'rtt setup 0x{RTT_ADDR:08x} {RTT_SEARCH} "SEGGER RTT"',
                "-c", "rtt polling_interval 10",
                "-c", f"rtt server start {self.rtt_port} 0"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, creationflags=flags)
        self._job = _tie_to_us(self.proc)
        threading.Thread(target=self._drain, daemon=True).start()
        try:
            self._open_tcl()
            self._start_rtt()
            self.sock = socket.create_connection(("127.0.0.1", self.rtt_port), timeout=3)
        except Exception:
            self.close()
            raise

    # ------------------------------------------------------------ OpenOCD
    def _drain(self):
        for raw in iter(self.proc.stdout.readline, b""):
            self.log.append(raw.decode("utf-8", "replace").rstrip())

    def _ocd_failed(self) -> RuntimeError:
        text = "\n".join(self.log)
        if re.search(toolchain.OCD_BUSY_RE, text):
            msg = toolchain.OCD_BUSY_MSG
        elif re.search(r"open failed|unable to open|LIBUSB|No device|not found", text, re.I):
            msg = ("O ST-LINK nao foi encontrado. Confira o cabo USB (precisa ser de dados) e se "
                   "o driver do ST-LINK esta instalado.")
        elif re.search(r"init mode failed|unable to connect|Error connecting DP|target voltage", text, re.I):
            msg = ("O ST-LINK nao conseguiu falar com a placa. " +
                   (self.board.get("flash_hint") or "Confira os fios SWD e a alimentacao.") +
                   " Confira tambem se a placa escolhida no passo 2 e a que esta ligada.")
        else:
            msg = "O OpenOCD parou ao abrir o ST-LINK."
        return RuntimeError(f"{msg}\n\nDetalhes do OpenOCD:\n" + text[-1500:])

    def _open_tcl(self):
        t0 = time.time()
        while time.time() - t0 < 10:
            if self.proc.poll() is not None:
                time.sleep(0.2)            # deixa o resto da saida chegar
                raise self._ocd_failed()
            try:
                self.tcl = socket.create_connection(("127.0.0.1", self.tcl_port), timeout=1)
                self.tcl.settimeout(5)
                return
            except OSError:
                time.sleep(0.15)
        raise RuntimeError("O OpenOCD nao respondeu em 10 s.\n\n" + "\n".join(self.log)[-1500:])

    def cmd(self, line: str) -> str:
        """Roda um comando no OpenOCD (porta TCL) e devolve a resposta."""
        self.tcl.sendall(line.encode() + b"\x1a")
        out = b""
        while not out.endswith(b"\x1a"):
            chunk = self.tcl.recv(4096)
            if not chunk:
                raise ConnectionError("o OpenOCD fechou a conexao")
            out += chunk
        return out[:-1].decode("utf-8", "replace")

    def _words(self, addr: int, n: int) -> list[int]:
        try:
            return [int(x, 0) for x in self.cmd(f"read_memory 0x{addr:08x} 32 {n}").split()]
        except (ValueError, OSError):
            return []

    def _start_rtt(self):
        """Procura o canal na RAM. Logo depois de um reset ele pode ainda nao existir."""
        for _ in range(12):
            self.cmd("rtt start")
            if re.search(r"\b0:", self.cmd("rtt channels")):
                self._discard_old()
                return
            time.sleep(0.4)
        raise RuntimeError(self._why_no_channel())

    def _discard_old(self):
        """Joga fora o que sobrou de uma conexao anterior (rd = wr do canal placa -> PC),
        para o painel comecar numa linha inteira. A placa so volta a escrever quando
        recebe o primeiro comando deste painel."""
        wr = self._words(RTT_ADDR + RTT_UP_WR, 1)
        if wr:
            self.cmd(f"mww 0x{RTT_ADDR + RTT_UP_WR + 4:08x} 0x{wr[0]:x}")

    def _why_no_channel(self) -> str:
        flash = self._words(0x08000000, 2)
        boot = self._words(0x00000000, 2)
        if flash and boot and flash != boot:
            return ("A placa esta rodando o carregador de fabrica da ST, nao o programa gravado: "
                    "o jumper BOOT0 esta em 1. Coloque os dois jumpers no lado 0 e aperte RESET "
                    "(para gravar pelo ST-LINK nao precisa mudar o BOOT0).")
        if flash and flash[0] == 0xFFFFFFFF:
            return "A placa esta vazia. Grave o projeto no passo 3."
        return ("O ST-LINK falou com a placa, mas o programa gravado nao tem o canal do painel "
                "(foi gravado por uma versao antiga, ou esta parado/travado). Grave de novo no "
                "passo 3 e aperte RESET.")

    # --------------------------------------------- cara de serial.Serial
    def _fill(self, timeout: float) -> bool:
        self.sock.settimeout(timeout)
        try:
            data = self.sock.recv(65536)
        except socket.timeout:
            return False
        if not data:
            if self.proc.poll() is not None:
                raise ConnectionError("o OpenOCD parou (ST-LINK desconectado?)")
            raise ConnectionError("o OpenOCD fechou o canal da placa")
        self.buf += data
        return True

    def readline(self) -> bytes:
        t0 = time.time()
        while self.resync and time.time() - t0 < 0.2:
            if self.buf[:1] in (b"#", b"["):     # as mensagens comecam assim
                self.resync = False
            elif b"\n" in self.buf:
                del self.buf[:self.buf.find(b"\n") + 1]
                self.resync = False
            elif not self._fill(0.2):
                return b""
        if self.resync:
            return b""
        while b"\n" not in self.buf and time.time() - t0 < 0.2:
            if not self._fill(0.2):
                break
        i = self.buf.find(b"\n")
        n = len(self.buf) if i < 0 else i + 1
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read(self, n: int) -> bytes:
        if not self.buf:
            self._fill(0.2)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def write(self, data: bytes):
        self.sock.sendall(data)

    def close(self):
        with self._close_lock:          # a queda (leitura) e o Desconectar podem chegar juntos
            if self.closed:
                return
            self.closed = True
            self._close()

    def _close(self):
        for s in (self.sock, self.tcl):
            if s is None:
                continue
            try:
                if s is self.tcl:
                    s.sendall(b"shutdown\x1a")
                s.close()
            except OSError:
                pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        if self._job:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job))
            self._job = None
