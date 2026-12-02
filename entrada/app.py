"""Serviço de entrada: API REST que recebe os pedidos de verificação.

Fica atrás do Application Load Balancer, com uma instância em cada zona.
Responde rápido: grava o pedido, põe uma mensagem na fila e devolve o
número de acompanhamento. Quem faz o trabalho demorado é o serviço de
trabalho.

Rotas:
    POST /verificacoes                 cria um pedido (exige Idempotency-Key)
    GET  /verificacoes/<id>            situação atual (leitura consistente)
    GET  /verificacoes/<id>/relatorio  lista de links quebrados (do S3)
    GET  /verificacoes?portal=<host>   histórico (pode vir alguns s atrasado)
    GET  /saude                        verificação de saúde do balanceador
    GET  /                             painel web
"""
import hashlib
import json
import os
import socket
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse

import boto3
import requests
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, jsonify, request, send_from_directory

REGIAO = os.environ.get("AWS_REGION", "us-east-1")
URL_FILA = os.environ["URL_FILA"]
BUCKET = os.environ["BUCKET"]
TABELA_VERIFICACOES = os.environ["TABELA_VERIFICACOES"]
TABELA_IDEMPOTENCIA = os.environ["TABELA_IDEMPOTENCIA"]
PORTAL_PADRAO = os.environ.get("PORTAL_PADRAO", "")
VALIDADE_CHAVE_S = 24 * 3600   # a chave de idempotência vale por 24 h (TTL)

# Toda chamada ao DynamoDB, SQS e S3: prazo de 2 s para conectar e 5 s para
# responder; até 4 tentativas com espera crescente e aleatória (modo
# "standard" do SDK).
CONFIG_AWS = Config(region_name=REGIAO, connect_timeout=2, read_timeout=5,
                    retries={"max_attempts": 4, "mode": "standard"})
sqs = boto3.client("sqs", config=CONFIG_AWS)
s3 = boto3.client("s3", config=CONFIG_AWS)
dynamodb = boto3.resource("dynamodb", config=CONFIG_AWS)
tabela_verificacoes = dynamodb.Table(TABELA_VERIFICACOES)
tabela_idempotencia = dynamodb.Table(TABELA_IDEMPOTENCIA)


def identificar_instancia():
    if os.environ.get("INSTANCIA"):
        return os.environ["INSTANCIA"]
    base = "http://169.254.169.254/latest"
    try:
        token = requests.put(f"{base}/api/token", timeout=1,
                             headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"}).text
        cab = {"X-aws-ec2-metadata-token": token}
        iid = requests.get(f"{base}/meta-data/instance-id", headers=cab, timeout=1).text
        zona = requests.get(f"{base}/meta-data/placement/availability-zone",
                            headers=cab, timeout=1).text
        return f"{iid}@{zona}"
    except requests.RequestException:
        return f"{socket.gethostname()}@local"


INSTANCIA = identificar_instancia()
app = Flask(__name__, static_folder="static")


def agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def para_json(valor):
    """O DynamoDB devolve números como Decimal; o JSON precisa de int/float."""
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, dict):
        return {k: para_json(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [para_json(v) for v in valor]
    return valor


@app.after_request
def marcar_instancia(resposta):
    # Mostra na demonstração qual instância da entrada respondeu
    resposta.headers["X-Instancia"] = INSTANCIA
    return resposta


@app.errorhandler(ClientError)
@app.errorhandler(BotoCoreError)
def aws_indisponivel(erro):
    # O SDK já tentou 4 vezes. O cliente pode repetir com a mesma chave.
    app.logger.warning("falha na AWS: %s", erro)
    return jsonify(erro="serviço temporariamente indisponível; tente de novo "
                        "com a mesma Idempotency-Key"), 503


def visao(v):
    """Formato da verificação devolvido pela API."""
    v = para_json(v)
    total = v.get("total_lotes")
    feitos = v.get("lotes_concluidos", 0)
    return {
        "id": v["id"],
        "url": v["url"],
        "status": v["status"],
        "criado_em": v["criado_em"],
        "progresso": f"{feitos}/{total} lotes" if total else None,
        "percentual": round(100 * feitos / total) if total else 0,
        "paginas": v.get("total_paginas"),
        "links_testados": v.get("total_links", 0),
        "links_quebrados": v.get("links_quebrados", 0),
        "total_lotes": total,
        "lotes_em_andamento": v.get("em_andamento", {}),
        "lotes_feitos": v.get("lotes_feitos", {}),
        "lotes_por_instancia": v.get("concluidos_por", {}),
        "concluido_em": v.get("concluido_em"),
        "duracao_s": v.get("duracao_s"),
        "erro": v.get("erro"),
        "links": {"situacao": f"/verificacoes/{v['id']}",
                  "relatorio": f"/verificacoes/{v['id']}/relatorio"},
    }


def enfileirar(vid):
    sqs.send_message(QueueUrl=URL_FILA,
                     MessageBody=json.dumps({"tipo": "mapear", "verificacao_id": vid}))


@app.post("/verificacoes")
def criar_verificacao():
    chave = request.headers.get("Idempotency-Key", "").strip()
    if not chave or len(chave) > 128:
        return jsonify(erro="envie o cabeçalho Idempotency-Key (até 128 caracteres)"), 400

    url = str((request.get_json(silent=True) or {}).get("url", "")).strip()
    partes = urlparse(url)
    if partes.scheme not in ("http", "https") or not partes.netloc:
        return jsonify(erro="informe {\"url\": \"http://...\"} com o endereço do portal"), 400

    # Resumo do corpo: a mesma chave com um corpo diferente é um erro do cliente
    hash_corpo = hashlib.sha256(url.encode()).hexdigest()
    vid = str(uuid.uuid4())
    criado = agora()

    # Transação: grava a chave e a verificação juntas. A condição
    # attribute_not_exists(chave) faz o papel da restrição UNIQUE do SQL:
    # dois pedidos com a mesma chave, mesmo simultâneos, não criam duas
    # verificações.
    try:
        dynamodb.meta.client.transact_write_items(TransactItems=[
            {"Put": {"TableName": TABELA_IDEMPOTENCIA,
                     "Item": {"chave": chave, "verificacao_id": vid, "hash_corpo": hash_corpo,
                              "criado_em": criado,
                              "expira_em": int(time.time()) + VALIDADE_CHAVE_S},
                     "ConditionExpression": "attribute_not_exists(chave)"}},
            {"Put": {"TableName": TABELA_VERIFICACOES,
                     "Item": {"id": vid, "url": url, "host": partes.netloc, "status": "NA_FILA",
                              "criado_em": criado, "atualizado_em": criado,
                              "em_andamento": {}, "concluidos_por": {}, "lotes_feitos": {}},
                     "ConditionExpression": "attribute_not_exists(id)"}},
        ])
    except ClientError as e:
        motivos = [m.get("Code") for m in e.response.get("CancellationReasons", [])]
        if not (motivos and motivos[0] == "ConditionalCheckFailed"):
            raise
        return pedido_repetido(chave, hash_corpo)

    enfileirar(vid)
    app.logger.info("verificação %s criada para %s", vid, url)
    v = tabela_verificacoes.get_item(Key={"id": vid}, ConsistentRead=True)["Item"]
    return jsonify(visao(v) | {"repetido": False}), 201


def pedido_repetido(chave, hash_corpo):
    """Mesma Idempotency-Key: devolve a verificação que já existe."""
    registro = tabela_idempotencia.get_item(Key={"chave": chave}, ConsistentRead=True)["Item"]
    if registro["hash_corpo"] != hash_corpo:
        return jsonify(erro="esta Idempotency-Key já foi usada com outro endereço"), 422
    v = tabela_verificacoes.get_item(Key={"id": registro["verificacao_id"]},
                                     ConsistentRead=True)["Item"]
    if v["status"] == "NA_FILA":
        # A primeira chamada pode ter gravado o pedido e falhado antes de
        # enfileirar. Reenviar é seguro: "mapear" repetido não duplica nada.
        enfileirar(v["id"])
    return jsonify(visao(v) | {"repetido": True}), 200


@app.get("/verificacoes/<vid>")
def consultar(vid):
    # Situação do pedido em andamento: precisa da versão mais recente,
    # então a leitura é consistente (vai à cópia principal).
    v = tabela_verificacoes.get_item(Key={"id": vid}, ConsistentRead=True).get("Item")
    if v is None:
        return jsonify(erro="verificação não encontrada"), 404
    return jsonify(visao(v) | {"leitura": "consistente"})


@app.get("/verificacoes/<vid>/relatorio")
def relatorio(vid):
    v = tabela_verificacoes.get_item(Key={"id": vid}, ConsistentRead=True).get("Item")
    if v is None:
        return jsonify(erro="verificação não encontrada"), 404
    if v["status"] != "CONCLUIDA":
        return jsonify(erro="verificação ainda não concluída", status=v["status"]), 409
    objeto = s3.get_object(Bucket=BUCKET, Key=v["relatorio"])
    return app.response_class(objeto["Body"].read(), mimetype="application/json")


@app.get("/verificacoes")
def historico():
    """Histórico de verificações anteriores. Pode vir alguns segundos
    desatualizado: o índice secundário (GSI) e o Scan usam leitura
    eventualmente consistente."""
    portal = request.args.get("portal", "").strip()
    limite = min(request.args.get("limite", 20, type=int), 100)
    if portal:
        host = urlparse(portal).netloc or portal
        itens = tabela_verificacoes.query(IndexName="por-host",
                                          KeyConditionExpression=Key("host").eq(host),
                                          ScanIndexForward=False, Limit=limite)["Items"]
    else:
        itens = tabela_verificacoes.scan(Limit=500)["Items"]
        itens = sorted(itens, key=lambda v: v["criado_em"], reverse=True)[:limite]
    return jsonify(leitura="eventual (pode estar alguns segundos atrasada)",
                   verificacoes=[visao(v) for v in itens])


@app.get("/saude")
def saude():
    # Responde 200 se o processo está de pé. Não consulta o banco de
    # propósito: uma instabilidade no DynamoDB não deve tirar as duas
    # instâncias do balanceador ao mesmo tempo.
    return jsonify(status="ok", instancia=INSTANCIA)


@app.get("/config")
def config():
    return jsonify(portal_padrao=PORTAL_PADRAO, instancia=INSTANCIA)


@app.get("/")
def painel():
    return send_from_directory(app.static_folder, "painel.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORTA", "8080")), threaded=True)
