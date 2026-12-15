"""Compilacao (arm-none-eabi-gcc) e gravacao (OpenOCD), sem make e sem CubeIDE."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from .generator import ConfigError

HOME = Path.home()
DEFAULT_TSP_BIN = HOME / "Documents/Plexim/PLECS 5.0 (64 bit)/PLECS_TSP/tsp_stm32/bin"
DEFAULT_CUBE = HOME / "STM32Cube/Repository"


def find_tools(settings: dict) -> dict:
    tsp = Path(settings.get("tsp_bin") or os.environ.get("P2M_TSP_BIN") or DEFAULT_TSP_BIN)
    gcc_dir = Path(settings.get("gcc_bin") or tsp / "gcc-arm-none-eabi/bin")
    gcc = gcc_dir / "arm-none-eabi-gcc.exe"
    if not gcc.exists():
        w = shutil.which("arm-none-eabi-gcc")
        if not w:
            raise ConfigError("Nao achei o compilador arm-none-eabi-gcc. Informe a pasta em "
                              "\"ferramentas\": {\"gcc_bin\": \"...\"}.")
        gcc = Path(w); gcc_dir = gcc.parent
    ocd_root = Path(settings.get("openocd_dir") or tsp / "openocd")
    return dict(gcc=gcc, objcopy=gcc_dir / gcc.name.replace("gcc", "objcopy"),
                size=gcc_dir / gcc.name.replace("gcc", "size"),
                openocd=ocd_root / "bin/openocd.exe",
                openocd_scripts=ocd_root / "share/openocd/scripts")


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


def find_cube(settings: dict, family: str = "stm32f4") -> Path:
    tag = FAMILIES[family]["cube"]
    key = f"cube_{tag.lower()}"
    if settings.get(key):
        return Path(settings[key])
    cands = sorted(p for p in DEFAULT_CUBE.glob(f"STM32Cube_FW_{tag}_V*")
                   if p.is_dir() and (p / "Drivers/CMSIS").is_dir())
    if not cands:
        raise ConfigError(f"Nao achei o pacote STM32Cube_FW_{tag} (drivers CMSIS da ST). Instale "
                          f"pelo STM32CubeMX/IDE ou informe \"ferramentas\": {{\"{key}\": \"...\"}}.")
    return cands[-1]


def find_cube_f4(settings: dict) -> Path:
    return find_cube(settings, "stm32f4")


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


def build(board: dict, out: Path, settings: dict, name: str = "firmware") -> dict:
    tools = find_tools(settings)
    fam = family_info(board)
    cube = find_cube(settings, board.get("family", "stm32f4"))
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
    for src in sources:
        src = Path(src)
        sub = src.parent.name + "__" if src.parent.name.startswith("blk_") else ""
        obj = objdir / (sub + src.stem + ".o")
        extra = ["-fsingle-precision-constant", "-Wdouble-promotion"] \
            if src.name.startswith("cscript_") else []
        rc, log = _run([tools["gcc"], *cflags, *extra, "-c", src, "-o", obj])
        log_all += log
        if rc:
            (out / "build_log.txt").write_text(log_all, encoding="utf-8")
            friendly = _friendly_compile_error(log)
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
        raise ConfigError(f"Falha na ligacao (link):\n{log.strip()[:3000]}")
    _run([tools["objcopy"], "-O", "binary", elf, out / f"{name}.bin"])
    _, size_txt = _run([tools["size"], elf])
    nums = re.findall(r"^\s*(\d+)\s+(\d+)\s+(\d+)", size_txt, re.M)
    flash = ram = 0
    if nums:
        text, data, bss = map(int, nums[0])
        flash, ram = text + data, data + bss
    warnings = [l for l in log_all.splitlines() if "warning" in l and
                ("cscript_" in l or "C-Script " in l)]
    return dict(elf=elf, flash=flash, ram=ram, warnings=warnings)


# outro programa ja abriu o ST-LINK (o libusb nega o acesso)
OCD_BUSY_RE = r"LIBUSB_ERROR_(ACCESS|BUSY)"
OCD_BUSY_MSG = ("O ST-LINK esta ocupado por outro programa: outra janela do plecs2mcu com o "
                "painel conectado pelo ST-LINK, o STM32CubeIDE, o STM32CubeProgrammer ou o PLECS. "
                "Desconecte o painel (ou feche esse programa) e tente de novo.")


def flash(board: dict, elf: Path, settings: dict) -> str:
    tools = find_tools(settings)
    if not tools["openocd"].exists():
        raise ConfigError(f"OpenOCD nao encontrado em {tools['openocd']}.")
    elf_s = str(elf).replace("\\", "/")
    # "openocd_cfg": um arquivo (placa com ST-LINK embutido) ou uma lista
    # (ex.: ST-LINK V2 avulso + alvo); "openocd_pre": comandos antes dos arquivos
    cfgs = board["openocd_cfg"]
    cfgs = [cfgs] if isinstance(cfgs, str) else list(cfgs)
    cmd = [tools["openocd"], "-s", tools["openocd_scripts"]]
    for c in board.get("openocd_pre", []):
        cmd += ["-c", c]
    for c in cfgs:
        cmd += ["-f", c]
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
