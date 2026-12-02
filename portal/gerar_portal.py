"""Gera o portal de teste usado na demonstração.

O portal tem 100 páginas HTML com 20 links cada (2.000 links no total), um
sitemap.xml com a lista das páginas e um gabarito.json com a lista exata dos
links quebrados. A geração usa uma semente fixa: rodar de novo produz
exatamente o mesmo portal, então o gabarito sempre confere.

Uso:
    python gerar_portal.py --saida ./site
"""
import argparse
import json
import random
from pathlib import Path

N_PAGINAS = 100
LINKS_POR_PAGINA = 20
N_ARQUIVOS = 50
SEMENTE = 2026

# (categoria, quantidade, quebrado?)  -> soma = 2.000 links
CATEGORIAS = [
    ("pagina_valida", 1100, False),
    ("arquivo_valido", 200, False),
    ("redirecionamento_valido", 100, False),
    ("lento_dentro_do_prazo", 60, False),     # responde em 1 s (prazo é 2 s)
    ("pagina_inexistente_404", 240, True),
    ("redirecionamento_para_404", 40, True),
    ("erro_500", 60, True),
    ("erro_503", 20, True),
    ("acesso_negado_403", 40, True),
    ("lento_estoura_prazo", 80, True),        # responde em 6 s: estoura o prazo
    ("dominio_inexistente", 60, True),
]
QUEBRADA = {nome: quebrada for nome, _, quebrada in CATEGORIAS}


def caminho_pagina(i):
    return f"/paginas/pagina-{i:03d}.html"


def montar_link(categoria, rng, pagina, indice):
    """Devolve o href de um link da categoria pedida.

    `indice` é o número global do link (0 a 1999); entra no endereço dos links
    quebrados e lentos para que nenhum se repita.
    """
    outra = rng.choice([j for j in range(N_PAGINAS) if j != pagina])
    if categoria == "pagina_valida":
        return caminho_pagina(outra)
    if categoria == "arquivo_valido":
        return f"/arquivos/documento-{rng.randrange(N_ARQUIVOS):03d}.pdf"
    if categoria == "redirecionamento_valido":
        return "/ir" + caminho_pagina(outra)
    if categoria == "lento_dentro_do_prazo":
        return f"/lento?segundos=1&id={indice}"
    if categoria == "pagina_inexistente_404":
        return f"/paginas/removida-{indice:04d}.html"
    if categoria == "redirecionamento_para_404":
        return f"/ir/paginas/antiga-{indice:04d}.html"
    if categoria == "erro_500":
        return f"/erro?codigo=500&id={indice}"
    if categoria == "erro_503":
        return f"/erro?codigo=503&id={indice}"
    if categoria == "acesso_negado_403":
        return f"/erro?codigo=403&id={indice}"
    if categoria == "lento_estoura_prazo":
        return f"/lento?segundos=6&id={indice}"
    if categoria == "dominio_inexistente":
        return f"http://servidor-{indice:04d}.dominio-inexistente.invalid/"
    raise ValueError(categoria)


def distribuir_categorias(rng):
    """Decide a categoria de cada um dos 2.000 links.

    Os 80 links que estouram o prazo ficam em 80 páginas diferentes (no máximo
    um por página), para o tempo de cada página ficar parecido e a medição com
    uma e duas instâncias não depender da sorte.
    """
    vagas = [[None] * LINKS_POR_PAGINA for _ in range(N_PAGINAS)]
    lentos = next(q for n, q, _ in CATEGORIAS if n == "lento_estoura_prazo")
    for pagina in rng.sample(range(N_PAGINAS), lentos):
        vagas[pagina][rng.randrange(LINKS_POR_PAGINA)] = "lento_estoura_prazo"

    baralho = [n for n, q, _ in CATEGORIAS if n != "lento_estoura_prazo" for _ in range(q)]
    rng.shuffle(baralho)
    for pagina in vagas:
        for i, cat in enumerate(pagina):
            if cat is None:
                pagina[i] = baralho.pop()
    assert not baralho
    return vagas


def html_pagina(i, links):
    itens = "\n".join(
        f'      <li><a href="{href}">Link {k + 1:02d} da página {i:03d}</a></li>'
        for k, href in enumerate(links)
    )
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Portal de Teste - Página {i:03d}</title></head>
<body>
  <h1>Portal de Teste - Página {i:03d}</h1>
  <p>Página gerada para o teste do verificador de links.</p>
  <ul>
{itens}
  </ul>
</body>
</html>
"""


def gerar(saida: Path, semente=SEMENTE):
    rng = random.Random(semente)
    (saida / "paginas").mkdir(parents=True, exist_ok=True)
    (saida / "arquivos").mkdir(parents=True, exist_ok=True)

    vagas = distribuir_categorias(rng)
    quebrados = []
    indice = 0
    for i, categorias in enumerate(vagas):
        links, usados = [], set()
        for cat in categorias:
            href = montar_link(cat, rng, i, indice)
            while href in usados:                  # sem link repetido na mesma página
                href = montar_link(cat, rng, i, indice)
            usados.add(href)
            links.append(href)
            if QUEBRADA[cat]:
                quebrados.append({"pagina": caminho_pagina(i), "link": href, "categoria": cat})
            indice += 1
        (saida / caminho_pagina(i).lstrip("/")).write_text(html_pagina(i, links), encoding="utf-8")

    for k in range(N_ARQUIVOS):
        (saida / "arquivos" / f"documento-{k:03d}.pdf").write_bytes(
            b"%PDF-1.4\n% documento de teste\n%%EOF\n")

    urls = "\n".join(f"  <url><loc>{caminho_pagina(i)}</loc></url>" for i in range(N_PAGINAS))
    (saida / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</urlset>\n", encoding="utf-8")

    (saida / "index.html").write_text(
        "<!DOCTYPE html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        "<title>Portal de Teste</title></head><body><h1>Portal de Teste</h1>"
        f"<p>{N_PAGINAS} páginas, {indice} links, {len(quebrados)} quebrados.</p>"
        "<p>Lista de páginas: <a href=\"/sitemap.xml\">sitemap.xml</a> · "
        "Resposta esperada: <a href=\"/gabarito.json\">gabarito.json</a></p>"
        "</body></html>\n", encoding="utf-8")

    por_categoria = {}
    for q in quebrados:
        por_categoria[q["categoria"]] = por_categoria.get(q["categoria"], 0) + 1
    gabarito = {
        "semente": semente,
        "total_paginas": N_PAGINAS,
        "total_links": indice,
        "total_quebrados": len(quebrados),
        "quebrados_por_categoria": por_categoria,
        "quebrados": quebrados,
    }
    (saida / "gabarito.json").write_text(json.dumps(gabarito, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    return gabarito


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saida", default="site", type=Path)
    ap.add_argument("--semente", default=SEMENTE, type=int)
    args = ap.parse_args()
    g = gerar(args.saida, args.semente)
    print(f"Portal gerado em {args.saida}: {g['total_paginas']} páginas, "
          f"{g['total_links']} links, {g['total_quebrados']} quebrados")
