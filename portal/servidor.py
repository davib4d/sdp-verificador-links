"""Servidor HTTP do portal de teste.

Serve os arquivos gerados por gerar_portal.py e três rotas que simulam
problemas reais de um portal:

    /lento?segundos=N   espera N segundos antes de responder (máx. 30)
    /erro?codigo=N      responde com o código HTTP N (403, 500, 503...)
    /ir/<caminho>       redirecionamento 301 para /<caminho>

Usa só a biblioteca padrão do Python. Cada requisição é atendida numa thread
(ThreadingHTTPServer), porque os trabalhadores testam muitos links ao mesmo
tempo e as rotas lentas não podem travar as outras.

Uso:
    python servidor.py --site ./site --porta 80
"""
import argparse
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class Manipulador(SimpleHTTPRequestHandler):
    server_version = "PortalDeTeste/1.0"

    def do_GET(self):
        if not self._rota_especial(com_corpo=True):
            super().do_GET()

    def do_HEAD(self):
        if not self._rota_especial(com_corpo=False):
            super().do_HEAD()

    def _rota_especial(self, com_corpo):
        url = urlparse(self.path)
        params = parse_qs(url.query)

        if url.path == "/lento":
            segundos = min(float(params.get("segundos", ["1"])[0]), 30.0)
            time.sleep(segundos)
            self._responder(200, f"respondeu depois de {segundos:g} s\n", com_corpo)
            return True

        if url.path == "/erro":
            codigo = int(params.get("codigo", ["500"])[0])
            self._responder(codigo, f"erro {codigo} simulado\n", com_corpo)
            return True

        if url.path.startswith("/ir/"):
            self.send_response(301)
            self.send_header("Location", url.path[len("/ir"):])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True

        return False

    def _responder(self, codigo, texto, com_corpo):
        corpo = texto.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        if com_corpo:
            self.wfile.write(corpo)

    def log_message(self, formato, *args):
        pass  # sem log por requisição: são milhares durante o teste


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="site")
    ap.add_argument("--porta", default=80, type=int)
    args = ap.parse_args()
    servidor = Servidor(("0.0.0.0", args.porta), partial(Manipulador, directory=args.site))
    print(f"Portal de teste em http://0.0.0.0:{args.porta} servindo {args.site}", flush=True)
    servidor.serve_forever()
