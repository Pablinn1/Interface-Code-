# plecs2mcu

Leva para um microcontrolador STM32, sem STM32CubeIDE e sem o TSP da Plexim:

- blocos **C-Script** lidos direto do `.plecs`;
- código do **PLECS Coder** (target *Generic*): funções de transferência, espaço
  de estados, PI/PID, circuitos discretizados, modelo médio da planta (HIL)...;
- **os dois juntos**, ligados entre si (ex.: planta em Coder + controle em C-Script).

O motor gera o firmware (E/S + tarefa de tempo real), compila e grava a placa.

Fase atual: motor validado + **interface gráfica**, placa **Nucleo-F401RE**.
Testado na placa: Coder + C-Script juntos, e um buck médio em malha fechada
(PI discreto + função de transferência discreta) gerado pelo Coder.

Ao carregar um bloco Coder, a interface avisa se alguma entrada de bloco ficou
sem fio no modelo do PLECS (o Coder usa 0 no lugar dela, e a saída fica parada).

## Interface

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
   pré-disparo e janela de 50 µs·500 até 50 s; a tela mostra o gráfico, média,
   mínimo, máximo, pico a pico e RMS, e exporta CSV. A porta "Simulador" testa a
   tela sem placa (imita os sinais do projeto aberto).

### Como gerar o código do PLECS Coder

1. No PLECS, coloque o que vai para a placa dentro de um **subsistema** e use
   *Signal Inport/Outport* nas bordas (não use blocos de hardware do TSP).
2. Subsystem → *Execution settings*: marque *Enable code generation*, período
   discreto igual ao período da tarefa.
3. *Coder options* → Target **Generic** → *Build*. Sai uma pasta `<modelo>_codegen`;
   é essa pasta que entra no passo 1.

O projeto é salvo no mesmo `.json` usado pela linha de comando. A janela é uma
página servida só para o próprio computador (127.0.0.1, com chave de acesso);
o programa fecha sozinho quando a janela é fechada.

## Linha de comando

```powershell
python plecs2mcu.py listar   C:\caminho\modelo.plecs        # mostra os C-Scripts
python plecs2mcu.py listar   C:\caminho\modelo_codegen      # mostra as portas do Coder
python plecs2mcu.py compilar exemplos\dobra_tensao_f401.json  # gera e compila
python plecs2mcu.py gravar   exemplos\dobra_tensao_f401.json  # gera, compila e grava
```

Ferramentas usadas (detectadas sozinhas):
- compilador e OpenOCD do TSP STM32 do PLECS (`PLECS_TSP\tsp_stm32\bin`);
- CMSIS do pacote `STM32Cube_FW_F4_*` em `%USERPROFILE%\STM32Cube\Repository`.

Outros caminhos podem ser informados no projeto em `"ferramentas"`
(`gcc_bin`, `openocd_dir`, `cube_f4`).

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
da tarefa. Projetos antigos de um C-Script só (`"modelo"`/`"cscript"` na raiz,
`"sinal": 0`) continuam abrindo.

| Campo | Significado |
|---|---|
| `blocos` | lista de blocos: `tipo` `cscript` (`modelo` + `cscript` + `parametros`) ou `coder` (`pasta` do `*_codegen`) |
| `sinal` | `bloco.porta` (nome da porta do Coder; no C-Script `u0`/`y0`, ou `u<terminal>.<índice>` com várias entradas ou vetores) |
| entrada `bloco` | recebe a saída `origem` de outro bloco no mesmo período (sem pino) |
| entrada `analogica` | ADC; o C-Script recebe `tensão_no_pino × escala + offset` (unidades reais) |
| entrada `digital` | 0/1; opções `invertido`, `resistor` (`pull-up`/`pull-down`) |
| saída `analogica` | tensão média por PWM + filtro RC; `faixa` = valores que viram 0 % e 100 % |
| saída `pwm` | duty direto (faixa padrão 0..1), `portadora` `triangular` (padrão) ou `dente` |
| saída `digital` | liga se o valor passar de `limiar` (padrão 0,5) |
| `periodo` | período da tarefa (s); padrão: o do bloco Coder, senão o do primeiro bloco |
| `parametros` | (no bloco C-Script) valores que dependem do workspace do PLECS |
| `forcar_float` | troca `double` por `float` (o FPU do Cortex-M4 só faz `float`); padrão `true` |
| `parar_se_estourar` | desliga as saídas se o cálculo não couber no período; padrão `true` |

Pinos aceitam o nome do conector da placa (`A0`, `D7`) ou do MCU (`PA0`, `PA8`).

## Como o firmware funciona (STM32F4)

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
  descrito em `families/stm32f4/p2m_main.c`). Exemplo de linha de telemetria (4 por segundo):
  `#T|125000|4.00000e-1|5.20000e-1|9.00000e0|0|0|1.23400e0,2.46800e0`
- O LED da placa pisca (se não estiver em uso) para mostrar que o firmware está vivo.

## Macros do C-Script suportadas

`InputSignal`, `OutputSignal`, `Input`, `Output`, `NumInputSignals`,
`NumOutputSignals`, `DiscState`, `CurrentTime`, `SampleTimePeriod`,
`ParamRealData`, `ParamNumElements`, `IsMajorStep` (sempre 1),
`SetErrorMessage` (para o conversor com segurança). Seções: Declarations,
Start, Output, Update, Terminate.

Não suportado (só existe na simulação): estados contínuos, zero-crossings,
`NextSampleHit`, parâmetros de texto.

## Estrutura

```
plecs2mcu.py              linha de comando
interface.py, ui/         interface grafica (servidor local + HTML)
p2m/service.py            funcoes comuns a interface e linha de comando
p2m/plecs_reader.py       leitura do .plecs e extração dos C-Scripts
p2m/coder_reader.py       leitura da pasta *_codegen do PLECS Coder (Generic)
p2m/generator.py          blocos, ligações, ordem e validação (pinos, timers, período)
p2m/emitter.py            geração do código (E/S, C-Scripts, cópia do Coder, p2m_model.c)
p2m/toolchain.py          compilação e gravação
boards/*.json             banco de placas
families/stm32f4/         firmware da família (registradores, sem HAL)
runtime/p2m_cscript.h     macros do C-Script reimplementadas
```
