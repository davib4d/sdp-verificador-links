"""Parte do trabalhador que conversa com o portal: baixar páginas e testar links.

Não sabe nada de fila nem de banco; só HTTP. Por isso dá para testar
sozinha.

Toda requisição ao portal é uma chamada remota e segue a regra do projeto
(R3): prazo de espera (timeout), número máximo de tentativas e espera
crescente entre elas. Testar um link é só leitura, então repetir não causa
efeito duplicado.
"""
import ipaddress
import os
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

import requests

TIMEOUT_CONEXAO = float(os.environ.get("TIMEOUT_CONEXAO", "2"))   # s para abrir a conexão
TIMEOUT_LEITURA = float(os.environ.get("TIMEOUT_LEITURA", "2"))   # s esperando resposta
MAX_TENTATIVAS = int(os.environ.get("MAX_TENTATIVAS", "3"))       # 1 + 2 novas tentativas
ESPERA_BASE = float(os.environ.get("ESPERA_BASE", "0.5"))         # 0,5 s, depois 1 s
LIMITE_PAGINAS = int(os.environ.get("LIMITE_PAGINAS", "500"))
CABECALHOS = {"User-Agent": "sdp-verificador-links/1.0"}

# Códigos que indicam problema passageiro do servidor: vale tentar de novo.
# Um 404 ou 403 não muda na segunda tentativa, então não repete.
STATUS_REPETIVEIS = {429, 500, 502, 503, 504}


def espera_antes_da_tentativa(n):
    """Espera crescente: 0,5 s antes da 2ª tentativa, 1 s antes da 3ª..."""
    return ESPERA_BASE * 2 ** (n - 2)


def classificar_erro(exc):
    if isinstance(exc, requests.Timeout):
        return "timeout"
    if isinstance(exc, requests.TooManyRedirects):
        return "redirecionamentos_demais"
    if isinstance(exc, requests.ConnectionError):
        texto = str(exc).lower()
        if any(p in texto for p in ("failed to resolve", "name or service not known",
                                    "nameresolution", "getaddrinfo", "nodename nor servname")):
            return "dns"
        return "conexao"
    return "outro"


def endereco_bloqueado(url):
    """Bloqueia endereços link-local (169.254.x.x), onde fica o serviço de
    metadados da instância EC2. Um portal malicioso poderia apontar links para
    lá; o verificador não deve fazer essas requisições."""
    host = urlparse(url).hostname or ""
    try:
        return ipaddress.ip_address(host).is_link_local
    except ValueError:
        return False


def requisitar(sessao, metodo, url, ler_corpo=False):
    """Faz a requisição com prazo de espera e novas tentativas.

    Devolve (resposta, erro, tentativas). Exatamente um de resposta/erro é None.
    """
    erro = None
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        if tentativa > 1:
            time.sleep(espera_antes_da_tentativa(tentativa))
        try:
            # stream=True: só lê o cabeçalho; o corpo não é baixado
            r = sessao.request(metodo, url, headers=CABECALHOS, allow_redirects=True,
                               timeout=(TIMEOUT_CONEXAO, TIMEOUT_LEITURA),
                               stream=not ler_corpo)
            if not ler_corpo:
                r.close()
            if r.status_code in STATUS_REPETIVEIS and tentativa < MAX_TENTATIVAS:
                continue
            return r, None, tentativa
        except requests.RequestException as exc:
            erro = classificar_erro(exc)
            if erro == "redirecionamentos_demais":
                break  # não adianta repetir
    return None, erro, tentativa


def testar_link(sessao, url):
    """Testa um link e devolve um dicionário com o resultado."""
    inicio = time.monotonic()
    if endereco_bloqueado(url):
        return {"url": url, "ok": False, "status": None, "erro": "endereco_bloqueado",
                "tentativas": 0, "ms": 0}

    # HEAD pede só o cabeçalho (mais leve). Alguns servidores não aceitam HEAD
    # (405/501); nesse caso faz GET sem baixar o corpo.
    r, erro, tentativas = requisitar(sessao, "HEAD", url)
    if r is not None and r.status_code in (405, 501):
        r, erro, mais = requisitar(sessao, "GET", url)
        tentativas += mais

    status = r.status_code if r is not None else None
    return {
        "url": url,
        "ok": status is not None and status < 400,
        "status": status,
        "erro": erro,
        "tentativas": tentativas,
        "ms": int((time.monotonic() - inicio) * 1000),
    }


class ExtratorDeLinks(HTMLParser):
    """Lê o HTML e guarda o endereço de cada <a href>, <img src>, etc."""
    ATRIBUTO = {"a": "href", "link": "href", "img": "src", "script": "src", "iframe": "src"}

    def __init__(self):
        super().__init__()
        self.encontrados = []

    def handle_starttag(self, tag, atributos):
        alvo = self.ATRIBUTO.get(tag)
        for nome, valor in atributos:
            if nome == alvo and valor:
                self.encontrados.append(valor.strip())


def extrair_links(html, url_base):
    """Lista os links da página, já como endereços absolutos e sem repetição."""
    extrator = ExtratorDeLinks()
    extrator.feed(html)
    links, vistos = [], set()
    for bruto in extrator.encontrados:
        if bruto.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        absoluto, _fragmento = urldefrag(urljoin(url_base, bruto))
        if urlparse(absoluto).scheme in ("http", "https") and absoluto not in vistos:
            vistos.add(absoluto)
            links.append(absoluto)
    return links


def processar_pagina(url_pagina):
    """Baixa uma página e testa todos os links dela, um depois do outro.

    É a unidade de trabalho de uma thread ("uma página por thread").
    Cada thread usa a própria Session do requests, que não é segura para uso
    simultâneo por várias threads.
    """
    inicio = time.monotonic()
    with requests.Session() as sessao:
        r, erro, tentativas = requisitar(sessao, "GET", url_pagina, ler_corpo=True)
        if r is None or r.status_code >= 400:
            return {"pagina": url_pagina, "ok": False,
                    "status": r.status_code if r is not None else None,
                    "erro": erro, "tentativas": tentativas, "links": [],
                    "ms": int((time.monotonic() - inicio) * 1000)}
        html = r.content.decode(r.encoding or "utf-8", errors="replace")
        links = [testar_link(sessao, url) for url in extrair_links(html, url_pagina)]
    return {"pagina": url_pagina, "ok": True, "status": r.status_code, "erro": None,
            "tentativas": tentativas, "links": links,
            "ms": int((time.monotonic() - inicio) * 1000)}


def descobrir_paginas(url_portal):
    """Descobre as páginas do portal.

    1º) Lê /sitemap.xml, o arquivo que os portais publicam com a lista de
        páginas (é o que os buscadores usam).
    2º) Se não houver sitemap, navega a partir da página inicial seguindo os
        links do mesmo domínio (busca em largura), até LIMITE_PAGINAS.
    """
    host = urlparse(url_portal).netloc
    with requests.Session() as sessao:
        r, _, _ = requisitar(sessao, "GET", urljoin(url_portal, "/sitemap.xml"), ler_corpo=True)
        if r is not None and r.status_code == 200:
            try:
                raiz = ET.fromstring(r.content)
                paginas = []
                for loc in raiz.iter():
                    if loc.tag.endswith("loc") and loc.text:
                        url = urljoin(url_portal, loc.text.strip())
                        if urlparse(url).netloc == host and url not in paginas:
                            paginas.append(url)
                if paginas:
                    return paginas[:LIMITE_PAGINAS], "sitemap"
            except ET.ParseError:
                pass

        # Sem sitemap: busca em largura pelas páginas HTML do mesmo domínio
        paginas, fila, vistos = [], [url_portal], {url_portal}
        while fila and len(paginas) < LIMITE_PAGINAS:
            url = fila.pop(0)
            r, _, _ = requisitar(sessao, "GET", url, ler_corpo=True)
            if r is None or r.status_code >= 400 or "html" not in r.headers.get("Content-Type", ""):
                continue
            paginas.append(url)
            html = r.content.decode(r.encoding or "utf-8", errors="replace")
            for link in extrair_links(html, url):
                if urlparse(link).netloc == host and link not in vistos:
                    vistos.add(link)
                    fila.append(link)
        return paginas, "navegacao"
