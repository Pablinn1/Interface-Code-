# Coder Studio

![Coder Studio](docs/logo_banner.svg)

> **Dois ramos:** `main` é a versão oficial. `lab` é a cópia onde cada novidade é testada antes de entrar na oficial; ela
> mostra a etiqueta **LAB** e usa configurações e pastas próprias (`p2m/edition.py`).

Por **Yan Pablo**. (Antes chamado Coder_Gen. Pasta e linha de comando: `plecs2mcu`.)

Leva para um microcontrolador STM32, sem STM32CubeIDE e sem o TSP da Plexim:

- blocos **C-Script** lidos direto do `.plecs`;
- código do **PLECS Coder** (target *Generic*): funções de transferência, espaço
  de estados, PI/PID, circuitos discretizados, modelo médio da planta (HIL)...;
- **os dois juntos**, ligados entre si (ex.: planta em Coder + controle em C-Script).

O motor gera o firmware (E/S + tarefa de tempo real), compila e grava a placa.

Fase atual: motor validado + **interface gráfica**. Placas: **Nucleo-F401RE** e
**Blue Pill (STM32F103C8)** – gravação e painel pelo ST-LINK V2 (paralelo)
testados na placa. O controle já foi testado em malha fechada com o conversor simulado (HIL); com um conversor
real, ainda não.
Testado na placa: Coder + C-Script juntos, um buck médio em malha fechada
(PI discreto + função de transferência discreta) gerado pelo Coder, e frequência, fase e duty do PWM
vindos do código.

Ao carregar um bloco Coder, a interface avisa se alguma entrada de bloco ficou
sem fio no modelo do PLECS (o Coder usa 0 no lugar dela, e a saída fica parada).

**Exemplos prontos:** botão **Novo…**. O programa abre uma cópia sua do exemplo, já ligada, em
`Documentos\plecs2mcu` (na Lab, `Documentos\plecs2mcu Lab`), com o guia ao lado. Os originais ficam em [Simple Tests](Simple%20Tests/): cada um tem
modelo, projeto e um README curto com o teste na placa.

**Guia:** todo projeto com um `README.md` na mesma pasta ganha o botão **Guia** no alto da tela. Vale para os seus
também: escreva o passo a passo do seu projeto e ele aparece ao lado.

## Interface

**Outro computador:** siga o [INSTALACAO.md](INSTALACAO.md) (Python, compilador, OpenOCD,
driver do ST-LINK) e confira com `python plecs2mcu.py verificar`.

Dê dois cliques em **`Abrir plecs2mcu.bat`** (ou `python interface.py`). Abre uma
janela com três passos:

1. **Blocos de código** – adicione um ou mais blocos: *C-Script de um modelo*
   (escolha o `.plecs`; a tela lista os C-Scripts, mostra o código e pede os
   parâmetros que vêm do workspace) e/ou *PLECS Coder* (escolha a pasta
   `*_codegen`). Cada bloco tem um nome.
2. **Placa e ligações** – para cada entrada de bloco escolha um pino (analógico ou
   digital) ou a **saída de outro bloco**; para cada saída, um pino (PWM, tensão
   média, digital) ou nenhum (fica só no painel). A tela mostra a ordem de
   execução; conflitos e períodos impossíveis aparecem na hora.
3. **Gravar** – compila e grava; erros apontam o bloco (C-Script: seção e linha).
4. **Painel ao vivo** – conecta na porta COM do ST-LINK e mostra tempo de cálculo,
   ocupação, estouros e os valores dos sinais. Tem um **osciloscópio**: a placa
   grava até 500 amostras dos sinais dos blocos (até 8 sinais), com gatilho,
   pré-disparo e janela de 50 µs·500 até 50 s (*Uma captura* espera o gatilho; *Contínuo*
   captura mesmo sem ele e avisa). O nível do gatilho vai sozinho para o meio do sinal
   escolhido até você digitar um, e a tela diz se ele está fora do sinal; a tela mostra o gráfico, média,
   mínimo, máximo, pico a pico e RMS, e exporta CSV. Ao gravar outro programa, a captura
   anterior é descartada (nunca sai com os nomes novos). Se o cabo USB soltar, o painel avisa e
   reconecta sozinho quando a placa voltar, sempre desarmada. Entrada que recebe a saída de outro
   bloco não aparece: veja a saída de origem (num laço, a entrada está um passo atrás). A porta "Simulador" testa a
   tela sem placa (imita os sinais do projeto aberto).
   **Parâmetros ao vivo**: muda valores com a placa rodando, sem recompilar
   (ex.: Vref, Kp). Valem os `Parameters` dos C-Scripts e, no Coder, os
   parâmetros que não foram embutidos no código (no PLECS, deixe o parâmetro
   ajustável / sem *inline*; ex.: o valor de um bloco Constant). O valor fica na
   RAM: ao resetar a placa volta o valor gravado. Os campos de número aceitam vírgula ou
   ponto (`0,5` ou `0.5`); texto que não é número é recusado. Parâmetro que o código só usa na
   partida (Start do C-Script, `initialize` do Coder) não muda ao vivo.

### Como gerar o código do PLECS Coder

1. No PLECS, coloque o que vai para a placa dentro de um **subsistema** e use
   *Signal Inport/Outport* nas bordas (não use blocos de hardware do TSP).
2. Subsystem → *Execution settings*: marque *Enable code generation*, período
   discreto igual ao período da tarefa.
3. *Coder options* → Target **Generic** → *Build*. Sai uma pasta `<modelo>_codegen`;
   é essa pasta que entra no passo 1.

- **Dois subsistemas no mesmo modelo** (ex.: `CTRL` e `PLANTA`): o PLECS põe o código dos dois
  na mesma pasta. A tela lista os subsistemas da pasta e cada um entra como um bloco.
- **C-Script dentro do subsistema:** pode. O PLECS gera o resto em `float`, mas deixa o `double`
  que você escreveu no C-Script, e cada conta em `double` é feita em software. Com a opção
  *Trocar double por float* (padrão), o programa troca também esse código. `SetErrorMessage`
  dele para a placa, com a mensagem no painel.
- `CurrentTime` nesse C-Script: o próprio PLECS recusa gerar o código (opção de tempo absoluto
  do Coder).
- **Blocos contínuos** (*State Space*, *Transfer Function*, *Integrator*): o Coder os calcula pela regra
  de Euler (`x += período × derivada`), que erra se o período não for bem menor que a dinâmica do
  circuito. Prefira as versões discretas; no *Discrete State Space*, com as matrizes discretizadas na
  *Initialization* (`expm`). Medido na Nucleo, buck médio 30 V → 15 V com PI a 40 µs, contra o PLECS:
  contínuo, até 4,5 V de erro; discreto, menos de 0,0001 V. Circuito feito de componentes não usa essa
  regra (veja abaixo).

#### Código em dia com o modelo

O PLECS só refaz o código no *Build*. Se você mudar o circuito e esquecer, o programa avisa: o bloco ganha a
etiqueta **código antigo?** e, ao gravar, ele pergunta antes. **Atualizar do PLECS** (passos 1 e 3) faz o *Build*
e lê o código novo. Precisa do PLECS aberto com o XML-RPC ligado (*File → PLECS Preferences*, porta 1080).

- O aviso olha o que decide aquele código: o desenho do subsistema, as variáveis da *Initialization* que ele usa e
  os ajustes do Coder. Mudar o C-Script do controle ou arrastar um bloco não dispara nada.
- O *Build* usa o modelo como está na tela do PLECS, mesmo sem salvar. Só roda com o target **Generic**: com o de uma
  placa, o PLECS compilaria e gravaria por conta própria.
- Se o modelo foi salvo logo depois do *Build* (até 30 s), aparece só uma observação: não dá para saber se algo mudou.
- **C-Script:** a placa recebe o que está no arquivo. Com o PLECS aberto, o programa avisa se há mudanças não salvas e,
  quando você salva, lê de novo sozinho.

Medido na Nucleo, buck desenhado com o indutor trocado de 1 para 2 mH: com o código velho, 4 V de diferença para o
PLECS; depois de atualizar, 0,00005 V.

#### Planta feita de componentes (HIL)

O circuito pode ser montado com componentes (fonte, R, L, C, medidores) em vez de funções de
transferência. Conferido com um buck médio de 12 V para 5 V:

- Entradas do subsistema comandam **fontes controladas** (ex.: duty × Vin numa fonte de tensão);
  as saídas vêm de voltímetros e amperímetros.
- Nas fontes controladas, escolha *Discretization behavior* = **Zero-order hold**. O padrão do
  PLECS, *First-order hold*, interpola entre dois passos, mas o duty fica parado durante o
  período. Na conta do buck da Bancada 3 (Ts 50 µs), comparada com a simulação de passo variável
  do PLECS, o erro nos degraus foi de 110 a 190 mV com *First-order* e menos de 0,1 mV com
  *Zero-order*.
- **Medido na placa** (Nucleo): PI em C-Script e essa planta, juntos, contra a simulação de passo
  variável do PLECS, amostra por amostra. Maior diferença em `vo`: 0,003 mV nos degraus de
  referência e de carga, 0,006 mV na saturação com anti-windup e 0,07 mV sem ele (3 capturas de
  341 amostras). É a precisão do float de 32 bits.
  Controle e planta juntos levam 8,3 µs por passo (máx. 8,7 µs), 25 % do período de 50 µs.
- Controle em um bloco e planta em outro formam um laço: o primeiro da lista usa o valor do passo
  anterior do segundo. Para a simulação do PLECS ficar igual à placa, ponha um *Delay* de 1 passo
  na medida que vai para o controle.

#### Circuito chaveado (vários pontos por período)

Para ver o chaveamento, o circuito precisa ser calculado várias vezes em cada período do PWM. Exemplo
pronto, com o bloco **PWM em fatias** para copiar: [Buck_desenhado](Simple%20Tests/Buck_desenhado/).

- **Passo do Coder = período ÷ N** (N inteiro, até 100). O programa percebe sozinho e roda o circuito N
  vezes por período; o controle roda uma vez. Sem `periodo` no projeto, vale o do bloco mais lento.
- As entradas do circuito ficam paradas durante o período. O controle, os pinos e o painel recebem as
  saídas do **primeiro ponto** (início do período), como um ADC sincronizado leria. No PLECS isso é um
  *Delay* de um período na medida.
- **Código enxugado.** O PLECS escreve o circuito com tabelas que servem para qualquer tamanho, e procurar
  nelas custa mais que as contas. O programa lê as tabelas no PC e grava na placa só as contas, na
  mesma ordem: o resultado é o mesmo, bit por bit (`docs/teste_enxuga.py`). O que não bater com o formato
  conhecido fica como o PLECS escreveu. Para desligar: `"enxugar_coder": false`.
- **Osciloscópio dentro do período**: a primeira opção da *Janela de tempo* mostra todos os pontos. A cada
  período a placa confere se sobra tempo; se não sobrar, cancela a captura (o controle não para) e avisa.
- **Medido na Nucleo** (buck de 25 kHz com PI, 5 pontos): 51 µs de cálculo com o código original, que não
  cabe no período de 40 µs, e 15 µs com o enxugado. Com 10 pontos: 27 µs e 78 % de ocupação. Contra a
  simulação do mesmo modelo no PLECS, em degraus de carga de 1 A (duas capturas de 409 pontos): diferença
  menor que 0,0001 A e 0,0001 V.
- **Limite:** com carga leve (corrente chegando a zero dentro do período) a tensão média erra: 0,1 V em
  100 Ω e 0,9 V em 1 kΩ com 10 pontos.

O projeto é salvo no mesmo `.json` usado pela linha de comando. A janela é uma
página servida só para o próprio computador (127.0.0.1, com chave de acesso).
Pode minimizar ou cobrir a janela à vontade: o programa continua segurando a placa enquanto
ela existir. Ao fechá-la, a placa armada pelo painel desarma em uns 5 s e o programa encerra
em uns 25 s. Se o programa cair, uma faixa vermelha avisa na tela.

### Comparar a placa com o PLECS

No painel, abaixo do osciloscópio, a seção **Comparar com o PLECS** desenha a curva da simulação por cima da
captura e mostra a maior diferença de cada sinal.

1. No modelo do PLECS, ligue num **Scope** os sinais que quer comparar. Para isto funcionar sozinho, ligue
   uma vez no PLECS: *File → PLECS Preferences → XML-RPC interface*, porta 1080.
2. Com a placa armada, faça uma captura no osciloscópio. Um gatilho num degrau ajuda a achar o instante.
3. Escolha o modelo e o Scope e clique em **Simular no PLECS e comparar**. A linha fina é a placa; a faixa
   clara da mesma cor é o PLECS.
4. Confira a coluna *Curva do PLECS*: o programa liga os sinais pelo nome do bloco (a 3ª saída de `CTRL` é
   `CTRL:3` no PLECS e `CTRL.y2` na placa) e, no circuito desenhado, pela semelhança. Dá para trocar.
5. **Salvar figura** gera a imagem com a legenda e as diferenças; **Salvar dados** gera o CSV com as duas curvas.

Com *Simular com os valores que estão na placa agora* marcado, um `Kp` mudado no painel vale também na
simulação (só parâmetros de C-Script que sejam variáveis da *Initialization*). O modelo aberto no PLECS é usado
como está na tela, mesmo sem salvar, e não é alterado.

Sem o XML-RPC, exporte o Scope para CSV no PLECS e use **Abrir curva**. Serve também uma captura salva pelo
painel, para comparar a placa com ela mesma em outro dia.

**O que a comparação não vê:** o instante zero da placa não tem relação com o da simulação, então o programa
desliza a captura, de período em período (de ponto em ponto, se ela for dentro do período), até onde a
diferença é menor. Um atraso igual em todos os sinais não aparece; um sinal atrasado em relação aos outros, sim.
Os botões *1 período* (ou *1 ponto*) mostram quanto a diferença cresce fora do lugar.

Se o PLECS estiver com uma janela aberta esperando resposta (recuperar um modelo, salvar), ele não simula: depois de
8 s a tela avisa e oferece **Desistir**.

**Medido na Nucleo** (24/12, 25 kHz), maior diferença na tensão: buck chaveado em C-Script 0,00003 V, também depois de
mudar o `Kp` no painel; buck desenhado 0,000016 V, dentro do período (10 pontos) e na partida.

### Relatório do teste

Com uma captura na tela, **Salvar relatório** (no fim do painel) cria a pasta
`relatorios\<data> <título>`, ao lado do projeto, com tudo para mostrar e para repetir o teste:

| Arquivo | O que tem |
|---|---|
| `relatorio.pdf` | maior diferença para o PLECS, gráfico, tabela por sinal, condições (placa, período, ocupação), ligações, parâmetros na hora da captura e o código dos C-Scripts |
| `relatorio.html` | o mesmo, para o navegador |
| `grafico.png` | a figura, com legenda |
| `dados.csv` | as amostras da placa e as da simulação |
| `projeto/` | cópia do projeto, dos modelos do PLECS e do código gerado |

Faça a comparação com o PLECS antes, para ela entrar no relatório; sem ela, saem só as medidas da placa. Os
parâmetros mudados pelo painel aparecem em negrito. O PDF é feito pelo Edge, que já vem no Windows; sem ele, abra o
`.html` e use *Imprimir*. Um relatório feito com o simulador avisa isso no alto da página.

## Placas

| Placa | Núcleo | Gravação | Painel ao vivo |
|---|---|---|---|
| Nucleo-F401RE (`nucleo_f401re`) | Cortex-M4 84 MHz, com FPU | ST-LINK da própria placa (USB) | porta COM do ST-LINK |
| Blue Pill (`bluepill_f103c8`) | Cortex-M3 72 MHz, **sem FPU** | ST-LINK V2 avulso nos pinos SWD | pelo próprio ST-LINK (SWD), ou adaptador USB-serial no A9/A10 (se não usados no projeto) |

### Blue Pill (STM32F103C8)

- **Gravar:** ST-LINK V2 (o "pendrive") nos 4 pinos da ponta da placa:
  3.3V, GND, DIO (SWDIO) e CLK (SWCLK). Os jumpers BOOT0 e BOOT1 ficam em 0:
  com BOOT0 em 1 a gravação dá certo, mas a placa liga no carregador da ST e o
  programa não roda (o passo 3 avisa).
- **Painel ao vivo:** escolha **"ST-LINK pelo cabo de gravação (SWD)"** no passo 4.
  As medidas, o osciloscópio e os comandos passam pelos mesmos 4 fios, sem porta
  COM (veja "Painel pelo ST-LINK" abaixo). Outra opção: adaptador USB-serial de
  3,3 V (CH340, CP2102, FT232), RX do adaptador no **A9**, TX no **A10**, GND com
  GND, e a porta COM dele no passo 4.
- **Pinos:** pelos nomes impressos na placa (`A0`, `B12`, `C13`...). Analógicos:
  A0–A7, B0, B1. PWM: A8, A9, A10 (TIM1), A6, A7, B0, B1 (TIM3), B6–B9 (TIM4).
  PWM complementar: A8+B13, A9+B14, A10+B15; break: B12. A0–A3 são do TIM2, que
  marca o tempo da tarefa, então não fazem PWM. A9/A10 são da serial: usá-los no
  projeto desliga a serial, e o painel passa a ir só pelo ST-LINK. Reservados:
  A11/A12 (USB da placa), A13/A14 (gravação). O LED é o C13.
- **Sem FPU:** o código do PLECS é em `float`, e sem FPU cada conta é feita em
  software, bem mais devagar que na F401. Funciona bem com controle e planta média
  a 50–100 µs. Confira o **tempo de cálculo** no painel e aumente o período se
  estourar. Medido na placa: um buck HIL gerado pelo Coder leva ~17 µs por passo,
  então com Ts = 20 µs estoura (a placa para por segurança ao armar).
- O clock vem do cristal de 8 MHz da placa (72 MHz). Se o cristal não partir, o
  LED pisca muito rápido e nada mais roda.
- Placas com chip clone (CKS32, CS32, APM32) são aceitas na gravação: o ID do chip
  não é conferido.

## Linha de comando

```powershell
python plecs2mcu.py listar   C:\caminho\modelo.plecs        # mostra os C-Scripts
python plecs2mcu.py listar   C:\caminho\modelo_codegen      # mostra as portas do Coder
python plecs2mcu.py compilar exemplos\dobra_tensao_f401.json  # gera e compila
python plecs2mcu.py gravar   exemplos\dobra_tensao_f401.json  # gera, compila e grava
python plecs2mcu.py verificar                                # confere as ferramentas
```

Ferramentas (detectadas sozinhas; ordem e configuração no [INSTALACAO.md](INSTALACAO.md)):
- compilador `arm-none-eabi-gcc`: TSP STM32 do PLECS, PATH, Arm GNU Toolchain ou STM32CubeIDE;
- OpenOCD (gravação e painel pelo ST-LINK): TSP STM32 do PLECS, PATH ou xPack OpenOCD;
- CMSIS da ST: vem junto, em `cmsis/` (cópia mínima, Apache-2.0); placa nova com outro chip
  usa o pacote `STM32Cube_FW_xx` em `%USERPROFILE%\STM32Cube\Repository`.

Outros caminhos: `"ferramentas"` no projeto ou em `%USERPROFILE%\.plecs2mcu\interface.json`
(`gcc_bin`, `openocd_dir`, `cube_f4`, `cube_f1`).

## Arquivo de projeto

```json
{
  "placa": "nucleo_f401re",
  "blocos": [
    {"nome": "BUCK", "tipo": "coder", "pasta": "C:/.../BUCK_MATEMATICO_codegen"},
    {"nome": "C-Script", "tipo": "cscript", "modelo": "C:/.../Testes.plecs",
     "cscript": "F303/C-Script"}
  ],
  "entradas": [
    {"sinal": "BUCK.Entrada", "funcao": "analogica", "pino": "A0", "escala": 1.0, "offset": 0.0},
    {"sinal": "C-Script.u0", "funcao": "bloco", "origem": "BUCK.Saída"}
  ],
  "saidas": [
    {"sinal": "C-Script.y0", "funcao": "analogica", "pino": "D7", "faixa": [0, 3.3], "freq_pwm": 20000}
  ]
}
```

Todos os blocos rodam na mesma tarefa, na ordem das ligações (quem fornece
primeiro). Se houver laço entre blocos, a ligação que fecha o laço usa o valor
do passo anterior (a tela avisa). O código do Coder precisa ter o mesmo período
da tarefa, ou um que caiba nele um número inteiro de vezes (veja "Circuito chaveado"). Projetos antigos de um C-Script só (`"modelo"`/`"cscript"` na raiz,
`"sinal": 0`) continuam abrindo.

| Campo | Significado |
|---|---|
| `blocos` | lista de blocos: `tipo` `cscript` (`modelo` + `cscript` + `parametros`) ou `coder` (`pasta` do `*_codegen`; `subsistema` se a pasta tiver mais de um) |
| `sinal` | `bloco.porta` (nome da porta do Coder; no C-Script `u0`/`y0`, ou `u<terminal>.<índice>` com várias entradas ou vetores) |
| entrada `bloco` | recebe a saída `origem` de outro bloco no mesmo período (sem pino) |
| entrada `analogica` | ADC; o C-Script recebe `tensão_no_pino × escala + offset` (unidades reais); `limite` `[mín, máx]` (unidades reais, `null` = sem) para tudo se sair da faixa com a placa armada |
| entrada `digital` | 0/1; opções `invertido`, `resistor` (`pull-up`/`pull-down`). Botão azul da Nucleo: `PC13` (aí ele deixa de desarmar a placa) |
| entrada `pwm` | mede um PWM de fora com um timer: `medir` `duty` (0 a 1, padrão) ou `frequencia` (Hz); `freq_min` (Hz, padrão 2000), `freq_varia`, `invertido`, `resistor` (veja "PWM de fora") |
| saída `analogica` | tensão média por PWM + filtro RC; `faixa` = valores que viram 0 % e 100 % |
| saída `pwm` | duty direto (faixa padrão 0..1), `portadora` `triangular` (padrão) ou `dente` |
| saída `pwm_complementar` | braço de duas chaves no TIM1: `pino` (CHx, chave de cima) + `pino_n` (CHxN, chave de baixo) + `tempo_morto` (s, obrigatório); `faixa`, `freq_pwm`, `portadora` e `sincronizar` como no `pwm` (veja abaixo) |
| saída `pwm_fase` | onda de 50 % cujo sinal é a **fase em graus** em relação às outras saídas `pwm_fase` do mesmo timer; no TIM1 aceita `pino_n` + `tempo_morto` (veja "Frequência e fase pelo código") |
| `freq_sinal`, `faixa_freq` | (em qualquer saída PWM) a frequência, em Hz, vem desta saída de bloco, limitada a `[mínima, máxima]` (obrigatória); `freq_pwm` vira a frequência ao armar |
| `sincronizar` | (numa saída PWM triangular) `vale` ou `pico`: este PWM comanda a tarefa e o ADC (veja abaixo) |
| `break` | `{"pino": "PB12", "ativo": "baixo", "resistor": "pull-up"}`: entrada de falha que desliga o PWM do TIM1 por hardware (veja abaixo) |
| saída `digital` | liga se o valor passar de `limiar` (padrão 0,5) |
| `periodo` | período da tarefa (s); padrão: o do bloco mais lento, se o passo de cada Coder couber nele um número inteiro de vezes; senão, o do bloco Coder. O *Sample time* do C-Script pode ser número, conta (`1/25e3`) ou variável da *Initialization* |
| `enxugar_coder` | `false` = grava o código dos circuitos como o PLECS escreveu; padrão `true` |
| `parametros` | (no bloco C-Script) valores dos parâmetros. Sem eles, valem os do próprio modelo (*Initialization*: linhas simples `nome = conta`); o que não der para ler, a tela pede |
| `forcar_float` | troca `double` por `float` nos C-Scripts, também nos de dentro do código do Coder (o FPU do Cortex-M4 só faz `float`); padrão `true`. Não mexe num modelo do Coder gerado em `double`: aí a tela avisa |
| `parar_se_estourar` | desliga as saídas se o cálculo não couber no período; padrão `true` |
| `armar_ao_ligar` | liga as saídas sozinha ao energizar (HIL, uso sem PC); padrão `false`: parte desarmada |

Pinos aceitam o nome do conector da placa (`A0`, `D7`) ou do MCU (`PA0`, `PA8`).

## Como o firmware funciona (STM32F4 e STM32F1)

```
TIM2 (período Ts) ──TRGO──► ADC1, grupo injetado (até 4 entradas analógicas)
   └─ fim de conversão ──► interrupção: entradas → blocos, na ordem → saídas
                           (C-Script: Output() + Update(); Coder: <modelo>_step())
```

- Duties escritos com *preload*: entram no próximo período do PWM, sem glitch.
- O tempo de cálculo é medido com o contador de ciclos (DWT) e a ocupação do
  período com o TIM2. Se o cálculo estourar o período (ou um C-Script chamar
  `SetErrorMessage`, ou o Coder sinalizar erro), as saídas vão para o estado
  seguro e a telemetria avisa.
- **Telemetria e osciloscópio**: porta COM virtual do ST-LINK, 115200 baud (protocolo
  descrito em `families/stm32f4/p2m_main.c`), e o mesmo protocolo pelo cabo SWD
  (veja "Painel pelo ST-LINK"). Exemplo de linha de telemetria (4 por segundo):
  `#T|125000|4.00000e-1|5.20000e-1|9.00000e0|0|0|1.23400e0,2.46800e0`
- O LED da placa (se não estiver em uso) mostra o estado: **aceso fixo** = armada
  (saídas ligadas); **pisca devagar (1 Hz)** = desarmada; **pisca rápido (4 Hz)** =
  parada por falha (o motivo aparece no painel). Na Blue Pill, piscando muito rápido
  logo ao ligar = o cristal não partiu.
- Recepção serial por interrupção: comandos do painel não se perdem enquanto a
  placa envia telemetria ou uma captura.

### Painel pelo ST-LINK (sem porta COM)

O ST-LINK V2 avulso (original ou paralelo) não tem porta COM. Por isso o firmware
tem também um canal de memória no formato **SEGGER RTT**, sempre no início da RAM
(`0x20000000`, seção `.p2m_rtt`), com o mesmo protocolo da serial. No passo 4,
a opção **"ST-LINK pelo cabo de gravação (SWD)"** abre o OpenOCD escondido; ele lê e
escreve esse canal com a placa rodando, sem parar o processador. Serve para
qualquer placa (na Nucleo também funciona, mas lá a porta COM já basta).

- A placa só escreve no canal quando o painel está presente (recebeu algo nos
  últimos 2 s). Sem painel, não gasta tempo com ele.
- Conectado assim, o painel segura o ST-LINK. Ao clicar em **Compilar e gravar**,
  ele se desconecta sozinho, grava e reconecta.
- O OpenOCD fecha junto com o programa, mesmo se a janela for fechada à força:
  o ST-LINK não fica preso.
- A serial continua funcionando ao mesmo tempo (adaptador USB-serial ou VCP),
  exceto na Blue Pill com A9/A10 usados no projeto: aí a serial nem é compilada.

### Segurança (armar, desarmar, falhas)

A placa **parte desarmada**: pinos de PWM em 0 (saída comum, não ficam soltos;
no PWM complementar, os dois pinos do par),
saídas digitais em 0 e os blocos parados. As entradas continuam sendo lidas, então dá
para conferir os sensores no painel antes de ligar. **Armar** (painel ao vivo) reinicia
os blocos do estado inicial, zera os sinais entre eles e liga as saídas.

| Evento | O que acontece |
|---|---|
| botão **Desarmar** | saídas em 0; pode armar de novo |
| painel 1 s sem responder (cabo, PC travado, programa encerrado) | desarma (só quando foi armada pelo painel) |
| janela do Coder Studio fechada | desarma em uns 5 s (tolera recarregar a página) |
| botão azul da Nucleo (B1, PC13), se o pino estiver livre | desarma |
| entrada analógica fora do `limite` | **para** até reiniciar (o painel mostra a entrada e o valor) |
| entrada de `break` ativa, com a placa armada | o **timer** desliga o PWM do TIM1 na hora (hardware); a placa **para** até reiniciar |
| entrada de `break` ativa ao armar | não arma (o painel mostra o motivo) |
| estouro de tempo, `SetErrorMessage`, erro do Coder | **para** até reiniciar |
| saída de um bloco vira NaN ou infinito (erro numérico, ex.: divisão por zero) | **para** antes de escrever nos pinos (o painel mostra o sinal) |
| falha grave do processador (HardFault: ponteiro inválido, pilha estourada) | **para** na hora e avisa o painel |
| a tarefa deixa de rodar (travou) | o **watchdog** (IWDG, ~3 períodos, no mínimo 0,25 s) reinicia a placa, que volta **parada** e avisa |

"Parada" só sai com **Reiniciar placa** no painel (ou o botão RESET). Com a opção
`armar_ao_ligar`, a placa arma sozinha ao energizar e não exige o painel (para HIL);
não use com conversor de potência de verdade.

Os limites são checados a cada período (a resposta leva até um período da tarefa):
servem de última linha de defesa, não substituem proteção por hardware (para isso
existe o break, abaixo). Durante o
reset e a gravação os pinos ficam soltos por alguns milissegundos: ponha um resistor
de pull-down (ex.: 10 kΩ) na entrada do driver de gate.

### ADC sincronizado com o PWM

Em conversores, ler a corrente ou a tensão no meio do pulso evita o ruído do
chaveamento e dá direto o valor médio do ripple. Marque **ADC sincronizado** em uma
saída PWM (no arquivo: `"sincronizar": "vale"` ou `"pico"`):

```
PWM (portadora triangular)  /\/\/\/\   vale = meio do pulso ligado, pico = meio do desligado
TIM2 (tarefa)   escravo do timer do PWM: parte junto com ele, com a fase acertada
ADC             disparado pelo TIM2, adiantado: a leitura cai no vale (ou no pico)
```

- Só vale com portadora **triangular**, e o período da tarefa precisa ser um número
  inteiro de períodos do PWM (ex.: PWM 20 kHz com tarefa de 50 µs, 100 µs, 1 ms...).
  A tela sugere frequências que servem quando não bate.
- O ADC acompanha o pino durante a amostragem (2,7 µs no F401) e congela a tensão no
  **fim** dela: esse é o instante da leitura. O disparo é adiantado para que ele caia
  no ponto escolhido. Com várias entradas, lidas uma depois da outra (~3,2 µs cada no
  F401, ~3,4 µs na Blue Pill), as leituras ficam centradas no ponto.
- O resumo mostra a faixa de duty em que nenhuma borda do PWM cai entre o começo da
  primeira amostragem e a última leitura; a tela avisa se o PWM for rápido demais.
- **Medido na placa** (Nucleo, 20 kHz, D7 ligado ao A0, sem osciloscópio): variando o
  duty de 1 em 1 ciclo do timer (12 ns), a leitura vira quando a borda passa pelo
  instante do ADC. Até o commit `2762e34`, que centrava a amostragem inteira, a leitura
  caía 1,37 µs depois do vale (115 ciclos), sem variar 1 ciclo em 52 mil medições
  (~7 min). Com a correção, cai 0,036 µs depois (3 ciclos) e a leitura fica em 3,3 V até
  com 2 % de duty (aí com ~70 mV de variação, pois há chaveamento durante a amostragem).
- O novo duty, calculado logo após a leitura, entra no próximo pico ou vale da
  portadora (preload).
- Um PWM só por projeto comanda a tarefa (TIM1, TIM3 ou TIM4). Sem a opção, nada
  muda: o TIM2 corre solto como antes.

### PWM complementar e break

Para braços de ponte (meia-ponte, ponte H, inversor trifásico), a saída
**PWM complementar** usa o par CHx/CHxN do TIM1. O pino principal (CHx) comanda a
chave de cima com o duty pedido; o pino N (CHxN), a de baixo, no resto do período.
O tempo morto entre as duas é inserido pelo próprio timer.

| Par (CHx + CHxN) | Nucleo-F401RE | Blue Pill |
|---|---|---|
| canal 1 | D7 (PA8) + D11 (PA7) ou PB13 | A8 + B13 |
| canal 2 | D8 (PA9) + A3 (PB0) ou PB14 | A9 + B14 |
| canal 3 | D2 (PA10) + PB1 ou PB15 | A10 + B15 |
| break (BKIN) | D12 (PA6) ou PB12 | B12 |

- **Tempo morto obrigatório**, o mesmo para todas as saídas do TIM1 (MOSFET: em
  geral 0,2–1 µs; IGBT: 1–3 µs). Máximo: 12 µs na Nucleo e 14 µs na Blue Pill.
  É arredondado para cima no passo do timer (o resumo mostra o valor real).
- **Estados:** desarmada, as duas chaves ficam desligadas. Armada com duty 0, a de
  baixo fica ligada o período todo (é o que um braço faz); com duty 1, a de cima.
- O tempo morto come um pouco de cada pulso: cada saída perde `tempo morto ÷
  período` de duty. Com 20 kHz e 1 µs, duty 0,5 dá 48 % em cada pino.
- Funciona com `portadora`, `sincronizar` e `faixa` como no PWM comum. Os
  registradores do tempo morto e do break ficam travados (LOCK) depois de ligar:
  nem um bug no programa muda isso.

**Break:** entrada de falha do TIM1. Ligue nela a saída FAULT do driver ou um
comparador de sobrecorrente. Com a entrada ativa, o **hardware** do timer leva
todas as saídas do TIM1 (CHx e CHxN) para 0 na hora, mesmo com o programa
ocupado ou travado, e a placa para até reiniciar (o painel mostra o motivo). Com a
entrada ativa a placa não arma.

- `ativo`: `baixo` (padrão; 0 V = falha) ou `alto`. O `resistor` padrão (pull-up
  para `baixo`, pull-down para `alto`) deixa a entrada inativa com o fio solto;
  para que fio solto conte como falha, use o resistor oposto, ou um pull externo.
- Saídas de outros timers e as digitais são desligadas pelo programa logo depois
  (no máximo um período da tarefa), não pelo hardware.
- O break não tem filtro interno: um pico de ruído desliga tudo. Em placa com
  potência, ponha um RC (ex.: 1 kΩ + 1 nF) perto do pino.
- Sem break, a tela avisa: contra curto e sobrecorrente fica só a proteção por
  software (até um período da tarefa).

Limites: só drivers com entradas ativas em nível alto (o caso comum: IR2110,
UCC27211, módulos com HIN/LIN). Como armar liga a chave de baixo na hora (com duty
0), num conversor síncrono com o capacitor de saída já carregado ela o descarrega:
parta com tensão de saída em zero ou suba a referência em rampa.

### PWM de fora (HIL com outro controlador)

A função de entrada **PWM de fora** mede o duty ou a frequência de um PWM que chega num pino. Serve para a
placa imitar um conversor diante de outro controlador. Exemplo pronto:
[HIL_PWM_de_fora](Simple%20Tests/HIL_PWM_de_fora/).

- **Pinos:** canal 1 ou 2 de um timer, e o timer fica só para isso. Na Nucleo prefira **A0 ou A1** (TIM5, 32
  bits): não tiram nenhuma saída PWM. Duty e frequência podem vir do mesmo pino, em duas entradas.
- **Sinal:** 0 a 3,3 V, com o GND das duas placas ligado e **sem filtro RC**. *Invertido* conta o tempo em
  0 V (optoacoplador que inverte). O resistor interno faz o pino solto ler duty 0.
- **0 % e 100 %:** sem bordas por mais de um período, o duty passa a ser o nível do pino (0 ou 1) e a
  frequência vira 0. *Menor frequência*: abaixo dela o sinal conta como parado.
- **Portadora triangular ou dente de serra**, tanto faz. O duty é o tempo ligado do último pulso dividido pelo
  período médio, porque na triangular a distância entre subidas muda junto com o duty.
- **Frequência variável (LLC):** marque *A frequência do PWM muda*. Aí vale o último período, sem média.
- **Salto de frequência** de mais de 1,5 vez para baixo: a placa leva de 4 a 10 períodos (do PWM ou da tarefa, o que
  for maior) para reconhecer. Até lá o duty lido não vale.
- **Atraso:** o duty vale depois que o pulso termina, então chega até 1 período do PWM + 1 da tarefa depois.
- **Custo:** não há interrupção por borda; a tarefa só lê os registradores.

**Medido na placa** (Nucleo, um fio do D7 ao A0; a própria placa gera e confere):
- duty e frequência de 2,5 a 100 kHz, em 9 combinações, com 0 % e 100 %: diferença de **0 contagens** do timer
  (12 ns); idem no sentido inverso, com um timer de 16 bits (D7);
- duty sorteado a cada poucos períodos, com 0 % e 100 % no meio: 0 erros em 1.578.900 conferências;
- malha fechada pelo fio (exemplo acima) contra o PLECS: até 0,008 V nos degraus de 12 para 8 V e 0,03 V na
  partida. Um pulso menor que 0,1 µs não é visto.

`docs/teste_pwmin.py` roda o código do firmware contra um modelo do timer, com bordas caindo no meio da leitura e
duty, frequência, 0 % e 100 % sorteados. Em 16 casos e dez sorteios (64 milhões de leituras), 12 erradas, todas logo
depois de uma parada ou salto que imita outra frequência. Só dividir os dois registradores erra 23 %. Limites:
- tarefa muito mais lenta que o PWM (25 vezes) num timer de 16 bits: 1 leitura errada em 4 mil, se ele ficar
  entrando e saindo de 0/100 %. No A0 e no A1 isso não acontece;
- com frequência variável, o primeiro pulso depois de uma parada usa o período de antes dela.

### Frequência e fase pelo código

Para conversores ressonantes (LLC), ponte completa *phase-shift* e DAB: além do duty, o código pode
mandar na frequência e na fase do PWM.

**Frequência.** Em qualquer saída PWM, escolha em *Frequência* a saída de bloco que dá o valor em Hz
(no arquivo: `"freq_sinal": "CTRL.y1"`, `"faixa_freq": [80000, 150000]`).

- A faixa é obrigatória: fora dela a placa usa o limite mais próximo. Escolha limites que o conversor
  aguenta (num LLC, a mínima define o maior ganho).
- `freq_pwm` é a frequência ao armar, até o primeiro cálculo (no máximo um período da tarefa).
- Saídas do mesmo timer têm a mesma frequência, então precisam do mesmo sinal e da mesma faixa.
- Mínimas na Nucleo: 641 Hz (triangular e fase) e 1282 Hz (dente). O período anda em passos do relógio
  do timer (12 ns na Nucleo): a 100 kHz, degraus de 0,12 % no dente de serra e 0,24 % nos outros dois.
- Não combina com o ADC sincronizado: lá a tarefa dura um número inteiro de períodos do PWM. Com a
  frequência variando, filtre a medida.

**Fase.** A função *PWM com fase* faz uma onda de 50 % por saída, e o sinal do bloco é a fase em graus:
maior = mais atrasada. Vale a diferença entre as saídas; um valor negativo só inverte quem está na frente.

```json
{"sinal": "CTRL.y0.0", "funcao": "pwm_fase", "pino": "D7", "pino_n": "D11", "tempo_morto": 5e-7, "freq_pwm": 100000},
{"sinal": "CTRL.y0.1", "funcao": "pwm_fase", "pino": "D8", "pino_n": "A3",  "tempo_morto": 5e-7, "freq_pwm": 100000}
```

- Vai de 0 a 180° entre as pernas; acima disso satura (180° menos 2 contagens do timer), sem dar a volta.
  Passo: 180° ÷ contagens em meio período (0,43° a 100 kHz na Nucleo).
- Todas as pernas ficam no mesmo timer: até 3 no TIM1, com pino N, tempo morto e break por hardware, ou
  até 4 sem complementar. O timer delas não serve para PWM comum.
- O duty é sempre 50 %. Ao armar, todas começam em fase: tensão zero entre as pernas.
- Uma troca grande de fase num passo só desequilibra os dois meios períodos daquele instante. Com
  transformador, limite a velocidade da fase no controle.

**Como a troca é feita.** Período, duty e fase novos entram juntos, no mesmo evento do timer (bit UDIS).
Sem isso, o timer poderia pegar o período novo com um instante de comutação antigo e, na fase, perder uma
troca de nível: a perna ficaria invertida (180° de erro) até rearmar. `docs/teste_pwmvar.py` roda o código
do firmware contra um modelo do timer escrito pelo manual: 300 mil trocas em instantes sorteados, nenhuma
perna invertida e erro de fase de no máximo 1 passo; sem a trava, o mesmo teste acusa pernas invertidas.

**Medido na placa** (Nucleo-F401RE, Bancada 5). A placa mede as próprias saídas com um timer livre (TIM5,
passo de 12 ns):
- fase pedida × medida dentro de 1 passo (0°, 45°, 120°, −60°); acima de 180° satura em 179,74° (20 kHz);
- frequência no valor mais próximo que o timer gera (37000 → 37004 Hz) e presa à faixa
  (300 kHz → 200 kHz, 500 Hz → 1 kHz), com a fase mantida;
- estresse sorteando frequência, fase e duty a cada passo: 0 erros em 63.497 conferências de fase (5 min) e
  em 29.664 de duty (portadora triangular e dente de serra);
- tempo morto medido: 500 ns (pedido 0,5 µs); break no D12 desliga o TIM1 na hora;
- multímetro em V~ entre as pernas, a 1 kHz: 0 V, 1,6 V e 3,1 V a 0°, 90° e 180°.

A perna B aparece sempre 1 passo (12 ns) adiantada na medida; o desvio é constante e fica dentro da
tolerância.

## Macros do C-Script suportadas

`InputSignal`, `OutputSignal`, `Input`, `Output`, `NumInputSignals`,
`NumOutputSignals`, `DiscState`, `CurrentTime`, `SampleTimePeriod`,
`ParamRealData`, `ParamNumElements`, `IsMajorStep` (sempre 1),
`SetErrorMessage` (para o conversor com segurança). Seções: Declarations,
Start, Output, Update, Terminate.

Não suportado (só existe na simulação): estados contínuos, zero-crossings,
`NextSampleHit`, parâmetros de texto.

### CurrentTime na placa

No PLECS, `CurrentTime` é double. Na placa, é float de 32 bits: passos × Ts,
contados desde que a placa foi armada (desarmar e armar zera). O tempo nunca anda
para trás, mas a resolução cai com o tempo armado:

| Ts | Um intervalo medido com ele erra > 10 % após | Fica parado em alguns passos após |
|---|---|---|
| 20 µs | 32 s | 4,3 min |
| 50 µs | 2,1 min | 8,5 min |
| 100 µs | 4,3 min | 17,1 min |
| 1 ms | 34 min | 4,6 h |

Ao gerar, a ferramenta avisa, com os tempos do Ts do projeto, quando um C-Script
usa `CurrentTime`. Efeito por uso (números com Ts = 50 µs):

- **Fica bem:** partida e rampas (`if (CurrentTime > 0.1)`). Como o tempo nunca
  diminui, só o instante do disparo perde resolução.
- **Distorce:** seno feito com o tempo (`sin(2*M_PI*60*CurrentTime)`): erra ~2 % do
  pico após 8,5 min e ~20 % após 1 h. Eventos com `fmod(CurrentTime, T)` atrasam ou
  se perdem.
- **Perigoso:** intervalos e derivadas (`x / (CurrentTime - t_anterior)`): erro de
  ~6 % após 1 min e ~64 % após 4,3 min. Quando o tempo para, o intervalo dá zero e
  a conta dá infinito ou NaN. O firmware então para tudo (ver Segurança), mas o
  controle já falhou.
- **Não afeta:** o código do PLECS Coder, o ritmo da tarefa, o painel e o
  osciloscópio. Todos usam contadores inteiros. O bloco Sine Wave gerado pelo Coder
  nem usa o tempo: ele é um oscilador por rotação.

Alternativas sem tempo absoluto (funcionam igual no PLECS e na placa). Os números
abaixo vêm de `docs/currenttime_float32.py`, simulando em float de 32 bits com Ts
de 20 a 100 µs e frequências de 47,3 a 60 Hz.

**Oscilador por rotação** (o mesmo princípio do Sine Wave do Coder), para seno de
referência. A frequência erra menos de 0,01 ppm e a amplitude é corrigida a cada
passo. Não chama `sin()` a cada passo. Use 2 estados discretos e Sample time = Ts:

```c
/* Declarations */  static double c_rot, s_rot;
/* Start  */  c_rot = cos(2*M_PI*60.0*SampleTimePeriod(0));
              s_rot = sin(2*M_PI*60.0*SampleTimePeriod(0));
              DiscState(0) = 0;  DiscState(1) = 1;          /* seno, cosseno */
/* Output */  Output(0) = DiscState(0);
/* Update */  {
                double k = 1.5 - 0.5*(DiscState(0)*DiscState(0) + DiscState(1)*DiscState(1));
                double x = DiscState(0)*k, y = DiscState(1)*k;   /* corrige a amplitude */
                DiscState(0) = c_rot*x + s_rot*y;
                DiscState(1) = c_rot*y - s_rot*x;
              }
```

**Acumulador de fase**, quando o ângulo é necessário (transformadas abc/dq). A
frequência erra de 0,3 a 14 ppm, conforme f e Ts, e a amplitude é exata. Use 1
estado discreto:

```c
/* Start  */  DiscState(0) = 0;
/* Output */  Output(0) = sin(DiscState(0));
/* Update */  DiscState(0) += 2*M_PI*60.0*SampleTimePeriod(0);
              if (DiscState(0) >= 2*M_PI) DiscState(0) -= 2*M_PI;
```

**Intervalos e eventos periódicos:** conte passos num estado discreto. Some 1 a
cada passo e, ao chegar em `N = T/Ts`, dispare o evento e volte a 0. O intervalo
é `N × SampleTimePeriod(0)`, exato.

## Estrutura

```
plecs2mcu.py              linha de comando
interface.py, ui/         interface grafica (servidor local + HTML)
p2m/service.py            funcoes comuns a interface e linha de comando
p2m/plecs_reader.py       leitura do .plecs e extração dos C-Scripts
p2m/coder_reader.py       leitura da pasta *_codegen do PLECS Coder (Generic)
p2m/plecs_vars.py         variáveis do modelo (Initialization), sem executar nada
p2m/plecs_cmp.py          compara a captura da placa com a curva do PLECS (XML-RPC, .trace ou CSV)
p2m/report.py             relatório do teste: PDF, figura, dados e cópia do projeto
p2m/examples.py           lista de exemplos e a cópia de um deles para a pasta da pessoa
p2m/plecs_sync.py         avisa quando o código do Coder está velho e pede o Build ao PLECS
p2m/coder_fast.py         enxuga o código dos circuitos
p2m/edition.py            oficial ou Lab: nome e pastas (a única linha que muda entre os ramos)
p2m/generator.py          blocos, ligações, ordem e validação (pinos, timers, período,
                          tempo morto, break)
p2m/emitter.py            geração do código (E/S, C-Scripts, cópia do Coder, p2m_model.c)
p2m/toolchain.py          compilação e gravação; acha compilador, OpenOCD e CMSIS
p2m/serial_link.py        painel: serial, simulador
p2m/swd_link.py           painel pelo ST-LINK (OpenOCD + RTT)
boards/*.json             banco de placas
families/stm32f4/         firmware da família F4 (registradores, sem HAL)
families/stm32f1/         firmware da família F1 (Blue Pill)
runtime/p2m_cscript.h     macros do C-Script reimplementadas
runtime/p2m_pwmin.h       medida de um PWM de fora (as duas famílias)
runtime/p2m_pwmvar.h      frequência e fase do PWM vindas do código (as duas famílias)
runtime/p2m_float.h       troca de double por float (forcar_float)
cmsis/F4, cmsis/F1        cópia mínima do CMSIS (ST e Arm, Apache-2.0)
INSTALACAO.md             como instalar em outro computador
docs/currenttime_float32.py  reproduz os números de "CurrentTime na placa" (requer numpy)
docs/teste_enxuga.py      prova que o código enxugado dá o mesmo resultado (requer gcc, clang ou MATLAB)
docs/teste_atualizar.py   testa o aviso de código velho
docs/teste_relatorio.py   testa o relatório (com `pdf`, também o PDF)
docs/teste_exemplos.py    confere os exemplos do botão Novo
docs/teste_comparar.py    testa a comparação com o PLECS
docs/teste_variaveis.py   testa a leitura das variáveis do modelo
docs/teste_pwmin.py       testa no PC a medida do PWM de fora (requer gcc, clang ou MATLAB)
docs/teste_pwmvar.py      testa no PC a troca de frequência, duty e fase (requer gcc, clang ou MATLAB)
```
