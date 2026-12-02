"""Cria, no simulador moto, os mesmos recursos que infra/base.yaml cria na AWS.

Usado por testes/local.sh para rodar o sistema inteiro no computador, sem
conta AWS. Imprime as variáveis de ambiente que os serviços precisam.
"""
import json

import boto3

R = "us-east-1"
ddb = boto3.client("dynamodb", region_name=R)
sqs = boto3.client("sqs", region_name=R)
s3 = boto3.client("s3", region_name=R)

ddb.create_table(
    TableName="sdp-links-verificacoes", BillingMode="PAY_PER_REQUEST",
    AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"},
                          {"AttributeName": "host", "AttributeType": "S"},
                          {"AttributeName": "criado_em", "AttributeType": "S"}],
    KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
    GlobalSecondaryIndexes=[{
        "IndexName": "por-host",
        "KeySchema": [{"AttributeName": "host", "KeyType": "HASH"},
                      {"AttributeName": "criado_em", "KeyType": "RANGE"}],
        "Projection": {"ProjectionType": "ALL"}}])
ddb.create_table(
    TableName="sdp-links-idempotencia", BillingMode="PAY_PER_REQUEST",
    AttributeDefinitions=[{"AttributeName": "chave", "AttributeType": "S"}],
    KeySchema=[{"AttributeName": "chave", "KeyType": "HASH"}])
ddb.create_table(
    TableName="sdp-links-lotes", BillingMode="PAY_PER_REQUEST",
    AttributeDefinitions=[{"AttributeName": "verificacao_id", "AttributeType": "S"},
                          {"AttributeName": "lote", "AttributeType": "N"}],
    KeySchema=[{"AttributeName": "verificacao_id", "KeyType": "HASH"},
               {"AttributeName": "lote", "KeyType": "RANGE"}])

mortas = sqs.create_queue(QueueName="sdp-links-mortas")["QueueUrl"]
arn_mortas = sqs.get_queue_attributes(QueueUrl=mortas, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
fila = sqs.create_queue(QueueName="sdp-links-pedidos", Attributes={
    "VisibilityTimeout": "45", "ReceiveMessageWaitTimeSeconds": "20",
    "RedrivePolicy": json.dumps({"deadLetterTargetArn": arn_mortas, "maxReceiveCount": "5"})})["QueueUrl"]
s3.create_bucket(Bucket="sdp-links-local")

print(f"export URL_FILA={fila}")
print("export BUCKET=sdp-links-local")
print("export TABELA_VERIFICACOES=sdp-links-verificacoes")
print("export TABELA_IDEMPOTENCIA=sdp-links-idempotencia")
print("export TABELA_LOTES=sdp-links-lotes")
