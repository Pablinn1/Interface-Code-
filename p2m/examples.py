"""Exemplos prontos: a lista do botão "Novo" e a cópia de um deles para a pasta da pessoa.

Cada pasta de `Simple Tests` com um `exemplo.json` (titulo, resumo, precisa, projeto, ordem) entra na lista.
O programa abre sempre uma cópia: o original continua igual para a próxima vez e para as atualizações.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .generator import ConfigError

CARD = "exemplo.json"
SKIP = shutil.ignore_patterns("build_*", "__pycache__", "*.autosave", "*.trace")


def list_examples(root: Path, workspace: Path) -> list[dict]:
    """Exemplos em ordem. `copy`: projeto da cópia mais recente que a pessoa já tem, ou None."""
    out = []
    for f in root.glob(f"*/{CARD}"):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            proj = c["projeto"]
            if not (f.parent / proj).is_file():
                continue
            mine = [p / proj for p in workspace.glob(f"{f.parent.name}*") if (p / CARD).is_file() and (p / proj).is_file()]
            last = max(mine, key=lambda p: p.stat().st_mtime, default=None)
            out.append(dict(id=f.parent.name, title=c["titulo"], text=c.get("resumo", ""), needs=c.get("precisa", ""),
                            order=c.get("ordem", 99), project=proj, copy=str(last) if last else None))
        except (OSError, ValueError, KeyError, TypeError):
            continue                                     # um exemplo estragado não esconde os outros
    return sorted(out, key=lambda e: (e["order"], e["title"]))


def copy_example(root: Path, name: str, workspace: Path) -> Path:
    """Copia o exemplo para a pasta da pessoa, sem mexer em cópias que ela já tenha. Devolve o projeto."""
    ex = next((e for e in list_examples(root, workspace) if e["id"] == name), None)
    if not ex:
        raise ConfigError(f"Exemplo não encontrado: {name}")
    workspace.mkdir(parents=True, exist_ok=True)
    k, dst = 1, workspace / name
    while dst.exists():
        k += 1
        dst = workspace / f"{name} ({k})"
    try:
        shutil.copytree(root / name, dst, ignore=SKIP)   # guarda as datas: o código continua em dia com o modelo
    except (OSError, shutil.Error) as e:
        raise ConfigError(f"Não consegui copiar o exemplo para {dst}.\n\nDetalhes tecnicos:\n{e}")
    return dst / ex["project"]


def read_guide(project: Path) -> dict:
    """O README da pasta do projeto, para mostrar ao lado."""
    f = project.parent / "README.md"
    if not f.is_file() or f.stat().st_size > 200_000:
        return dict(text="", example=False)
    return dict(text=f.read_text(encoding="utf-8", errors="replace"), example=(project.parent / CARD).is_file())
