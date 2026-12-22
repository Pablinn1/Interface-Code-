"""Reproduz os numeros do estudo "CurrentTime perde precisao na placa" (Coder Studio).

No firmware (families/*/p2m_main.c), a cada passo armado:
    p2m_time = (float)(++steps) * P2M_TS;      /* steps: uint64_t; P2M_TS: constante float */
e o C-Script le CurrentTime = p2m_time. Este script repete essa conta em float de 32 bits
(numpy.float32, arredondamento ao mais proximo, igual ao Cortex-M4 com FPU e a libgcc do M3)
e mede o efeito. Cada medida usa uma janela de 1 s comecando na idade indicada.
A conta do tempo (uma multiplicacao) e reproduzida bit a bit. Nos osciladores (secao 3), o
Cortex-M4 pode fundir multiplicacao e soma (FMA): muda detalhes do arredondamento, nao a
ordem de grandeza. O limite usado no aviso da geracao (p2m.generator.current_time_limits)
e conferido aqui contra a busca direta.

    python docs/currenttime_float32.py            (Ts = 50 us)
    python docs/currenttime_float32.py 20e-6      (outro Ts, em segundos)

Requer numpy. Nao usa a placa.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from p2m.generator import current_time_limits  # noqa: E402  (calculo usado no aviso da geracao)

F = np.float32
F_SIG = 60.0          # Hz: seno de referencia usado nos exemplos
WIN = 1.0             # s: janela de cada medida


def br(x: float, nd: int = 1) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def board_time(steps: np.ndarray, ts: float) -> np.ndarray:
    """CurrentTime como a placa calcula: (float)steps * (float)Ts, tudo em float."""
    return (steps.astype(F) * F(ts)).astype(F)


def first_freeze(ts: float) -> float:
    """Busca direta do primeiro passo em que CurrentTime nao muda."""
    for k in range(-4, 40):                    # o tempo so pode parar logo apos uma potencia de 2
        n0 = max(int(2.0 ** k / ts) - 4, 0)
        s = np.arange(n0, n0 + 2_000_000, dtype=np.int64)
        d = np.diff(board_time(s, ts).astype(np.float64))
        if (d == 0).any():
            return float(s[np.argmax(d == 0)] * ts)
    return float("nan")


def first_interval_error(ts: float, frac: float = 0.10) -> float:
    """Busca direta da primeira faixa [2^k, 2^(k+1)) em que um intervalo medido com
    CurrentTime erra mais que frac (200 mil passos a partir de cada potencia de 2)."""
    for k in range(-4, 40):
        n0 = max(int(math.ceil(2.0 ** k / ts)), 1)
        s = np.arange(n0, n0 + 200_000, dtype=np.int64)
        d = np.diff(board_time(s, ts).astype(np.float64))
        d = d[(s[1:] * ts) < 2.0 ** (k + 1)]           # so dentro desta faixa
        if (d == 0).any() or (len(d) and np.abs(ts / d - 1).max() > frac):
            return 2.0 ** k
    return float("nan")


def fmt_age(sec: float) -> str:
    if sec < 120:
        return f"{br(sec, 0)} s"
    if sec < 3600:
        return f"{br(sec / 60)} min"
    return f"{br(sec / 3600)} h"


def window(age: float, ts: float) -> dict:
    n0 = int(round(age / ts))
    s = np.arange(n0, n0 + int(WIN / ts) + 1, dtype=np.int64)
    t = board_time(s, ts).astype(np.float64)
    exact = s * ts
    d = np.diff(t)
    pos = d[d > 0]
    w = 2 * math.pi * F_SIG
    arg_board = (F(w) * board_time(s, ts)).astype(F)                 # sin(2*pi*60*CurrentTime) em float
    arg_exact_t = (F(w) * exact.astype(F)).astype(F)                  # tempo exato, ainda em float
    ref = np.sin(w * exact)
    return dict(
        terr=np.abs(t - exact).max(),
        dmin=d.min(), dmax=d.max(), zero=(d == 0).mean() * 100,
        derr=(np.abs(ts / pos - 1).max() * 100) if len(pos) else float("nan"),
        sin_board=np.abs(np.sin(arg_board.astype(np.float64)) - ref).max() * 100,
        sin_exact_t=np.abs(np.sin(arg_exact_t.astype(np.float64)) - ref).max() * 100,
        mono=bool((d >= 0).all()),
    )


def _arg(ts: float, f: float):
    """2*M_PI*f*SampleTimePeriod(0) como o C-Script calcula com 'forcar float'."""
    return F(F(F(2 * math.pi) * F(f)) * F(ts))


def _freq_ppm(phase: float, f: float, n: int, ts: float) -> float:
    ideal = 2 * math.pi * f * n * ts
    dphi = (phase - ideal + math.pi) % (2 * math.pi) - math.pi
    return dphi / ideal * 1e6


def phase_accumulator(ts: float, f: float, seconds: float) -> tuple[float, float]:
    """Acumulador de fase do README (codigo abaixo), em float. Retorna (ppm, erro de amplitude %).
         Update: DiscState(0) += 2*M_PI*f*SampleTimePeriod(0);
                 if (DiscState(0) >= 2*M_PI) DiscState(0) -= 2*M_PI;"""
    inc, two_pi = _arg(ts, f), F(2 * math.pi)
    ph, wraps, n = F(0.0), 0, int(round(seconds / ts))
    for _ in range(n):
        ph = F(ph + inc)
        if ph >= two_pi:
            ph = F(ph - two_pi)
            wraps += 1
    return _freq_ppm(wraps * 2 * math.pi + float(ph), f, n, ts), 0.0     # sin() da a amplitude exata


def rotation_oscillator(ts: float, f: float, seconds: float) -> tuple[float, float]:
    """Oscilador por rotacao do README (mesmo principio do bloco Sine Wave gerado pelo PLECS
    Coder, ex.: F303RE.c da demo do TSP STM32), em float. Retorna (ppm, erro de amplitude %).
         Start : c_rot = cos(arg); s_rot = sin(arg); DiscState(0) = 0; DiscState(1) = 1;
         Update: k = 1.5 - 0.5*(x*x + y*y); x *= k; y *= k;   (corrige a amplitude)
                 x' = c_rot*x + s_rot*y;  y' = c_rot*y - s_rot*x"""
    a = float(_arg(ts, f))
    c, s_ = F(math.cos(a)), F(math.sin(a))
    x, y, n = F(0.0), F(1.0), int(round(seconds / ts))
    h15, h05 = F(1.5), F(0.5)
    amp = 0.0
    for _ in range(n):
        k = F(h15 - F(h05 * F(F(x * x) + F(y * y))))
        x, y = F(x * k), F(y * k)
        x, y = F(F(c * x) + F(s_ * y)), F(F(c * y) - F(s_ * x))
        amp = max(amp, abs(math.hypot(float(x), float(y)) - 1.0))
    return _freq_ppm(math.atan2(float(x), float(y)), f, n, ts), amp * 100


def main():
    ts = float(sys.argv[1]) if len(sys.argv) > 1 else 50e-6
    print(f"CurrentTime em float de 32 bits (como na placa). Janela de medida: {br(WIN, 0)} s.\n")

    print("1) Limites por Ts: calculo exato do gerador (aviso) x busca direta nesta simulacao")
    print("   Ts      | intervalo erra > 10 % apos  | tempo para apos")
    ok = True
    for t in sorted({20e-6, 50e-6, 100e-6, 1e-3, ts}):
        t_err, t_stop = current_time_limits(t)
        b_err, b_stop = first_interval_error(t), first_freeze(t)
        same = abs(t_err - b_err) < 1e-9 and abs(t_stop - b_stop) < 1.01 * t
        ok &= same
        print(f"   {br(t * 1e6, 0):>4} us | {fmt_age(t_err):>9} (busca {fmt_age(b_err):>9}) |"
              f" {fmt_age(t_stop):>8} (busca {fmt_age(b_stop):>8})  {'ok' if same else 'DIFERENTE'}")
    print(f"   calculo do gerador confere com a busca direta: {'sim' if ok else 'NAO'}")

    print(f"\n2) Efeito com Ts = {br(ts * 1e6, 0)} us (seno de {br(F_SIG, 0)} Hz; erros do seno em % do pico)")
    print("   idade    | erro do tempo | passo medido (us)  | passos parados | erro de x/dt | seno c/ CurrentTime |"
          " seno c/ tempo exato em float")
    t_err, t_stop = current_time_limits(ts)
    for age in sorted({1, 10, 60, t_err / 2, t_err, t_stop / 2, t_stop, 3600, 4 * 3600, 24 * 3600}):
        r = window(age, ts)
        derr = "divisao por 0" if r["zero"] > 0 else f"{br(r['derr'])} %"
        print(f"   {fmt_age(age):>8} | {br(r['terr'] * 1e6):>10} us | {br(r['dmin'] * 1e6):>7} a {br(r['dmax'] * 1e6):>7} |"
              f" {br(r['zero'], 0):>13} % | {derr:>12} | {br(r['sin_board']):>18} % | {br(r['sin_exact_t']):>8} %")
        if not r["mono"]:
            print("   ATENCAO: o tempo diminuiu nesta janela")

    print("\n3) Seno sem tempo absoluto: erro de frequencia (ppm) e de amplitude, float de 32 bits, 5 s simulados")
    print("   f (Hz) | Ts (us) | acumulador de fase | oscilador por rotacao (amplitude)")
    worst_acc = worst_rot = worst_amp = 0.0
    for f in (50.0, 60.0, 47.3):
        for t in (20e-6, 50e-6, 100e-6):
            pa, _ = phase_accumulator(t, f, 5.0)
            pr, am = rotation_oscillator(t, f, 5.0)
            worst_acc, worst_rot, worst_amp = max(worst_acc, abs(pa)), max(worst_rot, abs(pr)), max(worst_amp, am)
            print(f"   {br(f):>6} | {br(t * 1e6, 0):>7} | {br(pa, 2):>13} ppm | {br(pr, 3):>9} ppm (+-{br(am, 5)} %)")
    print(f"   pior caso: acumulador {br(worst_acc, 1)} ppm; rotacao {br(worst_rot, 3)} ppm, amplitude +-{br(worst_amp, 5)} %")

    s = np.arange(int(3600 / ts), int(3600 / ts) + 2_000_000, dtype=np.int64)
    mono = bool((np.diff(board_time(s, ts).astype(np.float64)) >= 0).all())
    print(f"\n4) O tempo nunca diminui ({len(s):,} passos a partir de 1 h): {'sim' if mono else 'NAO'}".replace(",", "."))


if __name__ == "__main__":
    main()
