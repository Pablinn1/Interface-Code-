# Multiplicador de tensão

A placa lê uma tensão no **A0**, multiplica por **`k`** e devolve o resultado no **D9**.
`k = 0,6` divide, `k = 2` dobra. A saída fica sempre entre 0 e `Vmax`.

## Arquivos
| Arquivo | Para que serve |
|---|---|
| `Multiplicador de Tensão.plecs` | modelo do PLECS (C-Script puro) |
| `Multiplicador de Tensão.json` | projeto do Coder Studio, pronto para gravar |

## Sinais e parâmetros
| Nome | O que é |
|---|---|
| `u0` | tensão lida no A0 (V) |
| `y0.0` | saída = `k` × entrada, vai para o D9 |
| `y0.1` | cópia da entrada, só no painel |
| `y0.2` | 1 = a saída bateu no limite, 0 = normal |
| `k` | fator (muda ao vivo no painel) |
| `Vmax` | maior tensão que a saída pode dar (3,3 V) |

## No PLECS
1. Abra o `.plecs` e simule.
2. O Scope deve mostrar três linhas: **1,32** (saída), **2,2** (entrada) e **0**.
3. Para testar outros valores, mude `k` e `Vin` em
   *Simulation → Simulation parameters → Initialization*.

Montando do zero, o C-Script usa: 1 entrada, 3 saídas, *Direct feedthrough* marcado,
*Sample time* `1e-4` e *Parameters* `k, Vmax`.

## Na placa (Nucleo-F401RE)
1. No Coder Studio: **Novo…** → *Multiplicador de tensão* (já está aberto, se você lê isto dentro do programa).
   Passo 3 → **Compilar e gravar na placa** → **Abrir o painel ao vivo** → **Conectar** → **Armar**.
2. Ligue três resistores de 1 kΩ em série entre **3V3** e **GND**:
   `3V3 ── 1k ── X ── 1k ── Y ── 1k ── GND`
   O ponto X fica em cerca de 2,2 V e o ponto Y em cerca de 1,1 V.
3. Encoste um fio do **A0** em cada ponto e meça o **D9** com o multímetro em V DC
   (ponta preta no GND).

| A0 em | D9 com k = 0,6 | D9 com k = 2 |
|---|---|---|
| GND | 0 V | 0 V |
| Y (1,1 V) | 0,66 V | 2,20 V |
| X (2,2 V) | 1,32 V | 3,3 V (no limite, `y0.2` = 1) |
| 3V3 | 1,98 V | 3,3 V (no limite, `y0.2` = 1) |

Os valores podem variar uns 0,05 V. O que precisa bater é a proporção: **D9 ÷ A0 = `k`**.

> **Cuidado:** o A0 aguenta no máximo 3,3 V. Não use o pino de 5 V.
