#!/usr/bin/env bash
# Muda o número de instâncias do serviço de trabalho, para medir o tempo da
# carga com 1 e com 2 instâncias (R2). Uso: ./scripts/escalar.sh 1
# (A próxima execução do implantar.sh volta ao valor do config.sh.)
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
checar_credenciais
N=${1:?informe o número de instâncias (1 a 4)}
GRUPO=$(saida "$STACK_APP" GrupoTrabalho)
aws autoscaling update-auto-scaling-group --auto-scaling-group-name "$GRUPO" \
  --min-size "$N" --desired-capacity "$N"
echo "[$(hora)] Grupo $GRUPO ajustado para $N instância(s)."
echo "Instância nova leva 1 a 2 min para instalar; acompanhe com ./scripts/status.sh"
