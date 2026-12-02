#!/usr/bin/env bash
# Sobe de novo um trabalhador local (a ou b) depois de um teste de falha.
# Uso: testes/reiniciar_trabalhador.sh a
set -euo pipefail
cd "$(dirname "$0")/.."
LETRA=${1:?informe a ou b}
source testes/.local/env.sh
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy || true
cd trabalhador
INSTANCIA="trabalhador-$LETRA@zona-$LETRA" nohup python3 trabalhador.py \
  >>"../testes/.local/trabalhador-$LETRA.log" 2>&1 &
echo $! > "../testes/.local/trabalhador-$LETRA.pid"
echo "trabalhador-$LETRA iniciado (pid $!)"
