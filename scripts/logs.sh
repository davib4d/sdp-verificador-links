#!/usr/bin/env bash
# Acompanha o log de um serviço por SSH (porta 22 liberada só para o IP da
# equipe). Precisa do labsuser.pem do Learner Lab (AWS Details > Download PEM).
# Uso: ./scripts/logs.sh trabalho|entrada|portal [n]   (n = qual instância, padrão 1)
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
PAPEL=${1:?informe trabalho, entrada ou portal}
N=${2:-1}
CHAVE=${CHAVE_SSH:-$HOME/labsuser.pem}
SERVICO=$([ "$PAPEL" = "trabalho" ] && echo sdp-trabalhador || echo "sdp-$PAPEL")
IP=$(aws ec2 describe-instances \
  --filters "Name=tag:Projeto,Values=$PROJETO" "Name=tag:Papel,Values=$PAPEL" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].PublicIpAddress" --output text | tr '\t' '\n' | sed -n "${N}p")
[ -n "$IP" ] || { echo "Nenhuma instância '$PAPEL' rodando."; exit 1; }
echo "Conectando em $IP ($PAPEL nº $N)... Ctrl+C para sair"
ssh -i "$CHAVE" -o StrictHostKeyChecking=accept-new "ec2-user@$IP" "sudo journalctl -u $SERVICO -f -n 30"
