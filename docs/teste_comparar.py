"""Teste da comparação com o PLECS (p2m/plecs_cmp.py). Uso: python docs/teste_comparar.py"""
import math
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from p2m.generator import ConfigError  # noqa: E402
from p2m.plecs_cmp import compare, read_csv, read_trace  # noqa: E402

OK = []


def check(name, cond):
    OK.append(bool(cond))
    if not cond:
        print("ERRO:", name)


def fails(f, *a):
    try:
        f(*a)
    except ConfigError:
        return True
    return False


# --- um .trace escrito aqui, com o mesmo desenho do arquivo do PLECS
def qs(s):
    b = s.encode("utf-16-be")
    return struct.pack(">I", len(b)) + b


def vec(a):
    return struct.pack(">I3dQ", 1, max(a), min(a), 0.0, len(a)) + struct.pack(f">{len(a)}d", *a)


def trace(plots, traces, middle=6):
    out = struct.pack(">II", 2, len(plots))
    for title, sigs in plots:
        out += qs(title) + struct.pack(">I", len(sigs)) + b"".join(map(qs, sigs))
    out += struct.pack(">I", len(traces))
    for name, t, v in traces:
        out += qs(name) + struct.pack(">2d", t[0], t[-1]) + struct.pack(f">{middle}I", *([2, 1] * middle)[:middle]) + vec(t)
        k = 0
        for _, sigs in plots:
            out += struct.pack(">I", len(sigs))
            for _ in sigs:
                out += vec(v[k])
                k += 1
    return out


# --- uma simulação: degraus a cada 5 ms, controle discreto (com o ponto antes e o depois) e uma ondulação
TS, END = 40e-6, 0.03
random.seed(1)
tt, vo, il, duty, vref = [], [], [], [], []
x = y = 0.0
for k in range(round(END / TS)):
    ref = 15.0 if (k // 125) % 2 else 10.0
    d = 0.02 * (ref - x) + ref / 30
    for m in range(5):
        a = k * TS + m * TS / 5
        if m == 0 and k:
            tt.append(a); vo.append(x); il.append(y); duty.append(duty[-1]); vref.append(vref[-1])   # antes da mudança
        tt.append(a); vo.append(x); il.append(y + 0.2 * (m in (1, 2))); duty.append(d); vref.append(ref)
        y += (30 * d - x) * TS / 5 / 1e-3
        x += (y - x / 5) * TS / 5 / 47e-6
tt.append(END); vo.append(x); il.append(y); duty.append(d); vref.append(ref)
PLOTS = [("Tensao", ["CTRL:3", "PLANTA:2"]), ("Corrente", ["PLANTA:1"]), ("Duty", ["CTRL:1"])]
raw = trace(PLOTS, [("Trace 1", tt, [[0.0] * len(tt)] * 4), ("Saved trace", tt, [vref, vo, il, duty])])
ref = read_trace(raw)
check("nomes", ref.names == ["Tensao: CTRL:3", "Tensao: PLANTA:2", "Corrente: PLANTA:1", "Duty: CTRL:1"])
check("vale a ultima curva guardada", list(ref.v[1]) == vo)
check("arquivo cortado", fails(read_trace, raw[:-8]))
check("arquivo estranho", fails(read_trace, b"\x00\x00\x00\x03" + raw[4:]) and fails(read_trace, b"oi"))

f32 = lambda v: struct.unpack("<f", struct.pack("<f", v))[0]
IDX = {}
for i, a in enumerate(tt):
    IDX[round(a / TS * 5)] = i                          # o último ponto de cada instante (o de depois)


def board(first, n=300, decim=1, pre=60, lag=None):
    """Captura da placa: CTRL.y0 (duty), PLANTA.vo, PLANTA.iL, CTRL.ref a partir do período `first`."""
    data = []
    for c, sig in enumerate((duty, vo, il, vref)):
        z = 1 if lag == c else 0
        data.append([f32(sig[IDX[max(0, first + (i - z) * decim) * 5]]) for i in range(n)])
    return dict(seq=1, n=n, ch=4, dt=TS * decim, pre=pre, data=data)


def good(r, first, tol=2e-6):
    return r["shift"] == first and [w["curve"] for w in r["rows"]] == [3, 1, 2, 0] and all(w["max"] < tol for w in r["rows"])


for first in (0, 37, 200, 444):
    check(f"acha o instante {first}", good(compare(board(first), ref, TS), first))
check("amostra a cada 2 periodos", good(compare(board(31, decim=2), ref, TS), 31))
check("um sinal atrasado aparece", (lambda r: r["shift"] == 100 and r["rows"][0]["max"] > 1e-3 and r["rows"][1]["max"] < 2e-6)(
    compare(board(100, lag=0), ref, TS)))

# captura "dentro do período" (5 pontos por período): com gatilho, ela pode começar no meio de um período
for first in (1000, 1003, 1249):
    fine = dict(seq=1, n=400, ch=4, dt=TS / 5, pre=80, data=[[f32(sig[IDX[first + i]]) for i in range(400)]
                                                            for sig in (duty, vo, il, vref)])
    r = compare(fine, ref, TS)
    check(f"dentro do periodo, a partir do ponto {first % 5}", good(r, first) and abs(r["offset"] - (first + 80) * TS / 5) < 1e-9)

# partida: as 60 primeiras amostras são de antes de armar
cap = board(0)
for a in cap["data"]:
    a[:] = [7.0] * 60 + a[:-60]
r = compare(cap, ref, TS)
check("partida", good(r, -60) and r["rows"][1]["used"] == 240 and abs(r["offset"]) < 1e-12)

# captura mais longa que a simulação: o trecho certo é o que já está em regime, porque o 1º ciclo parte do zero
from p2m.plecs_cmp import Ref  # noqa: E402
P = 250                                                   # períodos por ciclo; a simulação tem 3 ciclos
sq = lambda k: 5.0 if k % P < P // 2 else 3.3
one = [sq(k) * (1 - math.exp(-k / 25)) if k < P // 2 else sq(k) + (5 - 3.3) * math.exp(-(k - P // 2) / 25) for k in range(P)]
reg = [5.0 - (5 - 3.3) * math.exp(-k / 25) if k < P // 2 else one[k] for k in range(P)]
long = Ref(["ref", "vo"], [k * TS for k in range(3 * P)], [[sq(k) for k in range(3 * P)], one + reg + reg], sigs=["ref", "vo"])
cap = dict(seq=1, n=200, ch=2, dt=4 * TS, pre=40, data=[[f32(sq(i * 4 - 160 + 3 + P)) for i in range(200)],
                                                        [f32(reg[(i * 4 - 160 + 3) % P]) for i in range(200)]])
r = compare(cap, long, TS)
check("captura mais longa que a simulacao", abs(r["offset"] - (2 * P + 3) * TS) < 1e-9 and max(w["max"] for w in r["rows"]) < 1e-5
      and any("caem fora" in x for x in r["notes"]))

# sinal amostrado: o PLECS grava o último instante arredondado (1,5999999999999999 no lugar de 1,6)
ta = [k * 0.1 for k in range(17)]
raw2 = bytearray(trace([("Media", ["Periodic Average"])], [("Saved trace", ta, [[float(k) for k in range(17)]])]))
i = bytes(raw2).index(struct.pack(">d", ta[-1]))
raw2[i:i + 8] = struct.pack(">d", math.nextafter(ta[-1], 9))
check("ultimo instante arredondado", ta[-1] in read_trace(bytes(raw2)).t and len(read_trace(bytes(raw2)).t) == 17)

# Scope com uma curva só (velocidade de um motor) e vários sinais na placa: antes do degrau tudo é quase zero, e a
# corrente se pareceria com a velocidade parada. Vale o trecho em que a velocidade bate com a velocidade
spin = [0.0 if k < 600 else 125 * (1 - math.exp(-(k - 600) / 60)) for k in range(1500)]
iq = [0.0 if k < 600 else 8 * math.exp(-(k - 600) / 40) for k in range(1500)]
one = Ref(["Speed"], [k * TS for k in range(1500)], [spin], sigs=["Speed Sensor:Speed"])
sigs = [[2.27 + 0.05 * math.sin(k / 9) for k in range(1500)], iq, [a * math.cos(k / 7) for k, a in enumerate(iq)],
        [0.5 + 0.2 * math.sin(k / 11) for k in range(1500)], [0.5 + 0.2 * math.cos(k / 11) for k in range(1500)],
        [120.0 * (k >= 600) for k in range(1500)], spin]
r = compare(dict(seq=1, n=250, ch=7, dt=2 * TS, pre=50, data=[[f32(s[500 + 2 * i]) for i in range(250)] for s in sigs],
                 names=["CTRL.id", "CTRL.iq", "PLANTA.ia", "CTRL.duty[0]", "CTRL.duty[1]", "REF.y0", "PLANTA.w"]), one, TS)
check("uma curva para varios sinais", r["shift"] == 500 and [w["curve"] for w in r["rows"]] == [None] * 6 + [0] and r["rows"][6]["max"] < 1e-4)

# quase empate: a corrente senoidal vem um pouco adiantada na placa e puxa o encaixe um periodo para o lado; quem diz o
# instante certo e a subida rapida. Periodo de 1/6000 s com 6 algarismos, como a placa manda pela serial
T6, dec6 = 1 / 6000, 5
puls = [0.0 if k < 6000 else 10 * (math.exp(-(k - 6000) / 60) - math.exp(-(k - 6000) / 5)) for k in range(9000)]
seno = lambda k: 0.0 if k < 6000 else 5 * math.sin(2 * math.pi * (k - 6000) / 150)
mot = Ref(["iq", "ia"], [k * T6 for k in range(9000)], [puls, [seno(k) for k in range(9000)]], sigs=["iq", "ia"])
for fase in range(dec6):
    i0 = 6000 + fase - 51 * dec6
    cap = dict(seq=1, n=256, ch=2, dt=float(f"{dec6 * T6:.5e}"), pre=51,
               data=[[f32(puls[i0 + i * dec6]) for i in range(256)], [f32(seno(i0 + i * dec6 + 0.85)) for i in range(256)]])
    r = compare(cap, mot, float(f"{T6:.5e}"))
    check(f"quase empate, fase {fase}: vale a subida rapida", r["shift"] == i0 and r["rows"][0]["max"] < 0.05)

r = compare(board(100), ref, TS, shift=101)
check("instante escolhido a mao", r["shift"] == 101 and r["rows"][1]["max"] > 1e-3 and not r["auto"])
r = compare(board(100), ref, TS, {0: None, 1: 0})
check("pares escolhidos a mao", r["rows"][0]["curve"] is None and r["rows"][1]["curve"] == 0 and r["rows"][1]["max"] > 1)
check("par que nao existe", fails(compare, board(100), ref, TS, {0: 99}))

# com os nomes da placa: o pico do período (CTRL.y1) se parece com a corrente, mas não está no Scope
cap = board(100)
cap["data"].append([a + 0.1 for a in cap["data"][2]])
r = compare(cap | dict(ch=5, names=["CTRL.y0.0", "PLANTA.vo", "PLANTA.iL", "CTRL.y2.0", "CTRL.y1.0"]), ref, TS)
check("os nomes evitam par errado", good(dict(r, rows=r["rows"][:4]), 100) and r["rows"][4]["curve"] is None)
r = compare(cap | dict(ch=5, names=["CTRL.y0.0", "vo", "iL", "CTRL.y2.0", "x"]), ref, TS)
check("uma curva por sinal", good(dict(r, rows=r["rows"][:4]), 100) and r["rows"][4]["curve"] is None)
bad = board(100)
bad["data"][0] = [0.5 * a + 0.3 for a in bad["data"][0]]
r = compare(bad | dict(names=["CTRL.y0", "PLANTA.vo", "PLANTA.iL", "CTRL.y2"]), ref, TS)
check("sinal diferente continua ligado pelo nome", r["shift"] == 100 and r["rows"][0]["curve"] == 3 and r["rows"][0]["max"] > 0.1)

cap = board(100)
cap["data"][1][5] = math.nan
check("amostra invalida nao atrapalha", good(compare(cap, ref, TS), 100))
cap = board(100)
cap["data"] = [[random.random() for _ in range(300)] for _ in range(4)]
r = compare(cap, ref, TS)
check("nada parecido: avisa", all(w["curve"] is None for w in r["rows"]) and any("Não achei" in x for x in r["notes"]))
cap["data"] = [[2.0] * 300 for _ in range(4)]
check("sinais parados: avisa", any("Nenhum sinal variou" in x for x in compare(cap, ref, TS)["notes"]))
check("captura maior que a simulacao", fails(compare, board(0, 300, 1) | dict(dt=TS * 20), ref, TS))
check("passo que nao combina", fails(compare, board(0) | dict(dt=TS * 1.5), ref, TS))

# CSV: do PLECS, com vírgula decimal, e o que este programa exporta
rows = list(zip(tt, vref, vo, il, duty))
a = read_csv('"Time / s","CTRL:3","PLANTA:2","PLANTA:1","CTRL:1"\n' + "\n".join(",".join(map(repr, r)) for r in rows))
b = read_csv("t_s;ref;vo;iL;d\r\n" + "\r\n".join(";".join(repr(x).replace(".", ",") for x in r) for r in rows))
check("csv do PLECS", good(compare(board(200), a, TS), 200) and a.names[1] == "PLANTA:2")
check("csv com virgula decimal", good(compare(board(200), b, TS), 200) and b.names == ["ref", "vo", "iL", "d"])
cp = board(200) | dict(names=["CTRL.y0", "PLANTA.vo", "PLANTA.iL", "CTRL.y2"])
other = "t_s;" + ";".join(cp["names"]) + "\n" + "\n".join(";".join([f"{(i - 60) * TS:.7g}".replace(".", ",")] + [repr(d[i]).replace(".", ",") for d in cp["data"]]) for i in range(300))
r = compare(cp, read_csv(other), TS)
check("captura contra captura salva", [w["curve"] for w in r["rows"]] == [0, 1, 2, 3] and all(w["max"] < 1e-6 for w in r["rows"]) and abs(r["offset"]) < 1e-9)
check("csv ruim", fails(read_csv, "") and fails(read_csv, "t,a\n0,1\n1,x") and fails(read_csv, "t,a\n1,1\n0,2") and fails(read_csv, "t,a\n0,1\n1"))

print(f"{sum(OK)} de {len(OK)} certos")
sys.exit(0 if all(OK) else 1)
