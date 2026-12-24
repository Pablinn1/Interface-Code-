"""Teste das variaveis do modelo do PLECS (p2m/plecs_vars.py). Uso: python docs/teste_variaveis.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from p2m.plecs_reader import CScript  # noqa: E402
from p2m.plecs_vars import evaluate, read_vars  # noqa: E402

env = read_vars("""% comentario
T = 40e-6;  N = 10  % pontos
Ts = T/N; fs = 1/T
p.L = 1e-3; p.C = 4.7e-6;
w0 = 1/sqrt(p.L*p.C); v = [1, T*2, -3]; e = 2^-3; q = -2^2;
a = 5; a = algo(3);
x = 1 + ...
    2;
""")
near = lambda a, b: abs(a - b) <= 1e-12 * max(1, abs(b))
ok = [near(env["Ts"], 4e-6), near(env["fs"], 25000), near(env["w0"], (4.7e-9) ** -0.5), env["v"] == [1, 8e-05, -3],
      env["e"] == 0.125, env["q"] == -4, "a" not in env, env["x"] == 3,
      evaluate("[0.5 1.5]") == [0.5, 1.5], evaluate("[a -b]", {"a": 1, "b": 2}) == [1, -2],
      evaluate("[a - b]", {"a": 1, "b": 2}) is None,
      evaluate("__import__('os')") is None, evaluate("9^9^9^9") is None, evaluate("1/0") is None,
      evaluate("nada", env) is None, evaluate("") is None,
      read_vars("if 1\n R = 3;\nend\nR = 2;") == {},
      near(CScript("x", {"Ts": "1/25e3"}, {}).sample_time, 40e-6), CScript("x", {"Ts": "T/3"}, {}).sample_time is None,
      CScript("x", {"Ts": "-1"}, {}).sample_time is None, near(CScript("x", {"Ts": "[1e-4 0]"}, {}).sample_time, 1e-4),
      near(CScript("x", {"Ts": "T"}, {}, env).sample_time, 40e-6)]
print(f"{sum(map(bool, ok))} de {len(ok)} certos")
sys.exit(0 if all(ok) else 1)
