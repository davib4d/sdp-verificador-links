# Verificador de Links de um Portal — Sistema Distribuído na AWS

Projeto da disciplina Sistemas Distribuídos e Paralelos (CESUPA, 2026.2) — Tema C.
Equipe: Davi Corrêa, Gabriel Albuquerque e Lucas Gama.

O sistema recebe o endereço de um portal e devolve a lista de links quebrados.
O teste dos links roda em paralelo em várias instâncias (uma página por
thread, com prazo de espera em cada requisição).

```
usuário ──HTTP──▶ Application Load Balancer ──▶ entrada ×2 (us-east-1a, us-east-1b)
                                                  │  DynamoDB: pedido + chave de idempotência
                                                  ▼
                                         SQS "pedidos" (+ fila de mortas)
                                                  ▼
                                   trabalhador ×2 (us-east-1a, us-east-1b) ──HTTP──▶ portal de teste
                                                  │
                                 DynamoDB (situação, lotes) + S3 (resultados e relatório)
```

| Diretório | O que é |
|---|---|
| `entrada/` | Serviço de entrada (API REST em Flask + painel web) |
| `trabalhador/` | Serviço de trabalho (consome a fila e testa os links) |
| `portal/` | Portal de teste: gera 100 páginas com 2.000 links e o gabarito |
| `cliente/` | Cliente de linha de comando usado na demonstração |
| `infra/` | Modelos do CloudFormation e o instalador que roda nas instâncias |
| `scripts/` | Implantar, desligar, remover, escalar, status e logs |
| `testes/` | Sistema inteiro rodando no computador, com a AWS simulada |

## Entrega

- **Documento de arquitetura:** PDF enviado no Google Classroom.
- **Estimativa de custo:** [Verificador de Links - SDP 2026.2](https://calculator.aws/#/estimate?id=a87d2ef7fb317c2ef6a0de09008cabd87d2feb49), US$ 85,22 por mês em us-east-1.
- **Resultado na AWS:** 2.000 links e 540 quebrados, igual ao gabarito, em 78,7 s com 2 instâncias de trabalho.

## Requisitos

Bash, Git, Python 3.11+ e AWS CLI v2 (no Windows, dentro do WSL).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r cliente/requirements.txt
```

## Credenciais

As credenciais da sessão do AWS Academy Learner Lab (AWS Details → AWS CLI)
vão em `~/.aws/credentials`, fora do repositório. Nas instâncias, o acesso à
AWS vem do papel `LabRole`, pelo perfil `LabInstanceProfile`.

## Implantar

```bash
./scripts/implantar.sh      # cria ou atualiza todos os recursos (região us-east-1)
./scripts/status.sh         # instâncias e zonas, saúde no balanceador, fila
./scripts/desligar.sh       # remove instâncias e balanceador; mantém os dados
./scripts/remover.sh        # remove tudo
```

## Enviar um pedido de teste

```bash
python3 cliente/cliente.py enviar --acompanhar        # verifica o portal de teste
python3 cliente/cliente.py relatorio <id> --conferir  # compara com o gabarito
python3 cliente/cliente.py duplicado                  # mesmo pedido 2x, mesma Idempotency-Key
python3 cliente/cliente.py historico
```

O painel web fica no endereço do balanceador. Com `curl`:
```bash
curl -X POST http://<balanceador>/verificacoes \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: teste-123' \
  -d '{"url": "http://<portal-interno>/"}'
curl http://<balanceador>/verificacoes/<id>
```

## Medições

```bash
./scripts/escalar.sh 1 && python3 cliente/cliente.py medir   # 1 instância de trabalho
./scripts/escalar.sh 2 && python3 cliente/cliente.py medir   # 2 instâncias
python3 cliente/cliente.py falha --automatico                # encerra a instância com lote em andamento e mede a recuperação
```

## Execução local (AWS simulada)

```bash
pip install -r testes/requirements.txt
./testes/local.sh    # moto + portal :8099 + entrada :8080 + 2 trabalhadores
```
