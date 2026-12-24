"""Compilacao (arm-none-eabi-gcc) e gravacao (OpenOCD), sem make e sem CubeIDE."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .coder_fast import MARK
from .generator import ConfigError

HOME = Path.home()
ROOT = Path(__file__).resolve().parent.parent
VENDOR_CMSIS = ROOT / "cmsis"            # copia minima do CMSIS que vem junto (Apache-2.0)
USER_SETTINGS = HOME / ".plecs2mcu" / "interface.json"
DEFAULT_TSP_BIN = HOME / "Documents/Plexim/PLECS 5.0 (64 bit)/PLECS_TSP/tsp_stm32/bin"
DEFAULT_CUBE = HOME / "STM32Cube/Repository"
GCC_EXE, OCD_EXE = "arm-none-eabi-gcc.exe", "openocd.exe"

SETUP_HINT = "Veja o guia INSTALACAO.md (na pasta do Coder Studio)."


def tool_settings(project: dict | None = None) -> dict:
    """Pastas das ferramentas. As do projeto ("ferramentas" no .json) valem mais que as
    deste computador (chave "ferramentas" em ~/.plecs2mcu/interface.json)."""
    try:
        user = json.loads(USER_SETTINGS.read_text(encoding="utf-8")).get("ferramentas") or {}
    except (OSError, ValueError, AttributeError):
        user = {}
    if not isinstance(user, dict):
        user = {}
    return {**user, **(project or {})}


def _program_dirs() -> list[Path]:
    return [Path(os.environ[v]) for v in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(v)]


def _newest(paths) -> list[Path]:
    """Mais novas primeiro (as pastas trazem a versao no nome; 14.3 vem antes de 9.2)."""
    def key(p: Path):
        return [(1, int(t), "") if t.isdigit() else (0, 0, t)
                for t in re.split(r"(\d+)", str(p).lower())]
    return sorted((p for p in paths if p.is_dir()), key=key, reverse=True)


def _gcc_candidates(s: dict) -> list[tuple[Path, str]]:
    """(pasta bin, de onde veio), na ordem em que sao tentadas."""
    tsp = Path(s.get("tsp_bin") or os.environ.get("P2M_TSP_BIN") or DEFAULT_TSP_BIN)
    out = [(tsp / "gcc-arm-none-eabi/bin", "PLECS TSP")]
    w = shutil.which("arm-none-eabi-gcc")
    if w:
        out.append((Path(w).parent, "PATH"))
    for pf in _program_dirs():          # instalador da Arm (Arm GNU Toolchain / GNU Arm Embedded)
        for pat in ("Arm GNU Toolchain arm-none-eabi/*/bin", "GNU Arm Embedded Toolchain/*/bin"):
            out += [(p, "Arm GNU Toolchain") for p in _newest(pf.glob(pat))]
    for ide in _newest(Path("C:/ST").glob("STM32CubeIDE*")):
        plug = ide / "STM32CubeIDE/plugins"
        out += [(p / "tools/bin", "STM32CubeIDE") for p in
                _newest(plug.glob("com.st.stm32cube.ide.mcu.externaltools.gnu-tools-for-stm32*win32*"))]
    return out


def _ocd_candidates(s: dict) -> list[tuple[Path, str]]:
    """(pasta raiz do OpenOCD, de onde veio). O OpenOCD do STM32CubeIDE nao entra: e uma
    versao da ST com outros scripts (sem as placas que usamos)."""
    tsp = Path(s.get("tsp_bin") or os.environ.get("P2M_TSP_BIN") or DEFAULT_TSP_BIN)
    out = [(tsp / "openocd", "PLECS TSP")]
    w = shutil.which("openocd")
    if w:
        out.append((Path(w).parent.parent, "PATH"))
    for pf in _program_dirs():
        out += [(p, "xPack") for p in _newest(pf.glob("xpack-openocd*"))]
    out += [(p, "xPack") for p in _newest(Path("C:/").glob("xpack-openocd*"))]
    appdata = os.environ.get("APPDATA")
    if appdata:                         # instalado pelo xpm
        out += [(p / ".content", "xPack") for p in
                _newest((Path(appdata) / "xPacks/@xpack-dev-tools/openocd").glob("*"))]
    return out


def _ocd_root(p: Path) -> Path:
    """Aceita a pasta raiz do OpenOCD ou a propria pasta bin."""
    return p.parent if (p / OCD_EXE).is_file() and not (p / "bin" / OCD_EXE).is_file() else p


def _ocd_scripts(root: Path) -> Path | None:
    """Pasta de scripts conforme o pacote; None = o proprio OpenOCD acha (xPack)."""
    for sub in ("share/openocd/scripts", "openocd/scripts", "scripts"):
        if (root / sub / "interface").is_dir():
            return root / sub
    return None


def find_gcc(settings: dict | None = None) -> tuple[Path, str]:
    s = tool_settings(settings)
    explicit = s.get("gcc_bin") or os.environ.get("P2M_GCC_BIN")
    if explicit:
        p = Path(explicit)
        p = p.parent if p.is_file() else p
        if not (p / GCC_EXE).is_file():
            raise ConfigError(f"O compilador nao esta na pasta informada em gcc_bin ({p}): falta "
                              f"{GCC_EXE}. Aponte para a pasta 'bin' do Arm GNU Toolchain.")
        return p / GCC_EXE, "configurado"
    for d, origin in _gcc_candidates(s):
        if (d / GCC_EXE).is_file():
            return d / GCC_EXE, origin
    raise ConfigError("Nao achei o compilador arm-none-eabi-gcc. Instale o Arm GNU Toolchain "
                      "(marque a opcao que o coloca no PATH) ou o STM32CubeIDE, ou informe a pasta em "
                      "\"ferramentas\": {\"gcc_bin\": \"...\"}. " + SETUP_HINT)


def find_openocd(settings: dict | None = None) -> tuple[Path, Path | None, str]:
    s = tool_settings(settings)
    explicit = s.get("openocd_dir") or os.environ.get("P2M_OPENOCD_DIR")
    if explicit:
        root = _ocd_root(Path(explicit))
        if not (root / "bin" / OCD_EXE).is_file():
            raise ConfigError(f"O OpenOCD nao esta na pasta informada em openocd_dir ({root}): "
                              f"falta bin\\{OCD_EXE}.")
        return root / "bin" / OCD_EXE, _ocd_scripts(root), "configurado"
    for root, origin in _ocd_candidates(s):
        if (root / "bin" / OCD_EXE).is_file():
            return root / "bin" / OCD_EXE, _ocd_scripts(root), origin
    raise ConfigError("Nao achei o OpenOCD (programa que grava a placa). Instale o xPack OpenOCD "
                      "e ponha a pasta 'bin' dele no PATH, ou informe a pasta em "
                      "\"ferramentas\": {\"openocd_dir\": \"...\"}. " + SETUP_HINT)


def find_tools(settings: dict | None = None, need_openocd: bool = False) -> dict:
    """Compilador sempre; OpenOCD so e exigido para gravar ou conectar pelo ST-LINK."""
    gcc, _ = find_gcc(settings)
    gcc_dir = gcc.parent
    tools = dict(gcc=gcc, objcopy=gcc_dir / gcc.name.replace("gcc", "objcopy"),
                 size=gcc_dir / gcc.name.replace("gcc", "size"), openocd=None, openocd_scripts=None)
    try:
        tools["openocd"], tools["openocd_scripts"], _ = find_openocd(settings)
    except ConfigError:
        if need_openocd:
            raise
    return tools


def openocd_base_cmd(tools: dict, board: dict) -> list:
    """openocd [-s scripts] [comandos antes] -f <cfg>... para a placa."""
    cmd = [tools["openocd"]]
    if tools.get("openocd_scripts"):
        cmd += ["-s", tools["openocd_scripts"]]
    for c in board.get("openocd_pre", []):
        cmd += ["-c", c]
    cfgs = board["openocd_cfg"]
    for c in ([cfgs] if isinstance(cfgs, str) else list(cfgs)):
        cmd += ["-f", c]
    return cmd


# familias: pacote da ST com o CMSIS, pasta do dispositivo e arquivo system_*.c
FAMILIES = {
    "stm32f4": dict(cube="F4", dev="STM32F4xx", system="system_stm32f4xx.c"),
    "stm32f1": dict(cube="F1", dev="STM32F1xx", system="system_stm32f1xx.c"),
}


def family_info(board: dict) -> dict:
    fam = board.get("family", "stm32f4")
    if fam not in FAMILIES:
        raise ConfigError(f"Familia '{fam}' nao suportada. Familias: {', '.join(FAMILIES)}")
    return FAMILIES[fam]


def find_cube(settings: dict | None, family: str = "stm32f4", startup: str | None = None) -> Path:
    """Pasta com Drivers/CMSIS da familia: a configurada, a copia que vem junto (cmsis/) ou
    o pacote STM32Cube_FW_xx mais novo. Com 'startup', so serve a que tem esse arquivo
    (uma placa nova pode usar um chip que a copia minima nao traz)."""
    s = tool_settings(settings)
    fam = FAMILIES[family]
    tag = fam["cube"]
    key = f"cube_{tag.lower()}"
    if s.get(key):
        return Path(s[key])
    cands = [VENDOR_CMSIS / tag] + list(reversed(sorted(
        p for p in DEFAULT_CUBE.glob(f"STM32Cube_FW_{tag}_V*") if p.is_dir())))

    def ok(p: Path) -> bool:
        dev = p / "Drivers/CMSIS/Device/ST" / fam["dev"]
        return (p / "Drivers/CMSIS/Include").is_dir() and \
            (not startup or (dev / "Source/Templates/gcc" / startup).is_file())
    for p in cands:
        if ok(p):
            return p
    raise ConfigError(f"Nao achei os arquivos CMSIS da ST para este chip ({startup or tag}). Instale "
                      f"o pacote STM32Cube_FW_{tag} pelo STM32CubeIDE/MX ou informe "
                      f"\"ferramentas\": {{\"{key}\": \"...\"}}.")


def arch_flags(board: dict) -> list[str]:
    """-mcpu/-mfpu da placa. Sem FPU (Cortex-M3): float em software."""
    cpu = board.get("cpu", "cortex-m4")
    fpu = board.get("fpu")
    if fpu:
        return [f"-mcpu={cpu}", "-mthumb", f"-mfpu={fpu}", "-mfloat-abi=hard"]
    return [f"-mcpu={cpu}", "-mthumb", "-mfloat-abi=soft"]


def _run(cmd, cwd=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _friendly_compile_error(log: str) -> str:
    """Traduz erros do gcc que apontam para o codigo do C-Script (#line)."""
    msgs, lines = [], log.splitlines()
    loc_re = re.compile(r'C-Script (.*?) \[(\w+)\]:(\d+)')
    for k, ln in enumerate(lines):
        m = re.search(r'(?:fatal )?error: (.*)', ln)
        if not m:
            continue
        loc = loc_re.search(ln)
        # erro dentro de uma macro: o local no C-Script vem nas notas seguintes
        j = k + 1
        while not loc and j < len(lines) and j < k + 8 and "error:" not in lines[j]:
            loc = loc_re.search(lines[j]) if "note:" in lines[j] else None
            j += 1
        if loc:
            msgs.append(f"  - C-Script {loc.group(1)}, secao {loc.group(2)}, linha {loc.group(3)}: "
                        f"{m.group(1)}")
    if msgs:
        return "Erro no codigo do C-Script:\n" + "\n".join(msgs)
    return ""


def _brace_hint(src: Path) -> str:
    """Secao do C-Script com chaves desiguais. O gcc aponta o erro so no fim do arquivo."""
    if not re.fullmatch(r"cscript_\d+\.c", src.name):
        return ""
    out = []
    parts = re.split(r'^#line 1 "C-Script (.*) \[(\w+)\]"$', src.read_text(encoding="utf-8"), flags=re.M)
    for name, sec, code in zip(parts[1::3], parts[2::3], parts[3::3]):
        code = re.split(r"^void p2m_cs\d+_\w+\(void\)$", code, flags=re.M)[0]
        code = re.sub(r"""/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", " ", code, flags=re.S)
        if re.search(r"^\s*#\s*(if|el)", code, re.M):
            continue                  # #if/#else: so uma das partes conta, nao da para somar
        left = code.count("{") - code.count("}") + (sec != "Declarations")   # a funcao gerada fecha com uma
        if left:
            out.append(f"  - C-Script {name}, secao {sec}: " +
                       (f"{left} chave(s) '{{' sem fechar" if left > 0 else f"{-left} chave(s) '}}' a mais"))
    return "\n".join(out)


def _friendly_link_error(log: str) -> str:
    """Funcao ou variavel usada no C-Script que nao existe em lugar nenhum."""
    hits = re.findall(r"C-Script ([^\n]*?) \[(\w+)\]:(\d+): undefined reference to `([^']+)'", log)
    return "Erro no codigo do C-Script:\n" + "\n".join(dict.fromkeys(
        f"  - C-Script {n}, secao {s}, linha {ln}: '{f}' nao existe. Defina na secao Declarations ou "
        "confira o nome." for n, s, ln, f in hits)) if hits else ""


def build(board: dict, out: Path, settings: dict, name: str = "firmware") -> dict:
    tools = find_tools(settings)
    fam = family_info(board)
    cube = find_cube(settings, board.get("family", "stm32f4"), board["startup"])
    dev = cube / "Drivers/CMSIS/Device/ST" / fam["dev"]
    startup = dev / "Source/Templates/gcc" / board["startup"]
    system_c = dev / "Source/Templates" / fam["system"]
    tpl = Path(__file__).resolve().parent.parent / "families" / board["family"] / "linker.ld.tpl"
    ld = out / "linker.ld"
    ld.write_text(tpl.read_text(encoding="utf-8")
                  .replace("@FLASH_KB@", str(board["flash_kb"]))
                  .replace("@RAM_KB@", str(board["ram_kb"])), encoding="utf-8")

    objdir = out / "obj"
    objdir.mkdir(exist_ok=True)
    arch = arch_flags(board)
    cflags = arch + ["-O2", "-g", "-std=gnu11", "-Wall", "-ffunction-sections",
                     "-fdata-sections", f"-D{board['cmsis_device']}",
                     f"-I{out}", f"-I{dev / 'Include'}", f"-I{cube / 'Drivers/CMSIS/Include'}"]
    blk_dirs = sorted(d for d in out.glob("blk_*") if d.is_dir())   # codigo do PLECS Coder
    cflags += [f"-I{d}" for d in blk_dirs]
    sources = sorted(out.glob("*.c")) + [c for d in blk_dirs for c in sorted(d.glob("*.c"))] \
        + [system_c, startup]
    objs, log_all = [], ""

    def compile_one(src: Path):
        sub = src.parent.name + "__" if src.parent.name.startswith("blk_") else ""
        obj = objdir / (sub + src.stem + ".o")
        extra = ["-fsingle-precision-constant", "-Wdouble-promotion"] \
            if src.name.startswith("cscript_") else []
        if sub and src.suffix == ".c" and MARK in src.read_text(encoding="utf-8", errors="replace")[:200]:
            # variaveis juntas: menos enderecos para carregar; -O3: mais rapido no laco dos pontos (medido);
            # sem trocar copias por memcpy: o da biblioteca copia byte a byte
            extra += ["-fno-data-sections", "-O3", "-fno-tree-loop-distribute-patterns"]
        return src, sub, obj, _run([tools["gcc"], *cflags, *extra, "-c", src, "-o", obj])

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        results = list(pool.map(compile_one, map(Path, sources)))
    for src, sub, obj, (rc, log) in results:        # na ordem de sempre: o registro sai igual
        log_all += log
        if rc:
            (out / "build_log.txt").write_text(log_all, encoding="utf-8")
            friendly = _friendly_compile_error(log)
            braces = _brace_hint(src)
            if braces:
                friendly = "Erro no codigo do C-Script:\n" + braces
            where = f" (codigo do PLECS Coder, {src.parent.name[4:]})" if sub else ""
            raise ConfigError((friendly or f"Falha ao compilar {src.name}{where}:") +
                              f"\n\nDetalhes tecnicos:\n{log.strip()[:3000]}")
        objs.append(obj)

    elf = out / f"{name}.elf"
    rc, log = _run([tools["gcc"], *arch, "-T", ld, "-Wl,--gc-sections",
                    f"-Wl,-Map={out / (name + '.map')}", "--specs=nano.specs",
                    "--specs=nosys.specs", *objs, "-lm", "-o", elf])
    log_all += log
    (out / "build_log.txt").write_text(log_all, encoding="utf-8")
    if rc:
        raise ConfigError((_friendly_link_error(log) or "Falha na ligacao (link):") +
                          f"\n\nDetalhes tecnicos:\n{log.strip()[:3000]}")
    _run([tools["objcopy"], "-O", "binary", elf, out / f"{name}.bin"])
    _, size_txt = _run([tools["size"], elf])
    nums = re.findall(r"^\s*(\d+)\s+(\d+)\s+(\d+)", size_txt, re.M)
    flash = ram = 0
    if nums:
        text, data, bss = map(int, nums[0])
        flash, ram = text + data, data + bss
    warnings = [l for l in log_all.splitlines() if "warning" in l and
                ("cscript_" in l or "C-Script " in l)]
    _, ver = _run([tools["gcc"], "-dumpfullversion"])
    return dict(elf=elf, flash=flash, ram=ram, warnings=warnings, gcc=ver.strip()[:40])


# outro programa ja abriu o ST-LINK (o libusb nega o acesso)
OCD_BUSY_RE = r"LIBUSB_ERROR_(ACCESS|BUSY)"
OCD_BUSY_MSG = ("O ST-LINK esta ocupado por outro programa: outra janela do Coder Studio com o "
                "painel conectado pelo ST-LINK, o STM32CubeIDE, o STM32CubeProgrammer ou o PLECS. "
                "Desconecte o painel (ou feche esse programa) e tente de novo.")


def flash(board: dict, elf: Path, settings: dict) -> str:
    tools = find_tools(settings, need_openocd=True)
    elf_s = str(elf).replace("\\", "/")
    # "openocd_cfg": um arquivo (placa com ST-LINK embutido) ou uma lista
    # (ex.: ST-LINK V2 avulso + alvo); "openocd_pre": comandos antes dos arquivos
    cmd = openocd_base_cmd(tools, board)
    # depois de gravar, le o inicio da memoria: se o endereco 0 nao for a flash,
    # a placa deu partida pelo carregador da ST (BOOT0 em 1) e o programa nao roda
    rc, log = _run(cmd + ["-c", f"program {{{elf_s}}} verify reset", "-c", "sleep 100",
                          "-c", "mdw 0x00000000 2", "-c", "mdw 0x08000000 2", "-c", "shutdown"])
    if rc:
        hint = ""
        if re.search(OCD_BUSY_RE, log):
            hint = OCD_BUSY_MSG + "\n\n"
        elif re.search(r"open failed|unable to open|LIBUSB|No device", log, re.I):
            hint = ("A placa nao foi encontrada. Confira o cabo USB (precisa ser de dados), "
                    "se o driver do ST-LINK esta instalado e se nenhum outro programa "
                    "(STM32CubeIDE, PLECS) esta usando o ST-LINK.\n\n")
        elif board.get("flash_hint") and re.search(
                r"init mode failed|unable to connect|Error connecting DP|target voltage", log, re.I):
            hint = board["flash_hint"] + "\n\n"
        raise ConfigError(f"{hint}Falha ao gravar a placa.\n\nDetalhes tecnicos:\n{log.strip()[-2500:]}")
    at0 = re.search(r"0x00000000:\s+(\w+)\s+(\w+)", log)
    atf = re.search(r"0x08000000:\s+(\w+)\s+(\w+)", log)
    if at0 and atf and at0.groups() != atf.groups():
        raise ConfigError(
            "Gravou, mas a placa nao esta rodando o programa: ela deu partida pelo carregador "
            "de fabrica da ST porque o pino BOOT0 esta em 1. " +
            board.get("boot0_hint", "Ligue o BOOT0 ao GND e aperte RESET.") +
            " Para gravar pelo ST-LINK o BOOT0 pode ficar sempre em 0.\n\n"
            f"Detalhes tecnicos:\n{log.strip()[-1200:]}")
    return log
