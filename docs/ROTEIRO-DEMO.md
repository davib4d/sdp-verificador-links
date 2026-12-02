# Roteiro da apresentação (10 min + arguição)

A demonstração precisa ser **ao vivo**: gravação ou captura de tela custa
metade dos pontos de comunicação, dados e falhas. A falha precisa ser **uma
instância encerrada com o pedido em andamento**; parar a aplicação antes do
pedido zera esse item.

## Antes de entrar na sala (≥ 30 min antes)

- [ ] Start Lab e credenciais novas em `~/.aws/credentials`
- [ ] `./scripts/implantar.sh` (guardar o terminal com o horário no final)
- [ ] `./scripts/status.sh`: 2 entradas `healthy`, 2 trabalhadores `running` em zonas diferentes
- [ ] Uma verificação de aquecimento: `python3 cliente/cliente.py enviar --acompanhar`
- [ ] Abas abertas no console (us-east-1): CloudFormation (as 2 stacks),
      EC2 > Instâncias (coluna "Zona de disponibilidade" visível), DynamoDB >
      Tabelas, S3 > bucket, SQS > filas
- [ ] Painel aberto no navegador (endereço da API)
- [ ] Estimativa da Pricing Calculator aberta
- [ ] Terminal com fonte grande, na pasta do repositório, com o `.venv` ativado

## Os 10 minutos

| Parte | Tempo | Quem | O que mostrar |
|---|---|---|---|
| Implantação | 1 min | Davi | Terminal do `implantar.sh` com os horários, ou CloudFormation > stacks com o horário da última atualização. Falar: duas stacks, tudo por script, rodar de novo só aplica diferenças |
| Arquitetura | 2 min | Davi | Abrir o portal de teste (Arvoredo) pelo endereço "Portal (navegador)": mostrar uma parada com os 20 links. Depois o diagrama. Padrão entrada → fila → trabalhadores; requisito: 2.000 links (~1 min) e o pedido não pode se perder. Por que lotes |
| Comunicação | 2 min | Gabriel | `python3 cliente/cliente.py duplicado`: 201 e depois 200 com o mesmo id. No painel, "Verificar" e depois "Repetir o mesmo pedido". Mostrar o cabeçalho `X-Instancia` alternando zonas. Citar prazo/tentativas (seção 5 do guia) |
| Dados | 1,5 min | Gabriel | DynamoDB: tabela `verificacoes` > itens (o pedido) e aba Índices (`por-host` = leitura eventual). Falar das 3 zonas automáticas; situação lida com `ConsistentRead`. S3: `relatorios/` |
| Falha | 2,5 min | Lucas | `python3 cliente/cliente.py falha --automatico` (ou sem `--automatico` e encerrar pelo console EC2). Deixar o painel aberto ao lado: o bloco do lote que estava na instância derrubada volta com o selo "2ª entrega" e termina com a cor da outra zona. No terminal: CONCLUIDA, tabela de horários, "sem duplicação" |
| Custo | 1 min | Lucas | Calculadora: total, item mais caro, proposta de redução |

Dica: a verificação leva ~1 min com 2 instâncias. Para a parte de falha
caber em 2,5 min, comece o comando `falha` no início da fala do Lucas e
explique a tabela de falhas enquanto ele roda.

## Depois
- [ ] `./scripts/remover.sh` (a lauda pede para remover os recursos)
