# Buck com PI (controle e planta na placa)

Um PI em C-Script (**CTRL**) controla um buck médio de 12 V → 5 V (**PLANTA**).
A planta é gerada pelo PLECS Coder a partir do circuito. Os dois rodam juntos na placa, a cada
50 µs, sem circuito externo (HIL). O **D7** mostra a tensão de saída do buck dividida por 2.

## Arquivos
| Arquivo | Para que serve |
|---|---|
| `Bancada3_PI_Buck.plecs` | modelo: C-Script CTRL + subsistema PLANTA |
| `Bancada3_PI_Buck_codegen/` | código da PLANTA gerado pelo PLECS Coder |
| `Bancada3_PI_Buck.json` | projeto do Coder Studio, pronto para gravar |

**Planta:** Vin 12 V, L 220 µH (0,1 Ω), C 220 µF (0,05 Ω), carga fixa 5 Ω.

## Parâmetros (mudam ao vivo no painel)
| Nome | O que é |
|---|---|
| `Vref` | tensão desejada (V), usada no modo 0 |
| `Kp`, `Ki` | ganhos do PI (0,01 e 40) |
| `carga` | carga extra em A, usada no modo 0 |
| `aw` | 1 = anti-windup ligado, 0 = desligado |
| `modo` | 0 = manual (usa `Vref` e `carga`) |
| | 1 = degraus, repete a cada 100 ms: 5 V → +1 A de carga → tira a carga → 3,3 V |
| | 2 = saturação: pede 15 V por 25 ms (impossível com 12 V), depois volta para 5 V |

**Saídas do CTRL:** `y0` duty · `y1` carga extra · `y2` referência · `y3` posição no ciclo (0 a 1).

## No PLECS
Abra o `.plecs` e simule. Para mudar o modo ou os ganhos, use
*Simulation → Simulation parameters → Initialization*.

Mudou a planta? Gere o código de novo: subsistema **PLANTA** → *Coder options* →
Target **Generic** → **Build**. A pasta `Bancada3_PI_Buck_codegen` é atualizada.

## Na placa (Nucleo-F401RE)
1. No Coder Studio: **Novo…** → *Buck com controle PI* (já está aberto, se você lê isto dentro do programa).
   Passo 3 → **Compilar e gravar na placa** → **Abrir o painel ao vivo** → **Conectar** → **Armar**.
2. **Multímetro:** coloque `modo` = 0 e meça o **D7** em V DC (ponta preta no GND).
   - `Vref` 5 → D7 ≈ **2,5 V**
   - `Vref` 3,3 → D7 ≈ **1,65 V**
3. **Osciloscópio do painel**, `modo` = 1: veja `PLANTA.vo` com gatilho em `CTRL.y3.0`,
   borda de descida, nível 0,5, janela de cerca de 100 ms. Aparecem os quatro degraus.
4. **Anti-windup**, `modo` = 2: compare `aw` = 1 com `aw` = 0. Sem anti-windup, a volta
   para 5 V atrasa, porque o integrador acumulou erro durante a saturação.
5. **Conferir com a simulação:** com `modo` = 1 e a captura do item 3 na tela, role até *Comparar com o PLECS* e
   clique em **Simular no PLECS e comparar** (só no Lab; veja o README principal).

O D7 vai de 0 a 3,3 V, que equivale a 0 a 6,6 V no buck. Acima disso ele fica parado em 3,3 V.
