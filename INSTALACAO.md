# Coder Studio em outro computador

Guia para instalar e usar a interface num PC novo (Windows 10 ou 11).
Tempo: uns 20 minutos, quase tudo é download.

## O que precisa

| Item | Para quê | Onde conseguir |
|---|---|---|
| **Python 3.10+** | roda a interface | [python.org](https://www.python.org/downloads/) |
| **pyserial** | painel pela porta COM (Nucleo) | `pip`, passo 2 |
| **Compilador** `arm-none-eabi-gcc` | gera o firmware | Arm GNU Toolchain, STM32CubeIDE ou TSP do PLECS |
| **OpenOCD** | grava a placa e liga o painel pelo ST-LINK | xPack OpenOCD ou TSP do PLECS |
| **Driver do ST-LINK** | o Windows enxergar a placa | ST (STSW-LINK009) ou STM32CubeIDE |

Não precisa: STM32CubeIDE aberto, pacotes STM32Cube nem TSP da Plexim. Os arquivos CMSIS da
ST já vêm junto (pasta `cmsis/`).

O **PLECS** só é necessário para criar ou alterar modelos (`.plecs`) e para gerar código com o
PLECS Coder. Para gravar um projeto pronto, basta o Coder Studio.

> **Atalho:** se o PC já tem o **PLECS com o TSP STM32** instalado na pasta padrão, compilador e
> OpenOCD são achados sozinhos. Faça os passos 1, 2, 5 e 6.

## Passo a passo

### 1. Baixar o Coder Studio
No GitHub do projeto: **Code → Download ZIP** e extraia numa pasta sua (ex.:
`Documentos\Coder Studio`). Ou, com git: `git clone https://github.com/Pablinn1/Interface-Code-.git`.

A versão oficial já tem tudo. **Só para experimentar as novidades (versão Lab)**, escolha antes o ramo **`lab`** no botão que mostra `main`. Com git:
`git clone -b lab https://github.com/Pablinn1/Interface-Code-.git`. Aberta, ela mostra a etiqueta **LAB**.

Espaços e acentos no caminho não atrapalham.

### 2. Python e pyserial
1. Instale o Python 3.10 ou mais novo. Na primeira tela do instalador, marque
   **"Add python.exe to PATH"**.
2. Abra o PowerShell na pasta do Coder Studio e rode:

```powershell
python -m pip install -r requirements.txt
```

### 3. Compilador (escolha um)
- **Arm GNU Toolchain** (recomendado): no site da Arm, baixe o instalador Windows
  `arm-none-eabi` (*AArch32 bare-metal target*). No fim da instalação, marque
  **"Add path to environment variable"**.
- **STM32CubeIDE** já instalado em `C:\ST\`: o compilador dele é achado sozinho.
- **TSP STM32 do PLECS** na pasta padrão: achado sozinho.

### 4. OpenOCD (escolha um)
- **xPack OpenOCD** (recomendado): no GitHub `xpack-dev-tools/openocd-xpack`, em *Releases*,
  baixe `xpack-openocd-<versão>-win32-x64.zip`. Clique com o botão direito → **Extrair tudo** e
  use como destino `C:\`. Fica `C:\xpack-openocd-<versão>` e é achado sozinho.
- **TSP STM32 do PLECS** na pasta padrão: achado sozinho.

O OpenOCD do STM32CubeIDE **não** serve: é uma versão da ST com outros scripts.

### 5. Driver do ST-LINK
Instale o **STSW-LINK009** (site da ST). Ele também vem com o STM32CubeIDE e o
STM32CubeProgrammer. Com a Nucleo no USB, o Gerenciador de Dispositivos deve mostrar
"STMicroelectronics STLink Virtual COM Port (COMx)".

### 6. Conferir e abrir
Na pasta do Coder Studio:

```powershell
python plecs2mcu.py verificar
```

Cada item aparece com `[ok]` ou `[!!]`, junto com o que fazer. Com tudo `[ok]`, dê dois cliques
em **`Abrir plecs2mcu.bat`**.

## Pastas fora do padrão
Se algo foi instalado em outro lugar, informe a pasta no arquivo
`%USERPROFILE%\.plecs2mcu\interface.json` (crie se não existir; se já existir, a interface
guarda nele o último projeto: só acrescente a chave `"ferramentas"`):

```json
{
  "ferramentas": {
    "gcc_bin": "D:\\Ferramentas\\arm-gnu\\bin",
    "openocd_dir": "D:\\Ferramentas\\xpack-openocd-0.12.0-7"
  }
}
```

A mesma chave dentro do `.json` de um projeto vale só para ele, e tem prioridade.
Outras chaves: `cube_f4` e `cube_f1`, para usar o CMSIS de um pacote STM32Cube no lugar do que
vem junto.

**Ordem de busca:**
- compilador: configurado → TSP do PLECS → PATH → Arm GNU Toolchain → STM32CubeIDE;
- OpenOCD: configurado → TSP do PLECS → PATH → `C:\xpack-openocd-*`.

## Levar projetos de um PC para outro
Copie a pasta com o projeto (`.json`) **e** o modelo (`.plecs`, ou a pasta `*_codegen` do
Coder) juntos. Se o caminho salvo no projeto não existir no PC novo, o Coder Studio usa o arquivo
de mesmo nome que estiver ao lado do `.json`.

## Problemas comuns

| Mensagem | O que fazer |
|---|---|
| "Nao achei o Python" (ao abrir o `.bat`) | passo 2, com "Add python.exe to PATH" |
| "Falta o pacote pyserial" | `python -m pip install pyserial` |
| "Nao achei o compilador arm-none-eabi-gcc" | passo 3, ou `gcc_bin` |
| "Nao achei o OpenOCD" | passo 4, ou `openocd_dir` |
| "A placa nao foi encontrada" | cabo USB de dados, driver (passo 5) |
| "O ST-LINK esta ocupado" | feche STM32CubeIDE, CubeProgrammer, PLECS ou outra janela do Coder Studio |
| "A porta COMx esta ocupada" | feche PuTTY, PLECS ou outro programa usando a porta |
| "Gravou, mas a placa nao esta rodando" | Blue Pill: jumper BOOT0 em 0 e RESET |

## Situação dos testes
- Usado de verdade (compilar, gravar, painel) no PC do autor: Windows 11, compilador 8.2 e
  OpenOCD 0.12 do TSP do PLECS.
- Simulação de PC novo (pasta pessoal vazia, sem TSP, caminhos com espaço e acento, compilador
  GCC 14.3 do STM32CubeIDE): `verificar`, compilação das duas placas e de um projeto com Coder,
  e a interface abrindo e compilando projetos. Tudo certo, sem avisos no código do firmware.
- Outros computadores de verdade, seguindo este guia: funcionou (dezembro de 2026).
- Ainda sem registro: gravar e rodar na placa um firmware feito com o GCC 14.
