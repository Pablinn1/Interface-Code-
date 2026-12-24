# Buck chaveado, desenhado no PLECS, em malha fechada

O buck é **desenhado com componentes** no PLECS (fonte, módulo de potência, L, C, carga) e roda na
placa com o chaveamento: a ondulação da corrente e da tensão aparece no osciloscópio do painel. O
controle PI é um C-Script. Tudo roda na Nucleo, sem circuito externo.

**Só funciona no Coder Studio Lab** (o oficial ainda não calcula vários pontos por período).

**Buck:** 30 V → 15 V, 25 kHz, L 1 mH, C 4,7 µF, carga de 5 Ω, mais uma carga extra de 1 A que entra e
sai a cada 5 ms.

## A ideia
O período do PWM (40 µs) é dividido em **10 fatias** de 4 µs. O circuito é calculado uma vez em cada
fatia; o controle, uma vez por período. O bloco **PWM em fatias** diz ao circuito quanto de cada fatia
a chave ficou ligada (0 a 1). Assim o duty não fica preso a degraus de 1/10.

## Rodar na placa
1. No Coder Studio Lab: **Novo…** → *Buck chaveado, desenhado com componentes*. Se você está lendo isto dentro do
   programa, ele já está aberto.
2. Passo 3 → **Compilar e gravar na placa** → **Abrir o painel ao vivo** → **Conectar** → **Armar**.
3. No osciloscópio do painel escolha:
   - *Janela de tempo*: a primeira, **dentro do período** (amostra a cada 4 µs);
   - *Gatilho*: `CTRL.y1.0` (a carga extra), *Nível*: 0,5, *Borda*: subida;
   - clique em **Iniciar**.
4. O que aparece: `PLANTA.vo` cai de 15 V para perto de 11 V quando a carga entra, passa um pouco de 16 V
   e volta a 15 V. `PLANTA.iL` sobe de 3 A para 4 A. As ondinhas são o chaveamento.
5. **Multímetro** (V DC) entre **D9** e GND: `vo` dividido por 10. Com `Degrau` = 0: **1,5 V**.
6. **Conferir com a simulação:** com a captura na tela, role até *Comparar com o PLECS* e clique em **Simular no PLECS
   e comparar**. A diferença deve ficar abaixo de 0,0001 A e 0,0001 V (o PLECS precisa do XML-RPC ligado, veja o
   README principal).

## Parâmetros (mudam ao vivo)
| Nome | O que é |
|---|---|
| `Malha` | 1 = fechada (PI), 0 = aberta (usa `Duty`) |
| `Vref` | tensão desejada (V) |
| `Duty` | duty da malha aberta (0 a 1) |
| `Kp`, `Ki` | ganhos do PI |
| `Iextra` | carga extra (A) |
| `Degrau` | 1 = a carga extra entra e sai a cada 5 ms, 0 = fica ligada direto |

## Configurar o programa do zero
O `Buck_desenhado.json` já vem configurado. Para um modelo novo, a configuração é esta (os nomes são os
deste exemplo; troque pelos do seu modelo). Antes, gere o código do circuito no PLECS (seção seguinte).

**Passo 1, Blocos de código**
1. Clique em **Novo**.
2. Em *C-Script de um modelo*: **Procurar…** → escolha o `.plecs` → **Adicionar** ao lado de `CTRL`.
3. Em *Código do PLECS Coder*: **Procurar…** → escolha a pasta `Buck_desenhado_codegen`. O bloco `PLANTA`
   entra sozinho.
4. Confira os dois cartões: `CTRL` com 40 µs e `PLANTA` com 4 µs. Clique em **Próximo: ligações →**.

**Passo 2, Placa e ligações**
1. *Placa*: a sua. *Período da tarefa*: deixe vazio, o programa usa o do controle (40 µs).
2. *Entradas dos blocos*: em cada linha, *Função* = **Saída de outro bloco** e a origem abaixo.

   | Entrada | Origem | O que é |
   |---|---|---|
   | `CTRL` `u0.0` | `PLANTA.vo` | tensão medida |
   | `CTRL` `u1.0` | `PLANTA.iL` | corrente medida |
   | `PLANTA` `d` | `CTRL.y0.0` | duty |
   | `PLANTA` `i_extra` | `CTRL.y1.0` | carga extra |

   `u0`, `u1`... são as entradas do C-Script e `y0`, `y1`... as saídas, na ordem de cima para baixo no PLECS.
3. *Saídas dos blocos*: na linha `vo`, *Função* = **Tensão média (PWM + RC)**, *Pino* = **D9**,
   *Valor p/ 100 %* = 33 (33 V viram 3,3 V no pino). As outras ficam em **Não usar**: aparecem no painel.
4. A faixa verde deve dizer **Tudo certo** e "PLANTA é calculado 10 vezes em cada período". O aviso de
   laço entre blocos é normal em malha fechada.
5. **Salvar como…**, na mesma pasta do `.plecs`.

**Passos 3 e 4**: gravar e usar o painel, como em *Rodar na placa*.

## Usar com o seu conversor
1. Copie a pasta e abra o `.plecs`. Dê dois cliques em **PLANTA** para ver o circuito.
2. Troque os valores (Vin, L, C, R) ou desenhe outro conversor, com estas regras:
   - use um **módulo de potência** da biblioteca com *Configuration* = **Sub-cycle average**;
   - o sinal de cada chave passa por um bloco **PWM em fatias** (copie e cole; ele só pede `T` e `N`);
   - fontes controladas: *Discretization behavior* = **Zero-order hold**;
   - medidas que você quer ver ou controlar saem por *Signal Outport*.
3. Período e fatias ficam em *Simulation → Simulation parameters → Initialization*: `T` e `N`.
4. Simule. O modelo compara o seu desenho com o buck de MOSFET e diodo de cima (mude os dois).
5. Menu *Coder* → *Coder options*, escolha **PLANTA** e clique em **Build** (o modelo já vem com Target
   **Generic**, float e passo `T/N`). Isso atualiza a pasta `Buck_desenhado_codegen`.
   **Refaça o Build sempre que mudar o circuito, `T` ou `N`**, ou clique em **Atualizar do PLECS** no Lab.
6. No Lab, abra o `.json`, confira "Pontos por período" no passo 3 e grave. Se o projeto já estava aberto,
   clique em cada bloco no passo 1 e em **Ler de novo**. Se mudou o nome ou o número de portas, refaça as
   ligações no passo 2.

## Quantas fatias usar (medido na Nucleo, 25 kHz, com o PI)
| `N` | Ocupação do período | Captura "dentro do período" |
|---|---|---|
| 5 | 49 % | sim |
| **10** | **78 %** (93 % capturando) | sim |
| 12 | 89 % | não cabe: o painel avisa e volta à normal |

Cada ponto deste buck custa 2,3 µs. Circuito maior custa mais. Se aparecer **estouro de tempo**, a placa
desliga as saídas sozinha: diminua `N` ou a frequência.

## O quanto dá para confiar
- **Placa × PLECS:** mesmo desenho, ponto a ponto, num degrau de carga: diferença menor que 0,0001 A e 0,0001 V.
- **Desenho × MOSFET e diodo** (simulação), com 5 Ω: no máximo 0,03 A (na partida) e 0,01 V.
- **Carga leve** (a corrente chega a zero dentro do período) é o ponto fraco. Erro da tensão média:

| Carga | `N` = 5 | `N` = 10 | `N` = 20 |
|---|---|---|---|
| 100 Ω | 0,1 V | 0,1 V | 0,01 V |
| 1 kΩ | 4,7 V | 0,9 V | 0,9 V |

- Testado com o módulo *Chopper* (buck). Outros módulos seguem a mesma receita, mas ainda não foram
  medidos na placa: compare antes com o circuito de chaves na simulação.
- A Nucleo **simula** o conversor. Para comandar um buck real, o PWM sai por um pino e as medidas
  entram pelo ADC: é outro projeto, com proteções próprias.
