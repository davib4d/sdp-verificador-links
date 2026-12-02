#!/usr/bin/env bash
# Sobe o sistema inteiro no computador, sem AWS, para testar o código:
#   - moto (simulador de DynamoDB, SQS e S3) na porta 5555
#   - portal de teste na porta 8099
#   - serviço de entrada na porta 8080
#   - dois trabalhadores (fingindo estar nas zonas a e b)
# Os logs ficam em testes/.local/*.log. Ctrl+C encerra tudo.
#
# Pré-requisito: pip install -r testes/requirements.txt
set -euo pipefail
cd "$(dirname "$0")/.."
RAIZ=$(pwd)
TMP="$RAIZ/testes/.local"
rm -rf "$TMP" && mkdir -p "$TMP"

# Credenciais falsas: só o simulador as recebe
export AWS_ACCESS_KEY_ID=falsa-simulador AWS_SECRET_ACCESS_KEY=falsa-simulador AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export AWS_ENDPOINT_URL=http://127.0.0.1:5555
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy || true

PIDS=()
encerrar() { echo; echo "Encerrando..."; kill "${PIDS[@]}" 2>/dev/null || true; }
trap encerrar EXIT

moto_server -p 5555 >"$TMP/moto.log" 2>&1 & PIDS+=($!)
for _ in $(seq 30); do curl -s -o /dev/null http://127.0.0.1:5555 && break; sleep 0.5; done
python3 testes/criar_recursos_locais.py > "$TMP/env.sh"
cat >> "$TMP/env.sh" <<EOF
export AWS_ACCESS_KEY_ID=falsa-simulador AWS_SECRET_ACCESS_KEY=falsa-simulador AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export AWS_ENDPOINT_URL=$AWS_ENDPOINT_URL NO_PROXY=127.0.0.1,localhost
export API_URL=http://127.0.0.1:8080 PORTAL_URL=http://127.0.0.1:8099/ GABARITO_URL=http://127.0.0.1:8099/gabarito.json
EOF
source "$TMP/env.sh"

python3 portal/gerar_portal.py --saida "$TMP/site"
python3 portal/servidor.py --site "$TMP/site" --porta 8099 >"$TMP/portal.log" 2>&1 & PIDS+=($!)

export PORTAL_PADRAO=http://127.0.0.1:8099/
(cd entrada && INSTANCIA=entrada-local@zona-a python3 app.py >"$TMP/entrada.log" 2>&1) & PIDS+=($!)
(cd trabalhador && INSTANCIA=trabalhador-a@zona-a exec python3 trabalhador.py >"$TMP/trabalhador-a.log" 2>&1) & PIDS+=($!)
echo $! > "$TMP/trabalhador-a.pid"
(cd trabalhador && INSTANCIA=trabalhador-b@zona-b exec python3 trabalhador.py >"$TMP/trabalhador-b.log" 2>&1) & PIDS+=($!)
echo $! > "$TMP/trabalhador-b.pid"

for _ in $(seq 30); do curl -s -o /dev/null http://127.0.0.1:8080/saude && break; sleep 0.5; done
cat <<EOF

Sistema local no ar.
  Painel:     http://127.0.0.1:8080/
  Portal:     http://127.0.0.1:8099/
  Logs:       tail -f testes/.local/trabalhador-*.log

Em outro terminal:
  source testes/.local/env.sh
  python3 cliente/cliente.py enviar --acompanhar
  python3 cliente/cliente.py duplicado
  kill -9 \$(cat testes/.local/trabalhador-a.pid)    # queda brusca de uma instância
  kill -TERM \$(cat testes/.local/trabalhador-a.pid) # encerramento normal (devolve a mensagem)
  testes/reiniciar_trabalhador.sh a                 # sobe o trabalhador de novo

Ctrl+C para encerrar.
EOF
wait
