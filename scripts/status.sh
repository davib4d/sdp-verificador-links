#!/usr/bin/env bash
# Mostra o estado atual: instâncias e zonas, saúde no balanceador e fila.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
checar_credenciais
echo "[$(hora)] Stacks: $STACK_BASE=$(estado_stack "$STACK_BASE")  $STACK_APP=$(estado_stack "$STACK_APP")"
instancias
if [ "$(estado_stack "$STACK_APP")" != "NAO_EXISTE" ]; then
  echo "Saúde das instâncias da entrada no balanceador:"
  aws elbv2 describe-target-health --target-group-arn "$(saida "$STACK_APP" GrupoAlvoEntrada)" \
    --query 'TargetHealthDescriptions[].{Id:Target.Id,Estado:TargetHealth.State,Motivo:TargetHealth.Reason}' \
    --output table
  echo "API: $(saida "$STACK_APP" UrlApi)"
fi
if [ "$(estado_stack "$STACK_BASE")" != "NAO_EXISTE" ]; then
  for CHAVE in UrlFila UrlFilaMortas; do
    URL=$(saida "$STACK_BASE" $CHAVE)
    aws sqs get-queue-attributes --queue-url "$URL" \
      --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible \
      --query "Attributes.{Fila:'${URL##*/}',Visiveis:ApproximateNumberOfMessages,EmProcessamento:ApproximateNumberOfMessagesNotVisible}" \
      --output table
  done
fi
