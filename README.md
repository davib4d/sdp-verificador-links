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
| `docs/` | Guia de estudo para a arguição |

## Preparar o computador (uma vez por máquina)

Precisa de **Git, AWS CLI v2, Python 3.11+ e bash**.

- **Windows:** use o WSL (`wsl --install` no PowerShell como administrador e
  reinicie). Tudo abaixo roda dentro do terminal do Ubuntu.
  ```bash
  sudo apt update && sudo apt install -y git python3 python3-pip python3-venv unzip curl
  curl -s "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o awscliv2.zip
  unzip -q awscliv2.zip && sudo ./aws/install && rm -rf aws awscliv2.zip
  ```
- **Linux/macOS:** instale a AWS CLI v2 pelo site da AWS.

Depois:
```bash
git clone https://github.com/davib4d/sdp-verificador-links.git
cd sdp-verificador-links
python3 -m venv .venv && source .venv/bin/activate
pip install -r cliente/requirements.txt
```

> Trocou de computador? Basta repetir esta seção. Nada importante fica salvo
> só no computador: o código está no GitHub e o estado da infraestrutura está
> nas stacks do CloudFormation. Os scripts descobrem tudo pelas saídas das
> stacks.

## Credenciais (a cada sessão do Learner Lab)

1. No AWS Academy: **Start Lab** e espere a bolinha ficar verde.
2. **AWS Details → AWS CLI: Show** e copie o bloco inteiro para
   `~/.aws/credentials`. O bloco inclui o `aws_session_token`, que muda a cada sessão.
3. (Opcional, para SSH) **Download PEM** e salve como `~/labsuser.pem`, com `chmod 400 ~/labsuser.pem`.

Nenhuma credencial vai para o repositório. Nas instâncias, o acesso à AWS
vem do papel `LabRole`, pelo perfil `LabInstanceProfile`.

## Implantar

```bash
./scripts/implantar.sh      # cria ou atualiza tudo (~5 min na 1ª vez)
./scripts/status.sh         # instâncias, zonas, saúde, fila
```

O script imprime o endereço da API/painel e do portal de teste. Depois de
criados, os trabalhadores levam 1 a 2 min para instalar o código.

**Fim da sessão:** rode `./scripts/desligar.sh`. Ele remove as instâncias e o
balanceador, que são o que gasta crédito, e mantém fila, tabelas e bucket.
**Depois da apresentação:** rode `./scripts/remover.sh`, que apaga tudo.

## Enviar um pedido de teste

```bash
python3 cliente/cliente.py enviar --acompanhar     # verifica o portal de teste
python3 cliente/cliente.py relatorio <id> --conferir   # compara com o gabarito
python3 cliente/cliente.py duplicado               # mesmo pedido 2x, mesma chave: 1 só verificação
python3 cliente/cliente.py historico
```

Ou abra o endereço da API no navegador: lá está o painel web.

Com `curl`:
```bash
curl -X POST http://<balanceador>/verificacoes \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: teste-123' \
  -d '{"url": "http://<portal-interno>/"}'
curl http://<balanceador>/verificacoes/<id>
```

## Medições para o documento

```bash
./scripts/escalar.sh 1 && sleep 120 && python3 cliente/cliente.py medir   # 1 instância
./scripts/escalar.sh 2 && sleep 150 && python3 cliente/cliente.py medir   # 2 instâncias
python3 cliente/cliente.py falha --automatico                               # teste de falha
```

O comando `falha` envia um pedido, espera 30 s, encerra pela AWS CLI a
instância que está com um lote em andamento, acompanha o pedido até ele
terminar na outra instância e imprime os horários e o tempo de recuperação.
Sem `--automatico`, ele mostra qual instância encerrar e espera alguém
encerrá-la pelo console.

## Rodar tudo no computador, sem AWS

```bash
pip install -r testes/requirements.txt
./testes/local.sh        # moto (DynamoDB/SQS/S3 simulados) + portal + entrada + 2 trabalhadores
```
O script mostra os comandos para enviar pedidos e simular a queda de um
trabalhador.
