"""Cliente de linha de comando do verificador de links (usado na demonstração).

É o "chamador" da API: toda chamada tem prazo de espera de 3 s, até 4
tentativas e espera crescente entre elas (0,5; 1; 2 s). O pedido de
verificação leva uma Idempotency-Key gerada uma vez por pedido.

Se --api não for informado, o endereço do balanceador é lido das saídas da
stack do CloudFormation (precisa da AWS CLI configurada). O mesmo vale para
o endereço do portal de teste.

Comandos:
    python cliente.py enviar [URL] [--chave K] [--acompanhar]
    python cliente.py duplicado [URL]       mesmo pedido 2x, mesma chave
    python cliente.py status ID [--acompanhar]
    python cliente.py relatorio ID [--conferir]
    python cliente.py historico [--portal HOST]
    python cliente.py medir [URL]           tempo total de uma verificação
    python cliente.py falha [URL] [--automatico]   teste de falha (R5)
"""
import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime
from urllib.parse import urlparse

import requests

PRAZO_S = 3
TENTATIVAS = 4
STACK_APP = os.environ.get("STACK_APP", "sdp-links-app")
REGIAO = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))


def hora():
    return datetime.now().strftime("%H:%M:%S")


def saida_da_stack(chave):
    """Lê uma saída (Output) da stack da aplicação pela AWS CLI."""
    try:
        r = subprocess.run(
            ["aws", "cloudformation", "describe-stacks", "--stack-name", STACK_APP,
             "--region", REGIAO, "--query", f"Stacks[0].Outputs[?OutputKey=='{chave}'].OutputValue",
             "--output", "text"], capture_output=True, text=True, timeout=30)
        valor = r.stdout.strip()
        return valor if r.returncode == 0 and valor and valor != "None" else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/")

    def chamar(self, metodo, caminho, **kwargs):
        """Prazo de espera + novas tentativas com espera crescente."""
        for tentativa in range(TENTATIVAS):
            try:
                r = requests.request(metodo, self.base + caminho, timeout=PRAZO_S, **kwargs)
                if r.status_code < 500:
                    return r
                motivo = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                motivo = type(e).__name__
            if tentativa < TENTATIVAS - 1:
                espera = 0.5 * 2 ** tentativa
                print(f"  [{hora()}] {motivo}; nova tentativa em {espera:g} s", file=sys.stderr)
                time.sleep(espera)
        sys.exit(f"Serviço indisponível depois de {TENTATIVAS} tentativas ({motivo})")

    def criar(self, url, chave):
        return self.chamar("POST", "/verificacoes", json={"url": url},
                           headers={"Idempotency-Key": chave})

    def situacao(self, vid):
        r = self.chamar("GET", f"/verificacoes/{vid}")
        if r.status_code != 200:
            sys.exit(f"Erro {r.status_code}: {r.text}")
        return r.json()


def imprimir_criacao(r, chave):
    corpo = r.json()
    if r.status_code >= 400:
        sys.exit(f"Erro {r.status_code}: {corpo.get('erro')}")
    tipo = "REPETIDO (mesmo id, nada novo criado)" if corpo.get("repetido") else "CRIADO"
    print(f"[{hora()}] HTTP {r.status_code} {tipo}")
    print(f"    id={corpo['id']}  status={corpo['status']}")
    print(f"    Idempotency-Key={chave}  entrada={r.headers.get('X-Instancia')}")
    return corpo


def linha_situacao(v):
    andamento = ", ".join(f"lote {l}→{i['instancia']}" + (f" (recebimento {i['recebimento']})"
                                                           if int(i["recebimento"]) > 1 else "")
                          for l, i in sorted(v["lotes_em_andamento"].items(), key=lambda x: int(x[0])))
    return (f"[{hora()}] {v['status']:<11} {v['progresso'] or '-':>11}  "
            f"links={v['links_testados']:>4}  quebrados={v['links_quebrados']:>3}  "
            f"{andamento}")


def acompanhar(api, vid, intervalo=2):
    while True:
        v = api.situacao(vid)
        print(linha_situacao(v), flush=True)
        if v["status"] in ("CONCLUIDA", "ERRO"):
            return v
        time.sleep(intervalo)


def resumo_final(v):
    print(f"\nStatus: {v['status']}   duração: {v['duracao_s']} s")
    print(f"Links testados: {v['links_testados']}   quebrados: {v['links_quebrados']}")
    print("Lotes concluídos por instância:")
    for inst, n in sorted(v["lotes_por_instancia"].items()):
        print(f"    {inst}: {n}")


def conferir_gabarito(relatorio, url_gabarito):
    """Compara os links quebrados encontrados com o gabarito do portal."""
    gab = requests.get(url_gabarito, timeout=10).json()

    def norm(url):
        p = urlparse(url)
        caminho = p.path + (f"?{p.query}" if p.query else "")
        return url if p.hostname and p.hostname.endswith(".invalid") else caminho

    esperado = {(q["pagina"], norm(q["link"])) for q in gab["quebrados"]}
    achado = {(urlparse(q["pagina"]).path, norm(q["link"])) for q in relatorio["quebrados"]}
    print(f"\nGabarito: {gab['total_links']} links, {gab['total_quebrados']} quebrados")
    print(f"Sistema : {relatorio['resumo']['links_testados']} links, "
          f"{relatorio['resumo']['links_quebrados']} quebrados")
    faltando, sobrando = esperado - achado, achado - esperado
    if not faltando and not sobrando and relatorio["resumo"]["links_testados"] == gab["total_links"]:
        print("CONFERE: mesmos links quebrados do gabarito, nenhum contado duas vezes.")
        return True
    print(f"DIFERENÇA: {len(faltando)} não encontrados, {len(sobrando)} a mais")
    for x in list(faltando)[:10]:
        print("   faltou:", x)
    for x in list(sobrando)[:10]:
        print("   sobrou:", x)
    return False


# ------------------------------------------------------------------ comandos
def cmd_enviar(api, args):
    chave = args.chave or str(uuid.uuid4())
    corpo = imprimir_criacao(api.criar(args.url, chave), chave)
    if args.acompanhar:
        resumo_final(acompanhar(api, corpo["id"]))


def cmd_duplicado(api, args):
    chave = str(uuid.uuid4())
    print("1º envio:")
    primeiro = imprimir_criacao(api.criar(args.url, chave), chave)
    print("2º envio (mesma Idempotency-Key, simulando resposta perdida):")
    segundo = imprimir_criacao(api.criar(args.url, chave), chave)
    igual = primeiro["id"] == segundo["id"]
    print(f"\nMesmo id nos dois envios: {'SIM' if igual else 'NÃO'}")


def cmd_status(api, args):
    if args.acompanhar:
        resumo_final(acompanhar(api, args.id))
    else:
        print(json.dumps(api.situacao(args.id), indent=2, ensure_ascii=False))


def cmd_relatorio(api, args):
    r = api.chamar("GET", f"/verificacoes/{args.id}/relatorio")
    if r.status_code != 200:
        sys.exit(f"Erro {r.status_code}: {r.text}")
    rel = r.json()
    print(json.dumps(rel["resumo"], indent=2, ensure_ascii=False))
    for q in rel["quebrados"][:args.limite]:
        print(f"  {q['motivo']:<12} {q['link']}  (em {urlparse(q['pagina']).path})")
    if len(rel["quebrados"]) > args.limite:
        print(f"  ... e mais {len(rel['quebrados']) - args.limite}")
    if args.conferir:
        if not args.gabarito:
            sys.exit("Não achei o gabarito; defina GABARITO_URL=http://<portal>/gabarito.json")
        conferir_gabarito(rel, args.gabarito)


def cmd_historico(api, args):
    params = {"portal": args.portal} if args.portal else {}
    r = api.chamar("GET", "/verificacoes", params=params)
    corpo = r.json()
    print(f"Leitura: {corpo['leitura']}")
    for v in corpo["verificacoes"]:
        print(f"  {v['criado_em']}  {v['status']:<11} quebrados={v['links_quebrados']:<4} "
              f"{v['id']}  {v['url']}")


def cmd_medir(api, args):
    chave = str(uuid.uuid4())
    inicio = time.monotonic()
    corpo = imprimir_criacao(api.criar(args.url, chave), chave)
    v = acompanhar(api, corpo["id"], intervalo=1)
    total = time.monotonic() - inicio
    resumo_final(v)
    print(f"\nTEMPO MEDIDO (envio até CONCLUIDA): {total:.1f} s")


def cmd_falha(api, args):
    """Teste de falha: envia um pedido, encerra a instância que está com um
    lote em andamento e mede o tempo até o pedido terminar na outra."""
    chave = str(uuid.uuid4())
    t_envio = datetime.now()
    corpo = imprimir_criacao(api.criar(args.url, chave), chave)
    vid = corpo["id"]

    alvo = None
    while alvo is None:                         # espera ter lote em andamento
        v = api.situacao(vid)
        print(linha_situacao(v), flush=True)
        if v["status"] in ("CONCLUIDA", "ERRO"):
            sys.exit("O pedido terminou antes da falha; use um portal maior.")
        decorrido = (datetime.now() - t_envio).total_seconds()
        if v["lotes_em_andamento"] and decorrido >= args.apos:
            alvo = sorted(v["lotes_em_andamento"].values(), key=lambda i: i["instancia"])[0]["instancia"]
        else:
            time.sleep(1)

    id_instancia = alvo.split("@")[0]
    comando = ["aws", "ec2", "terminate-instances", "--instance-ids", id_instancia,
               "--region", REGIAO, "--output", "text"]
    print(f"\n>>> Instância com lote em andamento: {alvo}")
    if args.automatico:
        print(">>> $ " + " ".join(comando))
        subprocess.run(comando, check=True)
    else:
        print(">>> Encerre esta instância agora (console ou o comando abaixo) e tecle ENTER:")
        print(">>> $ " + " ".join(comando))
        input()
    t_falha = datetime.now()
    print(f">>> [{hora()}] instância encerrada\n")

    v = acompanhar(api, vid)
    t_fim = datetime.now()
    resumo_final(v)

    print("\nREGISTRO DO TESTE DE FALHA")
    print(f"  Horário do envio      {t_envio:%H:%M:%S}")
    print(f"  Horário da falha      {t_falha:%H:%M:%S}   ({alvo})")
    print(f"  Horário da conclusão  {t_fim:%H:%M:%S}")
    rec = (t_fim - t_falha).total_seconds()
    print(f"  Tempo de recuperação  {int(rec // 60)} min {rec % 60:.0f} s")
    soma = sum(v["lotes_por_instancia"].values())
    total_lotes = int(v["progresso"].split("/")[1].split()[0])
    print(f"  Lotes: {soma} conclusões para {total_lotes} lotes "
          f"-> {'sem duplicação' if soma == total_lotes else 'DUPLICADO!'}")
    if args.gabarito:
        rel = api.chamar("GET", f"/verificacoes/{vid}/relatorio").json()
        conferir_gabarito(rel, args.gabarito)


def main():
    ap = argparse.ArgumentParser(description="Cliente do verificador de links")
    ap.add_argument("--api", default=os.environ.get("API_URL"), help="endereço do balanceador")
    sub = ap.add_subparsers(dest="comando", required=True)

    def com_url(p):
        p.add_argument("url", nargs="?", default=os.environ.get("PORTAL_URL"),
                       help="endereço do portal (padrão: portal de teste da stack)")
        return p

    p = com_url(sub.add_parser("enviar"))
    p.add_argument("--chave", help="Idempotency-Key (padrão: gera uma nova)")
    p.add_argument("--acompanhar", action="store_true")
    com_url(sub.add_parser("duplicado"))
    p = sub.add_parser("status")
    p.add_argument("id")
    p.add_argument("--acompanhar", action="store_true")
    p = sub.add_parser("relatorio")
    p.add_argument("id")
    p.add_argument("--limite", type=int, default=15)
    p.add_argument("--conferir", action="store_true", help="compara com o gabarito do portal")
    p = sub.add_parser("historico")
    p.add_argument("--portal")
    com_url(sub.add_parser("medir"))
    p = com_url(sub.add_parser("falha"))
    p.add_argument("--automatico", action="store_true", help="encerra a instância pela AWS CLI")
    p.add_argument("--apos", type=float, default=30, help="espera N s depois do envio")
    args = ap.parse_args()

    if not args.api:
        dns = saida_da_stack("UrlApi")
        if not dns:
            sys.exit("Informe --api ou API_URL (não achei a stack para descobrir sozinho)")
        args.api = dns
    if hasattr(args, "url") and not args.url:
        args.url = saida_da_stack("UrlPortalInterna") or sys.exit("Informe a URL do portal")
    gabarito = os.environ.get("GABARITO_URL") or (
        (saida_da_stack("UrlPortalPublica") or "").rstrip("/") + "/gabarito.json")
    args.gabarito = gabarito if gabarito.startswith("http") else None

    api = Api(args.api)
    {"enviar": cmd_enviar, "duplicado": cmd_duplicado, "status": cmd_status,
     "relatorio": cmd_relatorio, "historico": cmd_historico, "medir": cmd_medir,
     "falha": cmd_falha}[args.comando](api, args)


if __name__ == "__main__":
    main()
