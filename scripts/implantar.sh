#!/usr/bin/env bash
# Cria ou atualiza TODOS os recursos da solução na AWS (R6).
# Pode rodar quantas vezes quiser: o CloudFormation só muda o que mudou.
# Use no início de cada sessão do Learner Lab e sempre que mudar o código.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/config.sh
checar_credenciais
INICIO=$(date +%s)
echo "[$(hora)] ===== Implantação iniciada (conta $(aws sts get-caller-identity --query Account --output text), $REGIAO)"

# ---------------------------------------------------------------- 1. base
echo "[$(hora)] 1/5 Stack base: rede em 2 zonas, fila SQS, tabelas DynamoDB, bucket S3"
aws cloudformation deploy --stack-name "$STACK_BASE" --template-file infra/base.yaml \
  --parameter-overrides Projeto="$PROJETO" --no-fail-on-empty-changeset
BUCKET=$(saida "$STACK_BASE" Bucket)

# ----------------------------------------------------------- 2. código
# O nome do pacote é um resumo (hash) do conteúdo: mesmo código = mesmo nome,
# em qualquer computador. Código novo = nome novo = instâncias trocadas.
echo "[$(hora)] 2/5 Empacotando o código e enviando ao S3"
resumo() {
  local ferramenta="sha256sum"; command -v sha256sum >/dev/null || ferramenta="shasum -a 256"
  find "$@" -type f ! -path '*__pycache__*' | LC_ALL=C sort | xargs $ferramenta | $ferramenta | cut -c1-12
}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
PACOTE="codigo/codigo-$(resumo entrada trabalhador infra/instalar.sh).tar.gz"
PACOTE_PORTAL="codigo/portal-$(resumo portal infra/instalar.sh).tar.gz"
tar czf "$TMP/codigo.tar.gz" --exclude='__pycache__' entrada trabalhador infra/instalar.sh
tar czf "$TMP/portal.tar.gz" --exclude='__pycache__' portal infra/instalar.sh
aws s3 cp "$TMP/codigo.tar.gz" "s3://$BUCKET/$PACOTE" --only-show-errors
aws s3 cp "$TMP/portal.tar.gz" "s3://$BUCKET/$PACOTE_PORTAL" --only-show-errors
echo "        $PACOTE"

# ------------------------------------------------------- 3. parâmetros
echo "[$(hora)] 3/5 Descobrindo imagem (AMI), IP da equipe e chave SSH"
ESTADO=$(estado_stack "$STACK_APP")
if [ "$ESTADO" = "ROLLBACK_COMPLETE" ]; then
  echo "        stack $STACK_APP ficou em ROLLBACK_COMPLETE na última tentativa; removendo antes"
  aws cloudformation delete-stack --stack-name "$STACK_APP"
  aws cloudformation wait stack-delete-complete --stack-name "$STACK_APP"
  ESTADO=NAO_EXISTE
fi
AMI=""
if [ "$ESTADO" != "NAO_EXISTE" ]; then  # mantém a mesma imagem: não troca instâncias à toa
  AMI=$(aws cloudformation describe-stacks --stack-name "$STACK_APP" \
        --query "Stacks[0].Parameters[?ParameterKey=='AmiId'].ParameterValue" --output text)
fi
if [ -z "$AMI" ] || [ "$AMI" = "None" ]; then
  AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
        --query Parameter.Value --output text 2>/dev/null || true)
  if [ -z "$AMI" ]; then
    AMI=$(aws ec2 describe-images --owners amazon \
          --filters "Name=name,Values=al2023-ami-2023.*-x86_64" "Name=state,Values=available" \
          --query 'sort_by(Images,&CreationDate)[-1].ImageId' --output text)
  fi
fi
IP_EQUIPE="${IP_EQUIPE:-$(curl -s --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')/32}"
if [ -n "$NOME_CHAVE" ] && ! aws ec2 describe-key-pairs --key-names "$NOME_CHAVE" >/dev/null 2>&1; then
  echo "        par de chaves '$NOME_CHAVE' não existe; instâncias sem SSH"
  NOME_CHAVE=""
fi
echo "        AMI=$AMI  IP da equipe=$IP_EQUIPE  chave=${NOME_CHAVE:-(nenhuma)}"

# ------------------------------------------------------------- 4. app
echo "[$(hora)] 4/5 Stack app: balanceador, 2 entradas, 2 trabalhadores (zonas a e b), portal de teste"
aws cloudformation deploy --stack-name "$STACK_APP" --template-file infra/app.yaml \
  --no-fail-on-empty-changeset --parameter-overrides \
    Projeto="$PROJETO" StackBase="$STACK_BASE" AmiId="$AMI" TipoInstancia="$TIPO_INSTANCIA" \
    IpEquipe="$IP_EQUIPE" NomeChave="$NOME_CHAVE" PacoteCodigo="$PACOTE" PacotePortal="$PACOTE_PORTAL" \
    InstanciasEntrada="$INSTANCIAS_ENTRADA" InstanciasTrabalho="$INSTANCIAS_TRABALHO"

# ---------------------------------------------- 5. espera ficar saudável
echo "[$(hora)] 5/5 Esperando as instâncias da entrada passarem na verificação de saúde"
GRUPO_ALVO=$(saida "$STACK_APP" GrupoAlvoEntrada)
for _ in $(seq 1 60); do
  SAUDAVEIS=$(aws elbv2 describe-target-health --target-group-arn "$GRUPO_ALVO" \
    --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text)
  [ "$SAUDAVEIS" -ge "$INSTANCIAS_ENTRADA" ] && break
  sleep 10
done
echo "        $SAUDAVEIS de $INSTANCIAS_ENTRADA instâncias da entrada saudáveis"

instancias
API=$(saida "$STACK_APP" UrlApi)
cat <<EOF

[$(hora)] ===== Implantação concluída em $(( ($(date +%s) - INICIO) / 60 )) min $(( ($(date +%s) - INICIO) % 60 )) s
  API e painel ........ $API
  Portal (pedidos) .... $(saida "$STACK_APP" UrlPortalInterna)
  Portal (navegador) .. $(saida "$STACK_APP" UrlPortalPublica)

Os trabalhadores levam 1 a 2 min para instalar depois de criados.
Teste:  python3 cliente/cliente.py enviar --acompanhar
EOF
