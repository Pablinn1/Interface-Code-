"""Qual edicao do Coder Studio e esta: a oficial (ramo main) ou a Lab (ramo lab).

LAB e a unica linha que muda entre os dois ramos. A Lab usa nome, configuracoes e pastas
proprias, para as duas ficarem abertas no mesmo computador sem uma mexer nos arquivos da outra.
"""
from pathlib import Path

LAB = False

NAME = "Coder Studio Lab" if LAB else "Coder Studio"
SUFFIX = "_lab" if LAB else ""                                    # fim do nome das pastas build_*
WORKSPACE = Path.home() / "Documents" / ("plecs2mcu Lab" if LAB else "plecs2mcu")
SETTINGS_FILE = Path.home() / ".plecs2mcu" / f"interface{SUFFIX}.json"
SEEN_FILE = Path.home() / ".plecs2mcu" / f"codigo_visto{SUFFIX}.json"   # codigo do Coder que ja foi visto em dia
TAG = ('<span class="lab-tag" title="Versão paralela, para experimentar. A oficial é o Coder Studio.">LAB</span>'
       if LAB else "")
