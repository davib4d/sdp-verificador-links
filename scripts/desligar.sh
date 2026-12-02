#!/usr/bin/env bash
# Remove a stack APP (instâncias EC2 e balanceador), que é o que gasta
# crédito. A stack BASE (fila, tabelas, bucket) fica: custa quase nada e
# guarda o histórico. Rode no fim de cada sessão de trabalho.
# Para voltar: ./scripts/implantar.sh
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
checar_credenciais
echo "[$(hora)] Removendo $STACK_APP (instâncias e balanceador)..."
aws cloudformation delete-stack --stack-name "$STACK_APP"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_APP"
echo "[$(hora)] Pronto. Dados preservados em $STACK_BASE."
