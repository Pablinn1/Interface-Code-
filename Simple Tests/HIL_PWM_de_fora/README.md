# HIL com PWM de fora

A Nucleo se passa por um **buck de 24 V** e recebe o PWM por um **fio**, como receberia de outra placa.
Para testar com uma placa só, o controlador roda nela também: o duty sai em PWM no **D7** e volta medido no
**A0**. O controle não sabe se do outro lado do fio há um buck ou uma conta.

**Só funciona no Coder Studio Lab.**

**Buck (modelo médio):** 24 V, L 1 mH, C 100 µF, carga de 12 Ω, 25 kHz.

## Rodar na placa
1. **Com a placa desligada do USB, ligue um fio do D7 ao A0.** Mais nada.
2. No Coder Studio Lab: **Novo…** → *Buck que recebe o PWM por um fio*. Se você está lendo isto dentro do programa,
   ele já está aberto.
3. Passo 3 → **Compilar e gravar na placa** → **Abrir o painel ao vivo** → **Conectar** → **Armar**.
4. No osciloscópio do painel: *Gatilho* `CTRL.y1.0`, *Nível* 11,9, *Borda* descida, **Iniciar**.
5. O que aparece: `PLANTA.vo` desce de 12 V para 8 V em rampa e volta, a cada 20 ms. `PLANTA.d` (o duty medido
   no A0) repete `CTRL.y0.0` (o calculado) dois períodos depois.
   Conferido na placa: até 0,008 V de diferença para o PLECS nos degraus.
6. **Tire o fio com a placa armada:** `PLANTA.d` cai para 0, porque o pino solto lê 0 %. A tensão balança em torno
   de 0 por uns 10 ms e some. Ela chega a ficar negativa porque o modelo médio não tem diodo; num buck com diodo isso
   não acontece. **Recoloque o fio:** a tensão volta sozinha, passa de 12 V (13,6 V no teste) e assenta em uns 7 ms.
7. **Conferir com a simulação:** com o fio no lugar e uma captura nova na tela, role até *Comparar com o PLECS* e
   clique em **Simular no PLECS e comparar** (o PLECS precisa do XML-RPC ligado, veja o README principal).

## Parâmetros (mudam ao vivo)
| Nome | O que é |
|---|---|
| `Malha` | 1 = fechada, 0 = duty fixo (usa `Duty`) |
| `Vref1`, `Vref2` | as duas tensões pedidas (V) |
| `Degrau` | 1 = troca entre elas a cada 20 ms, 0 = fica na `Vref1` |
| `Duty` | duty da malha aberta (0 a 1) |
| `Kp`, `Ki`, `Kr` | ganhos: proporcional, integral e amortecimento pela corrente |

## Usar com outro controlador
O bloco `CTRL` sai e o PWM vem da outra placa:
1. Ligue o **GND** das duas placas e o PWM delas no **A0**. O sinal tem de ser de **0 a 3,3 V**.
2. No passo 1 do Lab, remova o bloco `CTRL`. A entrada `PLANTA.d` continua em **PWM de fora**, pino A0.
3. Devolva a tensão ao controlador pelo **D9**: `vo` sai em PWM, com 33 V = 100 %. Ponha um filtro RC
   (ex.: 1 kΩ + 100 nF) e leia no ADC dele. O filtro atrasa: conte com isso no controle.
4. Passo 2 → *Opções avançadas* → **Ligar as saídas sozinha ao energizar**, se quiser usar sem o painel.
