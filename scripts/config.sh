# shellcheck shell=bash
# Configuração comum aos scripts (incluído com "source", não executado).
# Qualquer valor pode ser trocado por variável de ambiente antes de rodar,
# por exemplo: NOME_CHAVE="" ./scripts/implantar.sh   (sem SSH)

PROJETO=${PROJETO:-sdp-links}
REGIAO=us-east-1                                  # o Learner Lab só usa esta
STACK_BASE="$PROJETO-base"
STACK_APP="$PROJETO-app"
NOME_CHAVE=${NOME_CHAVE-vockey}                   # par de chaves do Learner Lab
TIPO_INSTANCIA=${TIPO_INSTANCIA:-t3.micro}
INSTANCIAS_ENTRADA=${INSTANCIAS_ENTRADA:-2}
INSTANCIAS_TRABALHO=${INSTANCIAS_TRABALHO:-2}

export AWS_DEFAULT_REGION=$REGIAO AWS_REGION=$REGIAO
export AWS_PAGER=""                               # sem "less" na saída da AWS CLI

hora() { date '+%H:%M:%S'; }

# saida STACK CHAVE -> valor de uma saída (Output) da stack
saida() {
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text
}

# estado_stack STACK -> CREATE_COMPLETE, UPDATE_COMPLETE... ou NAO_EXISTE
estado_stack() {
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].StackStatus" --output text 2>/dev/null || echo NAO_EXISTE
}

checar_credenciais() {
  if ! aws sts get-caller-identity >/dev/null 2>&1; then
    echo "Credenciais da AWS ausentes ou vencidas."
    echo "No Learner Lab: Start Lab > AWS Details > AWS CLI > Show, e cole em ~/.aws/credentials"
    exit 1
  fi
}

instancias() {
  aws ec2 describe-instances \
    --filters "Name=tag:Projeto,Values=$PROJETO" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[].Instances[].{Papel:Tags[?Key==`Papel`]|[0].Value,Id:InstanceId,Zona:Placement.AvailabilityZone,Estado:State.Name,IP:PublicIpAddress,Inicio:LaunchTime}' \
    --output table
}
