#!/usr/bin/env bash
# Remove TUDO o que o projeto criou na AWS (as duas stacks e os dados).
# Rodar depois da apresentação, como pede a lauda. Uso: ./scripts/remover.sh [-s]
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
checar_credenciais
if [ "${1:-}" != "-s" ]; then
  read -r -p "Apagar as stacks $STACK_APP e $STACK_BASE e todos os dados? [s/N] " RESP
  [ "$RESP" = "s" ] || { echo "Cancelado."; exit 0; }
fi
echo "[$(hora)] Removendo $STACK_APP..."
aws cloudformation delete-stack --stack-name "$STACK_APP"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_APP"
if [ "$(estado_stack "$STACK_BASE")" != "NAO_EXISTE" ]; then
  BUCKET=$(saida "$STACK_BASE" Bucket)
  echo "[$(hora)] Esvaziando o bucket $BUCKET (o CloudFormation não apaga bucket com arquivos)..."
  aws s3 rm "s3://$BUCKET" --recursive --only-show-errors || true
  echo "[$(hora)] Removendo $STACK_BASE..."
  aws cloudformation delete-stack --stack-name "$STACK_BASE"
  aws cloudformation wait stack-delete-complete --stack-name "$STACK_BASE"
fi
echo "[$(hora)] Tudo removido."
