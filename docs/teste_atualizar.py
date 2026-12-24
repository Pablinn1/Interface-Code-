"""Teste do aviso de código velho (p2m/plecs_sync.py). Não precisa do PLECS. Uso: python docs/teste_atualizar.py"""
import base64
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from p2m.coder_reader import read_coder_folder  # noqa: E402
from p2m.plecs_reader import find_cscripts  # noqa: E402
from p2m.plecs_sync import Seen, code_state, fingerprint, model_of  # noqa: E402

OK = []


def check(name, cond):
    OK.append(bool(cond))
    if not cond:
        print("ERRO:", name)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src = ROOT / "Simple Tests" / "Buck_desenhado"
    model, folder = tmp / "Buck_desenhado.plecs", tmp / "Buck_desenhado_codegen"
    shutil.copy(src / model.name, model)
    shutil.copytree(src / folder.name, folder)
    text = model.read_bytes().decode("utf-8").replace("\r\n", "\n")
    clock = [1_800_000_000]
    store = tmp / "visto.json"

    def save(t=None, files=(model,)):
        """Salva o modelo (ou outros arquivos) um minuto depois."""
        if t is not None:
            model.write_text(t, encoding="utf-8", newline="\n")
        clock[0] += 60
        for f in files:
            os.utime(f, (clock[0], clock[0]))

    def state():
        return code_state(read_coder_folder(folder, "PLANTA"), Seen(store))

    def swap(a, b, t=None, n=1):
        t = text if t is None else t
        assert t.count(a) >= 1, a
        return t.replace(a, b, n)

    init = lambda f: re.sub(r'InitializationCommands (base64 )?("[^"]*"\s*)+', lambda m: "InitializationCommands " +
                            '"' + f(INIT).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"') + '"\n  ', text, count=1)
    from p2m.plecs_reader import parse_plecs
    INIT = parse_plecs(model).children("Plecs")[0].get("InitializationCommands")
    i0 = text.index('"PLANTA"', text.index("Subsystem"))   # início da PLANTA no arquivo
    inside = lambda a, b: text[:i0] + swap(a, b, text[i0:])

    codes = [*folder.iterdir()]
    save(text, codes + [model])                          # clone do GitHub: tudo com a mesma data
    check("arquivos copiados juntos", not state()["old"] and state()["when"])
    save(text)
    check("salvou sem mudar nada", not state()["old"])
    pos = re.search(r"Position\s+\[\d+, \d+\]", text[i0:]).group(0)
    save(inside(pos, "Position      [777, 333]"))
    check("arrastou um bloco", not state()["old"])
    m = re.search(r'(Variable\s+"UpdateFcn"\s+Value\s+)(base64 )?((?:"[^"]*"\s*)+)', text[text.index('"CTRL"'):])
    code = "".join(re.findall(r'"([^"]*)"', m.group(3)))
    code = base64.b64decode(code).decode("utf-8") if m.group(2) else code.replace("\\n", "\n")
    new = base64.b64encode(swap("integ = i_novo", "integ = 0.5*i_novo", code).encode("utf-8")).decode()
    save(swap(m.group(0), f'{m.group(1)}base64 "{new}"\n        '))
    check("a troca no C-Script chegou ao arquivo", any("0.5*i_novo" in c.code["UpdateFcn"] for c in find_cscripts(model)))
    check("mexeu so no C-Script", not state()["old"])
    save(init(lambda s: re.sub(r"Kp\s*=\s*[\d.]+", "Kp = 0.055", s)))
    check("a troca do Kp chegou ao arquivo", "0.055" in parse_plecs(model).children("Plecs")[0].get("InitializationCommands"))
    check("mudou so o Kp do controle", not state()["old"])
    save(init(lambda s: s + "\n% so um comentario"))
    check("so um comentario", not state()["old"])

    save(init(lambda s: re.sub(r"(?m)^R\s*=\s*\d+", "R = 7", s)))
    r = state()
    check("mudou a carga R na Initialization", r["old"] and "Initialization" in r["why"])
    val = re.search(r'Variable\s+"L"\s+Value\s+"([^"]*)"', text[i0:])
    save(inside(val.group(0), val.group(0).replace(f'"{val.group(1)}"', '"2e-3"')))
    r = state()
    check("mudou o indutor", r["old"] and r["why"] == "o desenho mudou depois do último Build")
    save(inside('CodeGenSampleTime "T/N"', 'CodeGenSampleTime "T/5"'))
    r = state()
    check("mudou um ajuste do Coder", r["old"] and "ajustes" in r["why"])
    save(text)
    check("voltou ao que era", not state()["old"])

    save(inside(val.group(0), val.group(0).replace(f'"{val.group(1)}"', '"2e-3"')))
    c = folder / "PLANTA.c"
    c.write_text(c.read_text(encoding="utf-8").replace("PLANTA_first", "PLANTA_first ", 1), encoding="utf-8")
    save(None, codes)
    check("Build feito a mao no PLECS", not state()["old"])
    save()
    check("salvou de novo depois do Build", not state()["old"])

    # o hábito de fazer o Build e salvar em seguida: só uma observação, e ela não vira alarme depois
    c.write_text(c.read_text(encoding="utf-8").replace("PLANTA_first", "PLANTA_first ", 1), encoding="utf-8")
    save(None, codes)
    state()                                              # a tela olhou entre o Build e o salvar
    save(init(lambda s: re.sub(r"(?m)^R\s*=\s*\d+", "R = 9", s)))
    os.utime(model, (clock[0] - 50, clock[0] - 50))
    r = state()
    check("Build e salvar 10 s depois", not r["old"] and r["soon"] == 10)
    save()
    r = state()
    check("salvou de novo, sem mudar", not r["old"] and r["soon"] == 10)
    save(text)
    check("depois mudou a carga", state()["old"])

    store.unlink()
    save()
    r = state()
    check("nunca visto e modelo mais novo", r["old"] and "salvo depois" in r["why"])
    store.write_text("estragado")
    check("arquivo de lembranca estragado", state()["old"])
    model.rename(tmp / "Outro.plecs")
    r = state()
    check("sem o modelo ao lado", not r["old"] and r["model"] is None)
    check("pasta com outro nome", model_of(tmp / "qualquer") is None)
    check("subsistema que nao existe", fingerprint(tmp / "Outro.plecs", ["NADA"]) is None)

print(f"{sum(OK)} de {len(OK)} certos")
sys.exit(0 if all(OK) else 1)
