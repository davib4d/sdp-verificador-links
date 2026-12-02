"""Serviço de trabalho: retira mensagens da fila SQS e executa a verificação.

Há dois tipos de mensagem:

  "mapear"  descobre as páginas do portal, divide em lotes e põe uma mensagem
            por lote na fila (assim as várias instâncias dividem o pedido);
  "lote"    testa os links de um lote de páginas, uma página por thread.

Regras que garantem "sem perda e sem duplicação" (R5):

  1. A mensagem só é apagada da fila DEPOIS que o resultado foi gravado.
     Se a instância morrer antes, a mensagem volta para a fila.
  2. Enquanto processa, o trabalhador renova o tempo de invisibilidade da
     mensagem (heartbeat). Se a instância morrer, a renovação para e a
     mensagem fica visível para a outra instância em até VISIBILIDADE s.
  3. Ao receber SIGTERM (instância sendo encerrada), devolve a mensagem atual
     à fila na hora (invisibilidade 0) em vez de esperar.
  4. A conclusão de um lote é uma transação condicional no DynamoDB: só vale
     se o lote ainda está PENDENTE. Uma mensagem repetida não conta duas vezes.
"""
import json
import logging
import os
import signal
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal

import boto3
import requests
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

import verificador

REGIAO = os.environ.get("AWS_REGION", "us-east-1")
URL_FILA = os.environ["URL_FILA"]
BUCKET = os.environ["BUCKET"]
TABELA_VERIFICACOES = os.environ["TABELA_VERIFICACOES"]
TABELA_LOTES = os.environ["TABELA_LOTES"]
TAMANHO_LOTE = int(os.environ.get("TAMANHO_LOTE", "10"))       # páginas por mensagem
THREADS = int(os.environ.get("THREADS", "10"))                 # páginas ao mesmo tempo
VISIBILIDADE = int(os.environ.get("VISIBILIDADE", "45"))       # s
INTERVALO_HEARTBEAT = int(os.environ.get("INTERVALO_HEARTBEAT", "15"))  # s

# Chamadas ao DynamoDB e ao S3: prazo de 2 s para conectar e 10 s para
# responder; até 4 tentativas com espera crescente e aleatória (modo
# "standard" do SDK: 1ª espera até 1 s, depois até 2 s, 4 s...).
CONFIG_AWS = Config(region_name=REGIAO, connect_timeout=2, read_timeout=10,
                    retries={"max_attempts": 4, "mode": "standard"})
# A leitura da fila espera até 20 s por mensagem (long polling); o prazo de
# resposta precisa ser maior que isso.
CONFIG_SQS = Config(region_name=REGIAO, connect_timeout=2, read_timeout=25,
                    retries={"max_attempts": 4, "mode": "standard"})

sqs = boto3.client("sqs", config=CONFIG_SQS)
sqs_encerramento = boto3.client("sqs", config=CONFIG_SQS)  # usado só no SIGTERM
s3 = boto3.client("s3", config=CONFIG_AWS)
dynamodb = boto3.resource("dynamodb", config=CONFIG_AWS)
tabela_verificacoes = dynamodb.Table(TABELA_VERIFICACOES)
tabela_lotes = dynamodb.Table(TABELA_LOTES)


def identificar_instancia():
    """'i-0abc...@us-east-1a', lido do serviço de metadados da EC2 (IMDSv2)."""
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
logging.basicConfig(level=logging.INFO, format=f"%(asctime)s [{INSTANCIA}] %(message)s")
logging.getLogger("botocore").setLevel(logging.WARNING)
log = logging.getLogger("trabalhador")


def agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def falhou_condicao(erro):
    return erro.response["Error"]["Code"] == "ConditionalCheckFailedException"


# --------------------------------------------------------------------------
# Heartbeat: mantém a mensagem invisível enquanto esta instância trabalha
# --------------------------------------------------------------------------
class Heartbeat(threading.Thread):
    def __init__(self, recibo):
        super().__init__(daemon=True)
        self.recibo = recibo
        self._parar = threading.Event()

    def run(self):
        while not self._parar.wait(INTERVALO_HEARTBEAT):
            try:
                sqs.change_message_visibility(QueueUrl=URL_FILA, ReceiptHandle=self.recibo,
                                              VisibilityTimeout=VISIBILIDADE)
            except (ClientError, BotoCoreError) as e:
                log.warning("heartbeat falhou: %s", e)

    def parar(self):
        self._parar.set()
        self.join()


# --------------------------------------------------------------------------
# Acesso aos dados
# --------------------------------------------------------------------------
def ler_verificacao(vid):
    # ConsistentRead=True: lê a versão mais recente (vai à cópia principal)
    return tabela_verificacoes.get_item(Key={"id": vid}, ConsistentRead=True).get("Item")


def ler_lotes(vid):
    itens, kwargs = [], {"KeyConditionExpression": Key("verificacao_id").eq(vid),
                         "ConsistentRead": True}
    while True:
        r = tabela_lotes.query(**kwargs)
        itens += r["Items"]
        if "LastEvaluatedKey" not in r:
            return itens
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def enviar_lotes(vid, numeros):
    """Põe uma mensagem por lote na fila (em grupos de 10, limite do SQS)."""
    for i in range(0, len(numeros), 10):
        entradas = [{"Id": str(n), "MessageBody": json.dumps(
            {"tipo": "lote", "verificacao_id": vid, "lote": int(n)})} for n in numeros[i:i + 10]]
        r = sqs.send_message_batch(QueueUrl=URL_FILA, Entries=entradas)
        if r.get("Failed"):
            raise RuntimeError(f"falha ao enfileirar lotes: {r['Failed']}")


def marcar_erro(vid, motivo):
    tabela_verificacoes.update_item(
        Key={"id": vid},
        UpdateExpression="SET #s = :erro, erro = :m, atualizado_em = :t",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":erro": "ERRO", ":m": motivo, ":t": agora()})


# --------------------------------------------------------------------------
# Mensagem "mapear"
# --------------------------------------------------------------------------
def mapear(vid):
    v = ler_verificacao(vid)
    if v is None:
        log.warning("verificação %s não existe; mensagem descartada", vid)
        return
    if v["status"] in ("CONCLUIDA", "ERRO"):
        return

    if "total_lotes" not in v:
        try:  # só avança NA_FILA -> MAPEANDO; nunca volta um status para trás
            tabela_verificacoes.update_item(
                Key={"id": vid}, UpdateExpression="SET #s = :m, atualizado_em = :t",
                ConditionExpression="#s = :fila",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":m": "MAPEANDO", ":fila": "NA_FILA", ":t": agora()})
        except ClientError as e:
            if not falhou_condicao(e):
                raise

        paginas, origem = verificador.descobrir_paginas(v["url"])
        if not paginas:
            marcar_erro(vid, "nenhuma página encontrada no portal")
            log.info("verificação %s: nenhuma página encontrada", vid)
            return

        lotes = [paginas[i:i + TAMANHO_LOTE] for i in range(0, len(paginas), TAMANHO_LOTE)]
        for n, paginas_do_lote in enumerate(lotes):
            try:  # condição: só cria se ainda não existe (mensagem repetida)
                tabela_lotes.put_item(
                    Item={"verificacao_id": vid, "lote": n, "paginas": paginas_do_lote,
                          "status": "PENDENTE"},
                    ConditionExpression="attribute_not_exists(lote)")
            except ClientError as e:
                if not falhou_condicao(e):
                    raise
        try:
            tabela_verificacoes.update_item(
                Key={"id": vid},
                UpdateExpression="SET total_lotes = :n, total_paginas = :p, origem_paginas = :o, "
                                 "#s = :proc, inicio_processamento = :t, atualizado_em = :t",
                ConditionExpression="attribute_not_exists(total_lotes)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":n": len(lotes), ":p": len(paginas), ":o": origem,
                                           ":proc": "PROCESSANDO", ":t": agora()})
        except ClientError as e:
            if not falhou_condicao(e):
                raise
        log.info("mapeou %s: %d páginas (%s) em %d lotes", vid, len(paginas), origem, len(lotes))

    # Envia (ou reenvia, se esta mensagem for repetida) os lotes pendentes.
    # Lote repetido na fila não causa problema: a conclusão é condicional.
    pendentes = sorted(int(l["lote"]) for l in ler_lotes(vid) if l["status"] == "PENDENTE")
    enviar_lotes(vid, pendentes)


# --------------------------------------------------------------------------
# Mensagem "lote"
# --------------------------------------------------------------------------
def registrar_andamento(vid, n, recebimento):
    """Anota na verificação qual instância está com o lote (aparece no status)."""
    try:
        tabela_verificacoes.update_item(
            Key={"id": vid}, UpdateExpression="SET em_andamento.#l = :info",
            ExpressionAttributeNames={"#l": str(n)},
            ExpressionAttributeValues={":info": {"instancia": INSTANCIA, "desde": agora(),
                                                 "recebimento": recebimento}})
    except (ClientError, BotoCoreError) as e:
        log.warning("não registrou andamento do lote %d: %s", n, e)  # só informativo


def resumir(paginas):
    quebrados, resumo_paginas, total = [], [], 0
    for p in paginas:
        resumo_paginas.append({"pagina": p["pagina"], "ok": p["ok"], "status": p["status"],
                               "erro": p["erro"], "links": len(p["links"]), "ms": p["ms"]})
        total += len(p["links"])
        for l in p["links"]:
            if not l["ok"]:
                quebrados.append({"pagina": p["pagina"], "link": l["url"], "status": l["status"],
                                  "erro": l["erro"], "tentativas": l["tentativas"],
                                  "motivo": f"HTTP {l['status']}" if l["status"] else l["erro"]})
    return quebrados, resumo_paginas, total


def concluir_lote(vid, n, chave, total_links, n_quebrados, duracao_ms):
    """Transação: marca o lote como CONCLUIDO e soma os contadores da
    verificação. As duas escritas acontecem juntas ou nenhuma acontece.
    Devolve False se o lote já tinha sido concluído (mensagem repetida)."""
    itens = [
        {"Update": {
            "TableName": TABELA_LOTES,
            "Key": {"verificacao_id": vid, "lote": n},
            "UpdateExpression": "SET #s = :c, concluido_por = :i, concluido_em = :t, "
                                "duracao_ms = :ms, resultado = :k, links = :tl, quebrados = :q",
            "ConditionExpression": "#s = :p",          # só se ainda estiver PENDENTE
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":c": "CONCLUIDO", ":p": "PENDENTE", ":i": INSTANCIA,
                                          ":t": agora(), ":ms": duracao_ms, ":k": chave,
                                          ":tl": total_links, ":q": n_quebrados}}},
        {"Update": {
            "TableName": TABELA_VERIFICACOES,
            "Key": {"id": vid},
            "UpdateExpression": "ADD lotes_concluidos :um, total_links :tl, links_quebrados :q "
                                "SET concluidos_por.#inst = if_not_exists(concluidos_por.#inst, :zero) + :um, "
                                "lotes_feitos.#lote = :i, atualizado_em = :t REMOVE em_andamento.#lote",
            "ExpressionAttributeNames": {"#inst": INSTANCIA, "#lote": str(n)},
            "ExpressionAttributeValues": {":um": 1, ":zero": 0, ":tl": total_links,
                                          ":q": n_quebrados, ":t": agora(), ":i": INSTANCIA}}},
    ]
    for tentativa in range(5):
        try:
            dynamodb.meta.client.transact_write_items(TransactItems=itens)
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            motivos = [m.get("Code") for m in e.response.get("CancellationReasons", [])]
            if motivos and motivos[0] == "ConditionalCheckFailed":
                return False                       # lote já concluído: não soma de novo
            # Conflito com outra transação na mesma verificação (duas instâncias
            # concluindo lotes ao mesmo tempo): espera e tenta de novo.
            time.sleep(0.2 * 2 ** tentativa)
    raise RuntimeError(f"transação do lote {n} não concluiu depois de 5 tentativas")


def processar_lote(vid, n, recebimento):
    lote = tabela_lotes.get_item(Key={"verificacao_id": vid, "lote": n},
                                 ConsistentRead=True).get("Item")
    if lote is None:
        log.warning("lote %d de %s não existe; mensagem descartada", n, vid)
        return
    if lote["status"] == "CONCLUIDO":
        log.info("lote %d de %s já concluído por %s: mensagem repetida descartada",
                 n, vid, lote.get("concluido_por"))
        finalizar_se_completo(vid)
        return

    log.info("processa lote %d de %s (%d páginas, recebimento nº %d)",
             n, vid, len(lote["paginas"]), recebimento)
    registrar_andamento(vid, n, recebimento)

    inicio = time.monotonic()
    with ThreadPoolExecutor(max_workers=THREADS) as pool:   # uma página por thread
        paginas = list(pool.map(verificador.processar_pagina, lote["paginas"]))
    duracao_ms = int((time.monotonic() - inicio) * 1000)

    quebrados, resumo_paginas, total_links = resumir(paginas)
    chave = f"resultados/{vid}/lote-{n:04d}.json"
    # Chave fixa por lote: se o lote for refeito, o arquivo é sobrescrito
    # com o mesmo conteúdo, sem criar um segundo resultado.
    s3.put_object(Bucket=BUCKET, Key=chave, ContentType="application/json",
                  Body=json.dumps({"verificacao_id": vid, "lote": n, "instancia": INSTANCIA,
                                   "duracao_ms": duracao_ms, "links_testados": total_links,
                                   "paginas": resumo_paginas, "quebrados": quebrados},
                                  ensure_ascii=False).encode())

    if concluir_lote(vid, n, chave, total_links, len(quebrados), duracao_ms):
        log.info("concluiu lote %d de %s: %d links, %d quebrados, %d ms",
                 n, vid, total_links, len(quebrados), duracao_ms)
    else:
        log.info("lote %d de %s foi concluído por outra instância antes; "
                 "resultado desta não foi contado", n, vid)
    finalizar_se_completo(vid)


def finalizar_se_completo(vid):
    """Se todos os lotes terminaram, junta os resultados no relatório final.
    Pode rodar mais de uma vez (em duas instâncias ou numa mensagem
    repetida): o relatório é o mesmo e a mudança de status é condicional."""
    v = ler_verificacao(vid)
    if not v or v["status"] != "PROCESSANDO" or v.get("lotes_concluidos", 0) < v["total_lotes"]:
        return

    quebrados, paginas_com_erro, por_motivo, lotes_info = [], [], {}, []
    for lote in sorted(ler_lotes(vid), key=lambda l: int(l["lote"])):
        dados = json.loads(s3.get_object(Bucket=BUCKET, Key=lote["resultado"])["Body"].read())
        quebrados += dados["quebrados"]
        paginas_com_erro += [p for p in dados["paginas"] if not p["ok"]]
        lotes_info.append({"lote": int(lote["lote"]), "concluido_por": lote["concluido_por"],
                           "duracao_ms": int(lote["duracao_ms"])})
    for q in quebrados:
        por_motivo[q["motivo"]] = por_motivo.get(q["motivo"], 0) + 1

    criado = datetime.fromisoformat(v["criado_em"])
    duracao_s = round((datetime.now(timezone.utc) - criado).total_seconds(), 1)
    relatorio = {
        "verificacao_id": vid,
        "url": v["url"],
        "criado_em": v["criado_em"],
        "concluido_em": agora(),
        "duracao_s": duracao_s,
        "resumo": {"paginas": int(v["total_paginas"]), "links_testados": int(v["total_links"]),
                   "links_quebrados": len(quebrados), "por_motivo": por_motivo,
                   "lotes": int(v["total_lotes"]),
                   "lotes_por_instancia": {k: int(c) for k, c in v["concluidos_por"].items()}},
        "lotes": lotes_info,
        "paginas_com_erro": paginas_com_erro,
        "quebrados": quebrados,
    }
    chave = f"relatorios/{vid}.json"
    s3.put_object(Bucket=BUCKET, Key=chave, ContentType="application/json",
                  Body=json.dumps(relatorio, ensure_ascii=False, indent=1).encode())
    try:
        tabela_verificacoes.update_item(
            Key={"id": vid},
            UpdateExpression="SET #s = :c, relatorio = :k, concluido_em = :t, duracao_s = :d, "
                             "consolidado_por = :i, em_andamento = :vazio, atualizado_em = :t",
            ConditionExpression="#s = :p",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":c": "CONCLUIDA", ":p": "PROCESSANDO", ":k": chave,
                                       ":t": agora(), ":d": Decimal(str(duracao_s)), ":i": INSTANCIA,
                                       ":vazio": {}})
        log.info("verificação %s CONCLUÍDA em %.1f s: %d links, %d quebrados",
                 vid, duracao_s, int(v["total_links"]), len(quebrados))
    except ClientError as e:
        if not falhou_condicao(e):
            raise


# --------------------------------------------------------------------------
# Laço principal
# --------------------------------------------------------------------------
mensagem_atual = None


def ao_receber_sigterm(_sinal, _quadro):
    """Instância sendo encerrada: devolve a mensagem atual para a fila agora
    (invisibilidade 0), para a outra instância pegar sem esperar o prazo."""
    if mensagem_atual is not None:
        try:
            sqs_encerramento.change_message_visibility(
                QueueUrl=URL_FILA, ReceiptHandle=mensagem_atual["ReceiptHandle"],
                VisibilityTimeout=0)
            log.info("SIGTERM: mensagem devolvida à fila")
        except (ClientError, BotoCoreError) as e:
            log.warning("SIGTERM: não devolveu a mensagem (%s); ela volta sozinha em até %d s",
                        e, VISIBILIDADE)
    log.info("encerrando")
    logging.shutdown()
    os._exit(0)


def tratar(mensagem):
    global mensagem_atual
    corpo = json.loads(mensagem["Body"])
    recebimento = int(mensagem.get("Attributes", {}).get("ApproximateReceiveCount", 1))
    mensagem_atual = mensagem
    heartbeat = Heartbeat(mensagem["ReceiptHandle"])
    heartbeat.start()
    try:
        if corpo.get("tipo") == "mapear":
            mapear(corpo["verificacao_id"])
        elif corpo.get("tipo") == "lote":
            processar_lote(corpo["verificacao_id"], int(corpo["lote"]), recebimento)
        else:
            log.warning("mensagem de tipo desconhecido descartada: %s", corpo)
        concluiu = True
    except Exception:
        # Não apaga: a mensagem volta para a fila e é tentada de novo. Depois
        # de 5 recebimentos, o SQS a move para a fila de mensagens mortas.
        log.exception("erro ao tratar mensagem %s", corpo)
        concluiu = False
    finally:
        heartbeat.parar()

    if concluiu:  # Regra 1: só apaga depois de gravar o resultado
        sqs.delete_message(QueueUrl=URL_FILA, ReceiptHandle=mensagem["ReceiptHandle"])
    mensagem_atual = None


def main():
    signal.signal(signal.SIGTERM, ao_receber_sigterm)
    signal.signal(signal.SIGINT, ao_receber_sigterm)
    log.info("trabalhador iniciado: %d threads, lotes de %d páginas, invisibilidade %d s",
             THREADS, TAMANHO_LOTE, VISIBILIDADE)
    falhas_seguidas = 0
    while True:
        try:
            r = sqs.receive_message(QueueUrl=URL_FILA, MaxNumberOfMessages=1,
                                    WaitTimeSeconds=20,
                                    AttributeNames=["ApproximateReceiveCount"])
            falhas_seguidas = 0
        except (ClientError, BotoCoreError) as e:
            falhas_seguidas += 1
            espera = min(30, 2 ** falhas_seguidas)
            log.warning("fila indisponível (%s); nova tentativa em %d s", e, espera)
            time.sleep(espera)
            continue
        for mensagem in r.get("Messages", []):
            tratar(mensagem)


if __name__ == "__main__":
    main()
