# Simple Tests

Exemplos simples de código do PLECS para rodar na **Nucleo-F401RE** com o
[Coder Studio](../README.md).

| Exemplo | O que faz |
|---|---|
| [Multiplicador de tensão](Multiplicador%20de%20tens%C3%A3o/) | saída = `k` × entrada (divide ou dobra), em C-Script puro |
| [BUCK_PI](BUCK_PI/) | PI em C-Script controlando um buck gerado pelo PLECS Coder, tudo na placa |
| [Buck_desenhado](Buck_desenhado/) | buck **chaveado**, desenhado com componentes, em malha fechada: 10 pontos por período (só no Lab) |
| [HIL_PWM_de_fora](HIL_PWM_de_fora/) | a placa imita um buck e recebe o PWM por um fio, como de outro controlador (só no Lab) |

## Como usar
No Coder Studio Lab, clique em **Novo…** e escolha o exemplo. O programa abre uma cópia sua, já ligada, com o guia
ao lado. O original fica como está.

Para fazer à mão:
1. Abra o `.plecs` no PLECS 5 e simule, para ver o resultado esperado.
2. Abra o `.json` no Coder Studio, clique em **Gravar** e depois em **Armar**.
3. Siga o teste do README do exemplo.

**Exemplo novo:** crie uma pasta aqui com o projeto, o modelo, um `README.md` e um `exemplo.json` (`titulo`, `resumo`,
`precisa`, `projeto`, `ordem`). Ele entra na lista sozinho. `python docs/teste_exemplos.py` confere se está tudo certo.

Os caminhos dentro dos `.json` são relativos: a pasta funciona em qualquer computador.

## Precisa de
- PLECS 5 (o PLECS Coder só é necessário para gerar as plantas de novo);
- Coder Studio instalado (veja o [INSTALACAO.md](../INSTALACAO.md));
- Nucleo-F401RE e um multímetro.
