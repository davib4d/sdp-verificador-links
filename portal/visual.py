"""Aparência do portal de teste "Arvoredo" (um parque fictício de Belém).

Só HTML e CSS: não muda nenhum endereço de link nem o gabarito. Cada página
é uma parada de trilha; os 20 links saem como folhas de um tronco.

Cuidados para não alterar a contagem de links que o verificador faz:
  - o CSS vai dentro da página (<style>), não num <link href="...">;
  - a navegação entre páginas usa <button data-ir="...">, não <a href>.
Assim cada página tem exatamente os seus 20 links.
"""
from html import escape

TRILHAS = ["Ipê", "Jatobá", "Sumaúma", "Andiroba", "Castanheira",
           "Açaí", "Cumaru", "Mogno", "Pau-rosa", "Seringueira"]

ROTULOS = [
    "Horário de visitação", "Mapa das trilhas", "Agenda de oficinas", "Viveiro de mudas",
    "Edital de voluntariado", "Guia de aves", "Calendário de floradas", "Regras do parque",
    "Passeio guiado", "Inscrição em grupo escolar", "Galeria de fotos", "Achados e perdidos",
    "Acessibilidade", "Trilha noturna", "Feira de produtores", "Biblioteca verde",
    "Oficina de compostagem", "Observação de borboletas", "Cartilha das plantas medicinais",
    "Relatório anual", "Transparência", "Fale com a ouvidoria", "Estacionamento",
    "Como chegar de ônibus", "Ingressos e gratuidades", "Projeto de reflorestamento",
    "Mutirão de limpeza", "Podcast do bosque", "Concurso de fotografia", "Herbário",
    "Programa de pesquisa", "Estágio e bolsas", "Lanchonete do lago", "Cinema ao ar livre",
    "Clube de leitura", "Aulas de yoga no gramado", "Previsão do tempo", "Primeiros socorros",
    "Animais do parque", "Plantio comunitário", "Mapa de bebedouros", "Notícias do parque",
    "Perguntas frequentes", "Ponto de bicicletas", "Exposição de sementes", "Trilha sensorial",
    "Contação de histórias", "Recicla Arvoredo",
]

CSS = """
:root{--ceu:#EEF3EC;--tinta:#1E2B24;--folha:#2F6B4F;--broto:#8DBE6A;--casca:#5A4636;
--fruto:#D99A1E;--papel:#FBFDF9;--suave:#5E6E64}
*{box-sizing:border-box}
html{background:var(--ceu);color:var(--tinta)}
body{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
h1,h2,.marca{font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;font-weight:600}
a{color:inherit}
:focus-visible{outline:3px solid var(--fruto);outline-offset:3px}
.topo{display:flex;align-items:center;justify-content:space-between;gap:16px;
max-width:1040px;margin:0 auto;padding:20px 24px}
.marca{font-size:22px;letter-spacing:.01em;color:var(--folha)}
.marca span{color:var(--casca)}
.nav{display:flex;flex-wrap:wrap;gap:8px}
.nav button{white-space:nowrap;font:inherit;font-size:14px;border:1.5px solid var(--folha);background:transparent;
color:var(--folha);border-radius:999px;padding:6px 14px;cursor:pointer}
.nav button:hover{background:var(--folha);color:var(--papel)}
@media (max-width:640px){.topo{flex-direction:column;align-items:flex-start;gap:10px}
 .nav button{font-size:13px;padding:5px 11px}}
.nav button[disabled]{opacity:.35;cursor:default;background:transparent;color:var(--folha)}
"""

CSS_PAGINA = """
.cabeca{max-width:720px;margin:12px auto 0;padding:0 24px;text-align:center}
.cabeca h1{font-size:clamp(30px,5vw,46px);line-height:1.1;margin:0 0 6px}
.cabeca p{margin:0;color:var(--suave)}
.arvore{position:relative;max-width:880px;margin:36px auto 24px;padding:0 24px 40px}
.arvore::before{content:"";position:absolute;left:50%;top:-12px;bottom:0;width:14px;
margin-left:-7px;border-radius:7px;background:linear-gradient(90deg,#4B3A2D,var(--casca) 45%,#6E5744)}
.galho{position:relative;display:flex;margin:0}
.galho + .galho{margin-top:-18px}
.galho:nth-child(odd){justify-content:flex-start}
.galho:nth-child(even){justify-content:flex-end}
.galho::before{content:"";position:absolute;top:50%;height:4px;margin-top:-2px;
background:var(--casca);border-radius:2px}
.galho:nth-child(odd)::before{left:25%;right:50%}
.galho:nth-child(even)::before{left:50%;right:25%}
.folha{position:relative;z-index:1;width:min(360px,46%);display:flex;align-items:center;gap:12px;
padding:12px 18px;background:var(--papel);text-decoration:none;
border:1.5px solid #CFE0C8;box-shadow:0 1px 0 #CFE0C8}
.galho:nth-child(odd) .folha{border-radius:28px 4px 28px 4px}
.galho:nth-child(even) .folha{border-radius:4px 28px 4px 28px}
.folha:hover{border-color:var(--fruto);background:#FFF8E8}
.folha i{flex:none;width:14px;height:22px;border-radius:14px 2px;background:var(--broto);
transform:rotate(35deg)}
.galho:nth-child(3n) .folha i{background:var(--folha)}
.galho:nth-child(4n) .folha i{background:#B7D69A}
.folha b{font-weight:500}
.raiz{text-align:center;color:var(--suave);font-size:14px;padding:0 24px 48px}
@media (max-width:640px){
 .arvore::before{left:30px}
 .galho:nth-child(odd),.galho:nth-child(even){justify-content:flex-end}
 .galho + .galho{margin-top:10px}
 .galho:nth-child(odd)::before,.galho:nth-child(even)::before{left:6px;right:auto;width:48px}
 .folha{width:calc(100% - 54px)}
}
"""

CSS_INICIO = """
.abertura{max-width:1040px;margin:0 auto;padding:24px 24px 8px;display:grid;
grid-template-columns:1.1fr .9fr;gap:40px;align-items:center}
.abertura h1{font-size:clamp(40px,6vw,68px);line-height:1.02;margin:0 0 16px;color:var(--folha)}
.abertura p{max-width:46ch;margin:0 0 20px;font-size:18px}
.entrar{display:inline-block;background:var(--folha);color:var(--papel);text-decoration:none;
padding:14px 24px;border-radius:28px 4px 28px 4px;font-size:18px}
.entrar:hover{background:var(--casca)}
.numeros{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:28px;max-width:440px}
.numeros div{border-top:3px solid var(--broto);padding-top:6px}
.numeros strong{display:block;font-size:28px;font-family:Georgia,serif}
.numeros span{font-size:13px;color:var(--suave)}
.mapa{background:var(--papel);border:1.5px solid #CFE0C8;border-radius:24px;padding:22px 24px}
.mapa h2{margin:0 0 4px;font-size:22px}
.mapa > p{margin:0 0 14px;color:var(--suave);font-size:14px}
.trilha{display:grid;grid-template-columns:150px 1fr;align-items:center;gap:10px;margin:6px 0}
.trilha > span{font-size:14px;color:var(--casca)}
.copas{display:grid;grid-template-columns:repeat(10,1fr);gap:5px}
.copas a{aspect-ratio:1;border-radius:50%;background:var(--broto);display:grid;place-items:center;
font-size:10px;color:var(--tinta);text-decoration:none}
.copas a:nth-child(3n){background:#A9CF86}
.copas a:nth-child(4n){background:#6FA654}
.copas a:hover{background:var(--fruto)}
.rodape{max-width:1040px;margin:0 auto;padding:28px 24px 48px;color:var(--suave);font-size:14px}
@media (max-width:820px){.abertura{grid-template-columns:1fr}}
"""

SCRIPT_NAV = ("<script>document.querySelectorAll('[data-ir]').forEach(function(b){"
              "b.addEventListener('click',function(){location.href=b.dataset.ir})})</script>")


def nome_da_parada(i):
    return f"Trilha do {TRILHAS[i // 10]}", i % 10 + 1


def pagina_html(i, links, rotulos, total_paginas):
    trilha, parada = nome_da_parada(i)
    anterior = f"/paginas/pagina-{i - 1:03d}.html" if i > 0 else ""
    proxima = f"/paginas/pagina-{i + 1:03d}.html" if i < total_paginas - 1 else ""
    galhos = "\n".join(
        f'    <li class="galho"><a class="folha" href="{escape(href)}"><i></i>'
        f"<b>{escape(rotulo)}</b></a></li>"
        for href, rotulo in zip(links, rotulos))
    botao = lambda destino, texto: (f'<button type="button" data-ir="{destino}">{texto}</button>'
                                    if destino else f"<button type=\"button\" disabled>{texto}</button>")
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{trilha}, parada {parada} | Arvoredo</title>
<style>{CSS}{CSS_PAGINA}</style>
</head>
<body>
<header class="topo">
  <div class="marca">Arvoredo <span>Parque de Belém</span></div>
  <nav class="nav" aria-label="Navegação entre paradas">
    {botao(anterior, "Parada anterior")}
    {botao("/", "Mapa do parque")}
    {botao(proxima, "Próxima parada")}
  </nav>
</header>
<section class="cabeca">
  <h1>{trilha}</h1>
  <p>Parada {parada} de 10 · página {i:03d} do portal</p>
</section>
<ul class="arvore" style="list-style:none">
{galhos}
</ul>
<p class="raiz">Portal fictício usado para testar o verificador de links.</p>
{SCRIPT_NAV}
</body>
</html>
"""


def inicio_html(total_paginas, total_links, total_quebrados):
    links_formatado = f"{total_links:,}".replace(",", ".")
    linhas = []
    for t, nome in enumerate(TRILHAS):
        copas = "".join(f'<a href="/paginas/pagina-{i:03d}.html" title="Trilha do {nome}, parada {i % 10 + 1}">'
                        f"{i % 10 + 1}</a>" for i in range(t * 10, t * 10 + 10))
        linhas.append(f'<div class="trilha"><span>Trilha do {nome}</span><div class="copas">{copas}</div></div>')
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arvoredo | Portal de teste</title>
<style>{CSS}{CSS_INICIO}</style>
</head>
<body>
<header class="topo"><div class="marca">Arvoredo <span>Parque de Belém</span></div></header>
<main class="abertura">
  <div>
    <h1>Cem paradas, dois mil caminhos para clicar.</h1>
    <p>O Arvoredo é um parque inventado para testar o verificador de links. Cada página é uma
    parada de trilha, e cada parada tem 20 links. Alguns levam a lugares que não existem mais,
    de propósito.</p>
    <a class="entrar" href="/paginas/pagina-000.html">Começar pela primeira parada</a>
    <div class="numeros">
      <div><strong>{total_paginas}</strong><span>páginas</span></div>
      <div><strong>{links_formatado}</strong><span>links</span></div>
      <div><strong>{total_quebrados}</strong><span>quebrados de propósito</span></div>
    </div>
  </div>
  <section class="mapa" aria-label="Mapa do parque">
    <h2>Mapa do parque</h2>
    <p>Dez trilhas, dez paradas cada. Toque numa copa para abrir a parada.</p>
    {"".join(linhas)}
  </section>
</main>
<p class="rodape">Lista de páginas para máquinas: <a href="/sitemap.xml">sitemap.xml</a>.
Resposta esperada do verificador: <a href="/gabarito.json">gabarito.json</a>.</p>
</body>
</html>
"""


def pdf_documento(k):
    """PDF de verdade, de uma página, montado à mão (sem biblioteca).

    Um PDF é uma lista de objetos numerados e, no fim, uma tabela (xref) com a
    posição em bytes de cada objeto; o leitor de PDF usa essa tabela para
    achar as partes. Os títulos ficam sem acento porque a fonte padrão
    Helvetica do PDF usa outra codificação.
    """
    titulo = ROTULOS[k % len(ROTULOS)]
    sem_acento = titulo.translate(str.maketrans("áàâãéêíóôõúçÁÉÍÓÚÇ", "aaaaeeiooouCAEIOUC"))
    linhas = [("F1", 22, 72, 740, "Parque Arvoredo"),
              ("F1", 16, 72, 706, f"Documento {k:03d}: {sem_acento}"),
              ("F2", 11, 72, 670, "Arquivo de exemplo do portal de teste do verificador de links."),
              ("F2", 11, 72, 652, "Este link funciona: o servidor responde 200 OK.")]
    conteudo = "".join(f"BT /{f} {t} Tf {x} {y} Td ({txt}) Tj ET\n" for f, t, x, y, txt in linhas).encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(conteudo) + conteudo + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    posicoes = []
    for n, obj in enumerate(objetos, start=1):
        posicoes.append(len(pdf))
        pdf += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    inicio_xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % p for p in posicoes)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, inicio_xref)
    return bytes(pdf)
