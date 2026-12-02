# Guia de estudo para a arguição

Na arguição, cada um responde duas perguntas, e uma delas é sobre uma parte que
**não** foi ele quem apresentou. Trecho do código que a equipe não consegue
explicar não pontua. Por isso este guia cobre tudo. Os três precisam conseguir
explicar todas as seções.

> As tabelas das seções 5 a 7 são material bruto para o documento de
> arquitetura. O texto do documento precisa ser escrito pela equipe (seção 8
> da lauda): usem como base e reescrevam com as palavras de vocês.

---

## 1. O sistema em um minuto

O usuário manda o endereço de um portal. O sistema devolve a lista de links
quebrados (404, 500, timeout, domínio inexistente...). Testar 2.000 links é
demorado, então:

1. A **entrada** recebe o pedido, grava no DynamoDB e põe uma mensagem na
   fila. Responde em menos de 1 s com o número do pedido.
2. Um **trabalhador** pega a mensagem, lê o `sitemap.xml` do portal (a lista
   de páginas), divide as 100 páginas em 10 lotes e põe 10 mensagens na fila.
3. Os **dois trabalhadores** (um em cada zona) pegam os lotes. Cada lote é
   processado com 10 threads, **uma página por thread**. Cada link é testado
   com prazo de espera e novas tentativas.
4. Quando o último lote termina, o trabalhador junta tudo num relatório no S3.
5. O usuário consulta a situação (`GET /verificacoes/<id>`) e o relatório.

**Padrão:** entrada → fila → trabalhadores.
**Requisito que justifica o padrão:** a verificação de 2.000 links leva cerca
de 1 minuto com duas instâncias (a medir na AWS). O usuário não pode ficar
esperando, e se um trabalhador cair o pedido não pode se perder: ele continua
na fila.

---

## 2. Caminho de um pedido, arquivo por arquivo

| Passo | Onde no código | O que acontece |
|---|---|---|
| 1 | `cliente/cliente.py` → `Api.criar` | `POST /verificacoes` com `Idempotency-Key`. Prazo de 3 s, 4 tentativas, espera 0,5/1/2 s |
| 2 | ALB | Escolhe uma instância saudável da entrada (zona a ou b) |
| 3 | `entrada/app.py` → `criar_verificacao` | Valida a URL e faz uma **transação** que grava a chave (tabela idempotência) e o pedido (tabela verificações). Status `NA_FILA` |
| 4 | `entrada/app.py` → `enfileirar` | Mensagem `{"tipo":"mapear"}` no SQS. Devolve 201 |
| 5 | `trabalhador/trabalhador.py` → `main` → `tratar` | Recebe a mensagem (long polling de 20 s) e liga o heartbeat |
| 6 | `trabalhador.py` → `mapear` | `verificador.descobrir_paginas` lê o sitemap; cria 10 itens na tabela lotes (condicional); grava `total_lotes`; envia 10 mensagens `lote` |
| 7 | `trabalhador.py` → `processar_lote` | `ThreadPoolExecutor(10)`: cada thread roda `verificador.processar_pagina` |
| 8 | `verificador.py` → `processar_pagina` / `testar_link` | GET na página, extrai os links, HEAD em cada link com prazo e tentativas |
| 9 | `trabalhador.py` → `processar_lote` | Grava o resultado do lote no S3 (`resultados/<id>/lote-0003.json`) |
| 10 | `trabalhador.py` → `concluir_lote` | **Transação condicional**: lote vira CONCLUIDO **e** os contadores da verificação somam, juntos |
| 11 | `trabalhador.py` → `tratar` | Só agora apaga a mensagem da fila |
| 12 | `trabalhador.py` → `finalizar_se_completo` | Se `lotes_concluidos == total_lotes`: junta os resultados em `relatorios/<id>.json` e muda o status para `CONCLUIDA` (condicional) |
| 13 | `entrada/app.py` → `consultar` / `relatorio` | Situação lida com `ConsistentRead=True`; relatório lido do S3 |

---

## 3. Cada arquivo

### `entrada/app.py`: serviço de entrada (Flask, roda com gunicorn)
- **Responsabilidade única:** receber pedidos, garantir que um pedido repetido
  não vira dois, informar a situação, o relatório e o histórico. É dono das
  tabelas `verificacoes` e `idempotencia`.
- `CONFIG_AWS`: prazo de 2 s para conectar, 5 s para responder e 4 tentativas
  no modo `standard` do SDK (espera exponencial com aleatoriedade). Vale para
  **todas** as chamadas ao DynamoDB, SQS e S3.
- `criar_verificacao`: a transação com `attribute_not_exists(chave)` faz o
  papel do `UNIQUE` do slide do professor. Se duas requisições com a mesma
  chave chegarem juntas, só uma transação passa.
- `pedido_repetido`: chave já usada → devolve o **mesmo** pedido (200). Se o
  corpo for diferente → 422. Se o pedido ainda está `NA_FILA`, reenvia a
  mensagem, porque a primeira chamada pode ter gravado e falhado antes de
  enfileirar. Reenviar é seguro porque `mapear` é idempotente.
- `consultar`: `ConsistentRead=True` → lê a versão mais recente (a "cópia
  principal"). É o dado que **precisa** estar atualizado.
- `historico`: consulta o índice secundário `por-host` (GSI). Leitura em GSI
  é **sempre** eventualmente consistente. É o dado que **pode** vir atrasado.
- `saude`: devolve 200 sem consultar o banco, de propósito. Se o DynamoDB
  tiver um soluço, o balanceador não tira as duas instâncias de uma vez.
- `X-Instancia`: cabeçalho em toda resposta, para mostrar qual instância
  respondeu.

### `entrada/static/painel.html`: painel web
Mesmas regras do cliente: prazo de 3 s (`AbortController`), 4 tentativas e
uma chave por pedido. O botão "Repetir o mesmo pedido" reenvia **com a mesma
chave**, para demonstrar a idempotência. O **mapa de lotes** mostra um bloco
por lote: tracejado (na fila), contorno âmbar (em processamento, com a
instância), ou preenchido com a cor da zona que o concluiu. Um lote que voltou
para a fila depois de uma falha aparece com o selo "2ª entrega".

### `trabalhador/trabalhador.py`: serviço de trabalho
- **Responsabilidade:** o processamento demorado. É dono da tabela `lotes` e
  dos arquivos `resultados/` e `relatorios/` no S3. Não recebe conexões, só
  consome a fila.
- `Heartbeat`: thread que, a cada 15 s, chama `change_message_visibility(45)`,
  que diz ao SQS "ainda estou nela, esconde por mais 45 s". Se a instância
  morrer, a renovação para e em até 45 s a mensagem reaparece para a outra.
  É a **Regra 2** do slide ("invisibilidade maior que o processamento"),
  feita de um jeito que não precisa adivinhar o tempo de processamento.
- `ao_receber_sigterm`: quando a EC2 é encerrada, o sistema operacional manda
  SIGTERM aos serviços. O trabalhador devolve a mensagem na hora
  (invisibilidade 0), e a outra instância pega sem esperar os 45 s.
- `tratar`: a mensagem só é apagada **depois** de gravar o resultado
  (**Regra 1**). Se der exceção, não apaga, e a mensagem volta para a fila.
  Depois de 5 recebimentos com erro, o SQS manda a mensagem para a fila de
  mortas (`RedrivePolicy` em `base.yaml`).
- `mapear`: idempotente. Lotes são criados com `attribute_not_exists`;
  `total_lotes` só é gravado se não existir; os lotes pendentes são
  (re)enviados.
- `processar_lote`: se o lote já está CONCLUIDO, descarta a mensagem, porque
  é repetida. Senão, processa com `ThreadPoolExecutor(max_workers=10)`, uma
  página por thread.
- `concluir_lote`: transação com duas escritas: (1) lote PENDENTE→CONCLUIDO,
  com a condição `status = PENDENTE`; (2) soma `lotes_concluidos`,
  `total_links` e `links_quebrados` na verificação e anota em `lotes_feitos`
  qual instância concluiu o lote (é o que pinta o mapa de lotes do painel). **Ou as duas acontecem,
  ou nenhuma.** Se outra instância já concluiu o lote, a condição falha e
  nada é somado. É isso que garante "sem duplicação". Se a falha for um
  conflito com outra transação (duas instâncias terminando lotes ao mesmo
  tempo), tenta de novo com espera crescente.
- `finalizar_se_completo`: pode rodar em duas instâncias ao mesmo tempo. O
  relatório gerado é o mesmo, e a troca para CONCLUIDA tem a condição
  `status = PROCESSANDO`.
- `identificar_instancia`: lê o id e a zona no serviço de metadados (IMDSv2:
  primeiro pede um token, depois lê). Aparece nos logs e no status.

### `trabalhador/verificador.py`: HTTP com o portal
- `requisitar`: o laço de tentativas. Prazo `(2 s conexão, 2 s leitura)` e 3
  tentativas, com espera de 0,5 s e depois 1 s. **Só repete** quando faz
  sentido: timeout, erro de conexão e 429/500/502/503/504. Um 404 não muda na
  segunda tentativa, então não repete.
- `testar_link`: tenta `HEAD`, que pede só o cabeçalho. Se o servidor não
  aceitar (405/501), faz GET sem baixar o corpo (`stream=True`). Link
  quebrado = status ≥ 400 ou erro (timeout, dns, conexão).
- `processar_pagina`: a unidade de trabalho de uma thread. Usa uma
  `requests.Session` própria, porque Session não é segura para várias
  threads.
- `extrair_links`: `HTMLParser` da biblioteca padrão; `urljoin` transforma
  links relativos em absolutos; ignora `mailto:`, `#`, `javascript:`.
- `descobrir_paginas`: usa o `sitemap.xml`. Se não houver, navega a partir da
  página inicial em largura (BFS), até 500 páginas.
- `endereco_bloqueado`: não acessa 169.254.x.x (metadados da EC2). Um portal
  malicioso poderia apontar links para lá.

### `portal/`: portal de teste (não faz parte do sistema; é o "site" verificado)
- `gerar_portal.py`: 100 páginas × 20 links = **2.000 links**, com semente
  fixa (sempre o mesmo portal). 540 quebrados: 280 dão 404 (240 diretos + 40
  via redirecionamento), 60 dão 500, 20 dão 503, 40 dão 403, 80 dão timeout e
  60 têm domínio inexistente. Os 80 lentos ficam em páginas diferentes, para o
  tempo não depender da sorte. Gera `gabarito.json`.
- `servidor.py`: servidor HTTP da biblioteca padrão, com uma thread por
  requisição. Rotas `/lento`, `/erro` e `/ir/` simulam problemas.
- `visual.py`: aparência do portal "Arvoredo", um parque fictício. Cada página
  é uma parada de trilha, com os 20 links saindo como folhas de um tronco. A
  página inicial tem o mapa das 100 paradas e um botão para a primeira. Dois
  cuidados mantêm a contagem exata de 2.000 links: o CSS fica dentro da página
  (`<style>`, não `<link href>`) e os botões de anterior/próxima usam
  `<button data-ir>` com JavaScript, não `<a href>`. Os nomes dos links saem de
  uma semente separada, então os endereços e o gabarito não mudam.

### `cliente/cliente.py`: o chamador na demonstração
`enviar`, `duplicado` (prova da idempotência), `status`, `relatorio
--conferir` (compara com o gabarito), `historico`, `medir` (R2) e `falha`
(teste do R5: encerra a instância que está com um lote e mede a recuperação).

### `infra/base.yaml`: CloudFormation, stack base
VPC própria com duas sub-redes (us-east-1a e us-east-1b), endpoints de VPC
para S3 e DynamoDB (gratuitos; o tráfego não sai para a internet), fila
`pedidos` (invisibilidade de 45 s, long polling de 20 s, fila de mortas após 5
recebimentos), 3 tabelas DynamoDB sob demanda e o bucket S3 privado e
criptografado.

### `infra/app.yaml`: CloudFormation, stack app
- Grupos de segurança (**R8**): balanceador aberto na porta 80; entrada aceita
  8080 **só do grupo do balanceador**; trabalho não aceita nada além de SSH;
  SSH (22) **só do IP da equipe**; portal aceita 80 só dos trabalhadores e da
  equipe.
- ALB + target group com health check `GET /saude` a cada 10 s; 2 falhas
  seguidas tiram a instância (~20 s).
- **Launch template**: imagem, tipo, `LabInstanceProfile` (credenciais pelo
  papel, nenhuma chave no código), IMDSv2 obrigatório e **user data**, que é o
  script que roda na primeira inicialização: grava a configuração, baixa o
  código do S3 e roda `instalar.sh`.
- **Auto Scaling Groups** com sub-redes nas duas zonas: o grupo mantém o
  número de instâncias e as espalha entre as zonas. Se uma cai, ele cria
  outra. O da entrada usa a saúde do ALB (`HealthCheckType: ELB`).
- `UpdatePolicy`: código novo → troca uma instância por vez.

### `infra/instalar.sh`
Roda dentro da instância: instala o Python 3.11, cria um ambiente virtual,
instala as dependências e registra o serviço no **systemd**, que inicia no
boot e reinicia o processo se ele cair.

### `scripts/`
- `implantar.sh` (**R6**): stack base → empacota o código (o nome do pacote é
  o hash do conteúdo) → descobre a AMI, o IP da equipe e a chave → stack app
  → espera a entrada ficar saudável. Pode rodar de novo à vontade: o
  CloudFormation só aplica diferenças.
- `desligar.sh`: remove só a stack app (EC2 + ALB, que gastam crédito).
- `remover.sh`: remove tudo depois da apresentação.
- `escalar.sh N`: muda o número de trabalhadores (medição do R2).
- `status.sh`: instâncias e zonas, saúde no ALB, mensagens na fila.
- `logs.sh`: log ao vivo de uma instância por SSH.

### `testes/`
`local.sh` sobe tudo no computador com o **moto**, que simula DynamoDB, SQS e
S3. Serve para desenvolver sem gastar crédito e foi usado para testar a queda
de trabalhador com `kill -9` e com SIGTERM.

---

## 4. Requisitos da lauda → onde estão

| Req. | Onde |
|---|---|
| R1 serviços separados | `entrada/` e `trabalhador/`, em instâncias diferentes, comunicando por REST (ALB) e SQS. Cada um tem dados próprios (seção 3) |
| R2 paralelo | `ThreadPoolExecutor(THREADS)` em `processar_lote` + lotes distribuídos entre instâncias. Medição: `escalar.sh 1/2` + `cliente.py medir` |
| R3 comunicação | `requisitar` (portal), `Api.chamar` (cliente), `CONFIG_AWS`/`CONFIG_SQS` (AWS). Idempotência: `Idempotency-Key` + transações condicionais |
| R4 dados | DynamoDB/S3/SQS (3 zonas, automático). `ConsistentRead=True` na situação; GSI (eventual) no histórico |
| R5 falhas | 2 trabalhadores em 2 zonas na mesma fila; heartbeat + SIGTERM + conclusão condicional; ALB com `/saude` para a entrada |
| R6 script | `scripts/implantar.sh` + `infra/*.yaml` |
| R7 custo | Pricing Calculator (seção 8) |
| R8 segurança | sem credencial no repositório (`.gitignore`, LabInstanceProfile); SSH só do `IpEquipe`; banco sem senha, com acesso por papel IAM (ver pergunta 9) |

---

## 5. Comunicação (base para a seção 4 do documento)

| Chamada | Protocolo | Prazo | Tentativas | Espera entre elas | Efeito duplicado |
|---|---|---|---|---|---|
| Cliente/painel → entrada `POST /verificacoes` | REST via ALB | 3 s | 4 | 0,5; 1; 2 s | `Idempotency-Key` + transação com `attribute_not_exists` |
| Cliente/painel → entrada `GET` | REST via ALB | 3 s | 4 | 0,5; 1; 2 s | leitura: repetir não muda nada |
| Entrada → DynamoDB / SQS / S3 | HTTPS (SDK) | 2 s conexão, 5 s resposta | 4 | exponencial com aleatoriedade (modo standard) | transação condicional; `mapear` repetido é inofensivo |
| Trabalhador → SQS `ReceiveMessage` | HTTPS | 2 s / 25 s (long polling de 20 s) | 4 + laço próprio | SDK; laço: 2, 4, 8... até 30 s | leitura |
| Trabalhador → SQS heartbeat / `DeleteMessage` | HTTPS | 2 s / 25 s | 4 | SDK | idempotentes por natureza |
| Trabalhador → DynamoDB | HTTPS | 2 s / 10 s | 4 (+5 na transação em conflito) | SDK; transação: 0,2; 0,4; 0,8; 1,6 s | condição `status = PENDENTE` |
| Trabalhador → S3 `PutObject` | HTTPS | 2 s / 10 s | 4 | SDK | chave fixa por lote: refazer sobrescreve com o mesmo conteúdo |
| Trabalhador → portal (página e cada link) | HTTP | 2 s conexão, 2 s leitura | 3 (só timeout, conexão e 5xx) | 0,5; 1 s | GET/HEAD são leituras |

## 6. Dados e consistência (base para a seção 5)

| Dado | Onde fica | Quem escreve | Quem lê | Cópia | Pode vir desatualizado? |
|---|---|---|---|---|---|
| Situação da verificação em andamento (status, lotes concluídos, quem está com cada lote) | DynamoDB `verificacoes` | entrada (cria), trabalho (atualiza o andamento) | entrada, trabalho | 3 zonas (automático) | **Não**: `ConsistentRead=True` |
| Histórico de verificações anteriores | índice `por-host` da mesma tabela | DynamoDB (projeção automática) | entrada (`GET /verificacoes`) | o próprio índice é uma cópia assíncrona | **Sim**: em geral menos de 1 s; declaramos "alguns segundos" |
| Chave de idempotência | DynamoDB `idempotencia` (TTL 24 h) | entrada | entrada | 3 zonas | **Não**: condição na escrita + leitura consistente |
| Lotes (páginas, status, quem concluiu) | DynamoDB `lotes` | trabalho | trabalho | 3 zonas | **Não**: leitura consistente + condição |
| Resultado de cada lote | S3 `resultados/` | trabalho | trabalho | ≥ 3 zonas | Não: o S3 tem leitura forte após escrita |
| Relatório final | S3 `relatorios/` | trabalho | entrada | ≥ 3 zonas | Não |
| Pedidos aguardando (mapear/lote) | SQS `pedidos` | entrada, trabalho | trabalho | várias zonas | não se aplica; entrega "pelo menos uma vez", por isso a proteção contra repetição |
| Mensagens que falharam 5 vezes | SQS `mortas` | SQS | equipe | várias zonas | não se aplica |

## 7. Falhas (base para a seção 6; tempos a medir na AWS)

| O que falha | O que o usuário percebe | O que a arquitetura faz |
|---|---|---|
| Instância do trabalho encerrada com lote em andamento | só demora mais | SIGTERM → mensagem devolvida na hora → a outra instância refaz o lote; o ASG cria uma substituta |
| Instância do trabalho morre sem aviso | só demora mais | heartbeat para → em ≤ 45 s a mensagem reaparece → a outra refaz; a conclusão condicional impede contar duas vezes |
| Instância da entrada cai | requisição em curso nela falha; o cliente repete (mesma chave) e cai na outra | ALB tira a instância após 2 falhas no `/saude` (~20 s); o ASG substitui |
| Zona inteira fora | idem | a outra zona tem entrada e trabalho; DynamoDB, S3 e SQS continuam (multi-AZ) |
| Resposta do POST se perde na rede | nada; o cliente repete | mesma chave → mesmo pedido |
| Mensagem entregue duas vezes | nada | lote já CONCLUIDO → mensagem descartada |
| Erro que se repete numa mensagem | o pedido fica parado | após 5 tentativas a mensagem vai para a fila de mortas, para investigar |
| DynamoDB/SQS instável | 503 "tente de novo com a mesma chave" | o SDK já tentou 4 vezes |

**Medido no teste local (moto, kill -9 e SIGTERM):** pedido concluído com
2.000 links e 540 quebrados, igual ao gabarito, nenhum lote contado duas vezes.
Com SIGTERM, a outra instância pegou o lote assim que terminou o lote em que
estava. Com `kill -9`, o lote reapareceu ~45 s depois.

---

## 8. Decisões e alternativas descartadas (base para a seção 8)

1. **DynamoDB em vez de RDS Multi-AZ.** Os dados são acessados por chave (o id
   da verificação). Não há junções. O DynamoDB não tem senha (acesso pelo
   `LabRole`, o que resolve o R8 sem guardar senha), já replica em 3 zonas, não
   leva 10–15 min para criar e custa centavos. Ainda oferece os dois modos de
   leitura que o tema pede: consistente (situação atual) e eventual (histórico
   via GSI). *Descartado:* RDS com Multi-AZ, o item mais caro do exemplo do
   professor (~US$ 29/mês), com senha para proteger e criação lenta.
2. **Fila SQS em vez de REST direto da entrada ao trabalhador.** Com REST, se
   o trabalhador cair o pedido se perde, e o usuário fica esperando a resposta
   longa.
3. **Dividir o pedido em lotes de páginas em vez de uma mensagem por pedido.**
   Com uma mensagem só, uma única instância faria o pedido inteiro: duas
   instâncias não deixariam o pedido mais rápido (R2), e uma falha refaria
   tudo do zero. Com lotes, as duas dividem o pedido e a falha refaz só um
   lote.
4. **Heartbeat de visibilidade em vez de invisibilidade longa fixa.** Com
   180 s fixos (folga para o lote mais lento), a recuperação demoraria até
   3 min. Com o heartbeat, a invisibilidade é de 45 s e se renova enquanto a
   instância está viva.
5. **Auto Scaling Group em vez de instâncias soltas.** O grupo recria a
   instância que caiu e mantém uma em cada zona.
6. **CloudFormation em vez de só comandos `aws ec2 run-instances`.** O modelo
   descreve o estado final, e rodar de novo só aplica diferenças (idempotente).
   Com uma sequência de comandos, rodar duas vezes criaria tudo em dobro.
7. **Duas stacks (base e app)** para remover o que gasta crédito (EC2 e ALB)
   sem perder os dados.

---

## 9. Perguntas prováveis

1. **Por que esse padrão?** Ver seção 1: o processamento é longo e
   divisível, e o pedido não pode se perder na falha.
2. **O que é idempotência e como vocês garantem?** Executar duas vezes tem o
   mesmo efeito que uma. Na entrada: `Idempotency-Key` + transação com
   `attribute_not_exists(chave)`. No trabalho: conclusão do lote condicional
   (`status = PENDENTE`) + `ADD` dos contadores **na mesma transação**.
3. **Por que a transação? Não bastava atualizar o lote e depois somar?** Se a
   instância morresse entre as duas escritas, o lote ficaria CONCLUIDO sem ter
   sido somado, e ninguém somaria depois. Ou o contrário: somado e ainda
   PENDENTE, e seria somado de novo.
4. **E se duas instâncias processarem o mesmo lote ao mesmo tempo?** As duas
   testam os links (desperdício, mas sem efeito colateral: são leituras), as
   duas gravam o mesmo arquivo no S3, e só a primeira transação passa. A
   segunda recebe `ConditionalCheckFailed` e não soma nada.
5. **O que é tempo de invisibilidade?** Depois que um consumidor recebe a
   mensagem, o SQS a esconde dos outros por esse tempo. Se ela não for
   apagada até lá, volta a aparecer. Aqui são 45 s, renovados a cada 15 s.
6. **Por que o prazo de 2 s nos links?** O portal responde em milissegundos;
   2 s é bem acima do normal. Os links lentos de verdade (6 s) estouram o prazo
   e contam como quebrados, depois de 3 tentativas.
7. **Por que não repetir em 404?** Porque não é passageiro: a resposta seria a
   mesma. Repetir só gastaria tempo.
8. **Leitura consistente × eventual no DynamoDB?** Os dados ficam em 3 cópias.
   A escrita é confirmada quando a maioria grava. A leitura eventual pode
   cair numa cópia que ainda não recebeu a escrita; a consistente vai à cópia
   líder. A situação do pedido usa a consistente, e o histórico usa o GSI,
   que é sempre eventual.
9. **"O banco aceita conexões só do grupo de segurança dos serviços": como
   fica com DynamoDB?** O DynamoDB não fica dentro da VPC e não tem grupo de
   segurança. O controle de acesso é por identidade (IAM): só quem tem o papel
   `LabRole` (as nossas instâncias) consegue ler e gravar. Além disso, o
   tráfego passa pelo endpoint de VPC e não pela internet. Não existe senha
   para vazar.
10. **Onde estão as credenciais?** Em lugar nenhum do código. As instâncias
    usam o `LabInstanceProfile`: o SDK pega credenciais temporárias no
    serviço de metadados. No nosso computador, ficam em `~/.aws/credentials`,
    que está fora do repositório.
11. **O que o health check faz?** O ALB chama `GET /saude` a cada 10 s. Duas
    falhas seguidas tiram a instância do balanceamento; duas respostas boas a
    trazem de volta.
12. **Por que o `/saude` não consulta o banco?** Se consultasse, um problema
    no DynamoDB derrubaria as duas instâncias do balanceador ao mesmo tempo, e
    nem as consultas que funcionariam seriam atendidas.
13. **O trabalho não tem balanceador. Como tem tolerância a falha?** As duas
    instâncias consomem a mesma fila. A lauda aceita "atrás de um balanceador
    OU consumindo a mesma fila".
14. **Dois serviços gravam na tabela `verificacoes`. Isso não fere a
    independência?** A tabela é da entrada, que define o formato e cria o
    item. O trabalho só atualiza os campos de andamento. É o mesmo arranjo do
    exemplo do professor (situação escrita por entrada e trabalho). A
    alternativa seria o trabalho avisar a entrada por outra fila, mas aí a
    situação chegaria atrasada, e ela precisa ser a mais recente.
15. **O que é o user data?** O script que a EC2 roda na primeira
    inicialização. O nosso grava a configuração, baixa o código do S3 e
    instala o serviço.
16. **Por que o código vai pelo S3 e não por `git clone`?** O repositório é
    privado: clonar exigiria um token, ou seja, uma credencial. E assim a
    instância recebe exatamente a versão que implantamos.
17. **O que é IMDSv2?** É o serviço de metadados da instância, em 169.254.169.254.
    A versão 2 exige pedir um token antes (PUT), o que protege contra ataques
    em que um site força a instância a fazer um GET para lá.
18. **Por que HEAD?** Pede só o cabeçalho, sem baixar o corpo. É mais rápido e
    gasta menos banda.
19. **O que acontece com a fila de mortas?** Mensagem que falhou 5 vezes vai
    para lá em vez de ficar travando o trabalhador para sempre. A equipe
    investiga.
20. **Como o tempo melhora com 2 instâncias se cada pedido é um só?** O
    pedido vira 10 mensagens de lote; as duas instâncias pegam lotes
    diferentes ao mesmo tempo.
21. **Thread ou processo?** Thread, porque o trabalho é esperar a rede (I/O).
    O GIL do Python é liberado durante a espera, então as threads rodam de
    fato em paralelo. Para CPU (ex.: hash, OCR), seriam processos.

---

## 10. Pendências que só dá para fazer na AWS
- [ ] Primeira implantação e conferência (`status.sh`, painel, `enviar --acompanhar`)
- [ ] Tempo com 1 e com 2 instâncias (`escalar.sh` + `medir`), 3 medições de cada
- [ ] Teste de falha com horários (`falha --automatico`), 2 ou 3 vezes
- [ ] Estimativa na AWS Pricing Calculator, com o link salvo. Ponto de partida
      (us-east-1, 730 h/mês; **conferir os preços na calculadora**):
      5 × t3.micro (2 entrada, 2 trabalho, 1 portal), 5 volumes EBS gp3 de 8 GB,
      1 ALB, **7 IPv4 públicos** (5 instâncias + 2 do ALB, US$ 0,005/h cada,
      cerca de US$ 3,65/mês por IP), DynamoDB sob demanda, S3 < 1 GB e SQS
      (1 milhão de requisições/mês grátis).
      Ideias de redução para o documento: o portal só existe para o teste; os
      trabalhadores em sub-rede privada (sem IP público); entrada em t3.nano.
- [ ] Diagrama da arquitetura com protocolo em cada seta e zona de cada instância
- [ ] Documento (8 páginas) e ensaio cronometrado
