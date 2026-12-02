#!/bin/bash
# Roda DENTRO da instância EC2, chamado pelo user data na primeira
# inicialização. Instala o Python e registra o serviço pedido no systemd,
# que o mantém rodando (e o reinicia se o processo cair).
#
# Uso: bash infra/instalar.sh entrada|trabalhador|portal
set -euxo pipefail
PAPEL=$1
RAIZ=/opt/sdp-links

for _ in 1 2 3 4 5; do dnf install -y python3.11 python3.11-pip && break || sleep 10; done

if [ "$PAPEL" != "portal" ]; then
  python3.11 -m venv "$RAIZ/venv"
  for _ in 1 2 3 4 5; do
    "$RAIZ/venv/bin/pip" install -q -r "$RAIZ/$PAPEL/requirements.txt" && break || sleep 10
  done
fi

case "$PAPEL" in
  entrada)
    DIR="$RAIZ/entrada"
    CMD="$RAIZ/venv/bin/gunicorn --workers 2 --threads 8 --bind 0.0.0.0:8080 --access-logfile - app:app" ;;
  trabalhador)
    DIR="$RAIZ/trabalhador"
    CMD="$RAIZ/venv/bin/python -u trabalhador.py" ;;
  portal)
    python3.11 "$RAIZ/portal/gerar_portal.py" --saida "$RAIZ/site"
    DIR="$RAIZ/portal"
    CMD="/usr/bin/python3.11 -u servidor.py --site $RAIZ/site --porta 80" ;;
  *) echo "papel desconhecido: $PAPEL"; exit 1 ;;
esac

cat > "/etc/systemd/system/sdp-$PAPEL.service" <<EOF
[Unit]
Description=Verificador de links - $PAPEL
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/sdp-links.env
WorkingDirectory=$DIR
ExecStart=$CMD
Restart=always
RestartSec=3
TimeoutStopSec=15

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now "sdp-$PAPEL"
echo "sdp-$PAPEL instalado"
