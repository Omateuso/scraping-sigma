# Scraping SIGMA (sigma.rio.rj.gov.br) — instruções para o Claude

Alvo: https://sigma.rio.rj.gov.br/lang1/C314TIspecViewCust.asp (ASP clássico, só funciona no Internet Explorer).

## Objetivo final
O scraper vai rodar **dentro de um sistema web já existente** (servidor/backend). Portanto:
- O código final NÃO pode depender de IE, de janela de desktop, nem de `agent-desktop`.
- Deve ser um módulo/serviço de backend, chamável por rota/job do sistema existente, devolvendo JSON.
- Antes de implementar, leia o sistema existente (linguagem, framework, estrutura de pastas, como ele faz HTTP, config/segredos, jobs, testes) e **siga os padrões dele**. Não crie stack nova. Se a stack não estiver clara, pergunte.

## Duas fases (não misturar)

### Fase 1 — Descoberta (local, só para entender o site)
Ferramenta: `agent-desktop` (instalado globalmente, v1.3.1; no PowerShell, aspas em refs: `'@s123:e8'`).
O usuário abre o IE e faz o login manualmente; o Claude NÃO digita nem guarda a senha.
1. `agent-desktop snapshot --app iexplore -i` para ver campos, botões e tabelas.
2. Mapear o fluxo: login → navegação → página `C314TIspecViewCust.asp` → campos/tabelas a extrair.
3. Capturar as **requisições HTTP reais** que o IE faz (URL, método, parâmetros de form/query, cookies, headers, encoding — provavelmente ISO-8859-1/windows-1252). Usar Fiddler/Charles, ou F12 → Rede do IE/Edge modo IE. Salvar em `docs/fluxo-http.md`.
4. Saídas de snapshot/capturas contêm dados privados: guardar em `scratch/` (no .gitignore), nunca commitar.

### Fase 2 — Implementação web (o que vai para produção)
Reproduzir o fluxo da Fase 1 **por HTTP puro**, sem navegador:
1. Cliente HTTP com cookie jar/sessão (ASP usa `ASPSESSIONID...`). Reutilizar o cliente HTTP que o sistema já usa.
2. `login()`: POST do formulário com os campos achados na Fase 1; validar sucesso (ex.: ausência do form de login na resposta) e falhar com erro claro.
3. `fetchPage()`: GET/POST da `C314TIspecViewCust.asp` com os parâmetros mapeados; decodificar com o charset correto.
4. `parse()`: extrair dados do HTML com um parser de HTML da stack (cheerio/BeautifulSoup/etc.), retornando objetos tipados. HTML de ASP antigo costuma ser tabela aninhada: usar seletores estáveis (texto de rótulo, posição relativa), não índices frágeis.
5. Re-login automático se a sessão expirar; timeout e retry com backoff; rate limit educado (poucas requisições, sem paralelismo agressivo).
6. Expor como serviço/rota/job conforme o padrão do sistema existente.

### Se HTTP puro não bastar
(JS que monta a página, ActiveX, `document.all`, scripts só-IE.) Ordem de preferência:
1. Replicar a chamada que o script faz (ainda HTTP).
2. Browser headless no servidor (Playwright/Chromium) com user-agent de IE, ou Edge em modo IE só se o servidor for Windows. Registrar a decisão e o motivo.
Nunca usar `agent-desktop` em produção: ele controla desktop local e não existe em ambiente web/servidor.

## Segurança e regras
- Credenciais só via variáveis de ambiente/secret manager do sistema existente. Nunca no código, logs, fixtures ou git.
- Não logar HTML bruto com dados pessoais; mascarar dados sensíveis em logs.
- Confirmar com o usuário que ele tem autorização para acessar/extrair esses dados e os termos do SIGMA (sistema da Prefeitura do Rio).
- Testes: salvar 1–2 páginas HTML **anonimizadas** em `fixtures/` e testar o `parse()` contra elas (sem rede).

## Achados da Fase 1
- O SIGMA roda no **Edge em modo IE** (processo `msedge.exe`, título "... - Internet Explorer"), não em `iexplore.exe`. Usar `agent-desktop snapshot --app msedge -i --compact`.
- A árvore de acessibilidade do modo IE é legível. Tela de logon (`LOGONIspecViewCust.asp`): campos `DIVCDMATRIC` (matrícula), `DIVNRCPF`, `DIVCDSENHA1` (senha), botão `DIVCDENTER`. É uma emulação de terminal (ispecview): cada tela é um formulário com campos `DIV<NOME>` e botão Enter. Mapear cada tela pelos `automation_id`.

## Decisão: HTTP puro, sem IE (confirmado em 26/11/2026)
Requisito do usuário: **não pode exigir modo IE nem ação manual** de quem usa o sistema web.
Teste feito: `curl` com User-Agent de Chrome (sem IE) recebe o HTML normal do logon. O site é ASP clássico renderizado no servidor; o "IE-only" é só front-end. Logo o scraper faz HTTP direto, sem navegador.

Mecânica do SIGMA (ispecview), válida para todas as telas:
- Cada tela é `https://sigma.rio.rj.gov.br/lang1/<TELA>IspecViewCust.asp` (ex.: LOGON, SISTE = seleção de módulo).
- Envio: `POST https://sigma.rio.rj.gov.br/xmit.asp` (form `controller`) com campo hidden `CDSELECAOASP` mais um campo por campo da tela, **sem o prefixo `IN`** (tela de logon: `CDMATRIC`, `NRCPF`, `CDSENHA1`, `CDENTER`). O JS `grabData()` copia `IN<CAMPO>` → `<CAMPO>`; o botão Enter envia `CDENTER` com o valor do `INDUMMYCDENTER` (`@`; `clearButtons()` zera quando não é Enter). Logon exige matrícula ou CPF + senha (6 dígitos).
- Navegação por módulo/tela: `IrPara('<TELA>')` (na tela SISTE: `FORMCDPRXTELA.INCDPRXTELA`, botão "Transmitir").
- Sessão por cookie `ASPSESSIONID...` (+ cookies `TS...` de balanceador); usar cookie jar. O HTML vem em Windows-1252.
- Os `automation_id` do agent-desktop (`DIVCDMATRIC` etc.) correspondem aos campos `IN<CAMPO>` da tela: servem para descobrir os nomes dos campos de cada tela nova, e o JS `grabData()` da página mostra o conjunto exato a enviar.
- Pendente: capturar o POST real de cada tela (menu → gestão de estoques → C100R...) para confirmar `CDSELECAOASP` e a ordem dos campos.

## Fluxo mapeado por HTTP (testado em 26/11/2026)
- **Logoff:** login com senha `fim` (matrícula/CPF + `CDSENHA1=fim`). Só 1 sessão por matrícula; recusa silenciosa = já logado.
- Navegação = `POST xmit.asp` com `CDSELECAOASP=""`, `CDPRXTELA=<tela destino>`, `CDSELECAO=<item da lista>`, `CDENTER=@`. O servidor guarda a tela atual da sessão (é um terminal): enviar na ordem.
  1. Após login estamos em `SISTE`. `CDPRXTELA=C001M` → vai para `S002C` (aviso) → `CDPRXTELA=C001M` de novo → menu `C001M` (Gestão de Estoques).
  2. De `C001M`: `CDPRXTELA=C304M` → menu de relatórios (lista com C100R, C115R, C125R, C128R...). Digitar o código do relatório direto em `CDPRXTELA` NÃO funciona ("TELA NAO CADASTRADA").
  3. De `C304M`: `CDSELECAO=C100R` (item da lista) + `CDENTER=@` → abre a tela de parâmetros genérica **`C314T`** (`INCDRELAT=C100R`).
- Tela `C314T` (todos os relatórios): enviar `POST xmit.asp` (Referer C314T) com `CDSELECAOASP="", CDPRXTELA="", WEBSESSION=<valor do hidden>, CDENTER=@` + campos (sem prefixo IN):
  `CDAMX` almoxarifado · `CDAMXDEST` UC · `NRCGCB1/DVCGC1` CNPJ · `CDGRUPO/CDCLASSE/CDSUBCLASS/NRSEQMAT/DV1MAT/DV2MAT` código do material · `DDDATA1/MMDATA1/AADATA1` data início · `DDDATA2/MMDATA2/AADATA2` data fim · `NRNTF` nº documento · `AVAL2` alfabético/numérico (`A`) · `STSTATUS` · **`AVAL1` = "Imprimir" (`T` todos, `M` >0, `Z` zero)** · `TPMATERIAL` · `TPDOCTOP` · `TPOPER` · `NRDIAS` · **`CDIMPRE` = impressora** (`888` = TXT/PDF na lista do SIGMA; `999` = e-mail; `9999999999` = e-mail com anexo, conforme requisito) · `QTCOPIAS`.
- **C100R testado**: `CDAMX=53779, AVAL2=A, AVAL1=T, CDIMPRE=888` → resposta "C100R INICIADO, AGUARDE A IMPRESSAO...". A lista de pedidos 888 é `GET /relweb_lista.asp` (link na própria tela). O campo `CDAMX` vem pré-preenchido com o almoxarifado do usuário (49958).
- **Lista 888 e download (testado):** `GET /relweb_lista.asp` lista os pedidos DA SESSÃO ATUAL (some ao deslogar; arquivos ficam até 2h só enquanto logado). Ela só atualiza no 1º acesso ou com `POST relweb_lista.asp opcao=atualizar` ("Atualizar Lista"). Cada linha tem `GeraTxt('<sessao>-REL<COD>.TXT','<kb>')` → baixar com `POST /RELWEB_TXT.asp arquivo=<nome>&tamanho=<kb>`. O nome do arquivo é fixo por relatório na sessão: baixar cada um antes de pedir o próximo. C100R apareceu na lista em ~10 s. **Baixar tudo ANTES do logoff.**
- **Logoff correto:** a senha `fim` só funciona numa sessão NOVA (sem cookies da sessão logada). `SigmaClient.logoff()` já faz isso.
- **Progresso visível:** `sigma_scraper/flow.py` (`Job` com etapas feito/andamento/erro). API: `POST /api/jobs` `{almoxarifados:[...]}` (header `X-Token`) → `{id}`; `GET /api/jobs/<id>` → etapas, erro, arquivos. A tela mostra ✅/⏳/❌ por etapa. O job sempre desloga no final.
- C100R testado ponta a ponta para o almoxarifado 53779 (arquivo em `saida/`, ~60 KB, 1 pedido por almoxarifado). Pendente: C115R, C125R (webmail), restante dos almoxarifados e conferir se o C100R aceita a lista inteira.
- **Os 4 relatórios usam a mesma tela `C314T`**; só mudam os campos (`flow.RELATORIOS`). Para trocar de relatório na mesma sessão: de `C314T`, `CDPRXTELA=C304M` e depois `CDSELECAO=<REL>`. Enviar também os `<select>` com a opção padrão (TPMATERIAL=C, TPDOCTOP=01, TPOPER=R), como o navegador.
  - C115R: datas 01/01/<ano> a hoje + `CDIMPRE=888` → lista 888 (testado, .txt baixado).
  - C125R: material = `99 99 99 999 9 9` (11 noves) + datas + `AVAL1=M` + `CDIMPRE=9999999999` → e-mail (pedido aceito "INICIADO"; webmail pendente).
  - C128R: datas + `CDIMPRE=9999999999` → e-mail (pedido aceito; só para os 26 almoxarifados do 49958 ao 53632).
- `POST /api/jobs` `{almoxarifados:[codigos], relatorios:[...]}`; relatórios que não se aplicam ao almoxarifado são pulados (almoxarifados.json). Entregas por e-mail ficam em `emails_pendentes` até o webmail ser integrado.
- (histórico) Pendente: ler `relweb_lista.asp` (formato da lista/links do .txt, tempo de espera), mapear C115R/C125R/C128R, webmail.

## Requisitos do fluxo (do usuário)
Entrada: lista de códigos de almoxarifado (`almoxarifados.json`). Todas as datas: início = 1º de janeiro do ano atual, fim = dia da execução.
Navegação: *selecionar modo > gestão de estoques > Enter > relatório desejado*.

| Relatório | Parâmetros | Entrega |
|---|---|---|
| Posição de estoque (C100R) | almoxarifado = lista de códigos; imprimir = `T`; impressora = `888` quando o campo existir; Enter | Abrir a lista de relatórios pedidos e ler/baixar lá |
| Consumo das UCMs – geral (C125R) | código do material = `99999999999` (11 noves); datas; imprimir = `M`; impressora = `9999999999` | Chega por **webmail** como anexo .txt |
| Relação de documentos por período (C115R) | datas; impressora = `888`; Enter | Lista de relatórios no SIGMA, baixar o .txt |
| Materiais em trânsito (C128R) | datas; impressora = `9999999999` | Chega por **webmail** como anexo .txt |

Códigos de almoxarifado (C100R): 53779, 53780, 53781, 53782, 53783, 53784, 53785, 53786, 53787, 53788. **C128R não se aplica a esses almoxarifados.** A lista completa (36 almoxarifados: estes 10 + 26 do 49958 ao 53632, que recebem TODOS os relatórios inclusive C128R) está em `almoxarifados.json`, com os relatórios aplicáveis a cada um. Ainda a confirmar na tela se o C100R aceita a lista inteira num pedido ou exige um pedido por código.

**Autenticação:** quem usa o sistema web informa as credenciais numa **interface gráfica** (login normalmente = matrícula + senha, sem CPF; às vezes CPF no lugar da matrícula). O módulo recebe `(matricula | cpf, senha)` em runtime; nada de credencial fixa em `.env` de produção, nada gravado em disco/log, e a sessão (cookie) fica só em memória por usuário.

Webmail: entrar, aguardar o e-mail do SIGMA do dia com o .txt. Se não chegar em tempo limite, refazer a requisição no SIGMA. Se chegar duplicado, usar só um (deduplicar por relatório + data/hora; processar uma vez). Implementado por IMAP (ver seção Webmail).

## Estrutura do repositório
```
CLAUDE.md                 # este arquivo (leia inteiro antes de mexer)
README.md                 # resumo e como rodar
almoxarifados.json        # 36 almoxarifados + relatórios que se aplicam a cada um
requirements.txt          # flask, requests
sigma_scraper/client.py   # SigmaClient: login/logoff, GET de tela, POST xmit.asp (HTTP puro, sem IE)
sigma_scraper/flow.py     # navegação C001M→C304M→C314T, pedidos, lista 888, download, espera de e-mails, Job (progresso)
sigma_scraper/mail.py     # IMAP somente leitura (INBOX + Spam), identificação do anexo pelo conteúdo
sigma_scraper/app.py      # API Flask + tela de teste (login SIGMA, webmail, seleção de almoxarifados, progresso)
saida/                    # .txt baixados (gitignored: contém dados reais)
```

## API (contrato para integrar)
Todas as respostas são JSON. Sessões e jobs ficam **em memória** de 1 processo.
- `POST /api/login` `{matricula|cpf, senha}` → `{ok, token}` (login no SIGMA; recusa sem mensagem = matrícula já logada em outro lugar).
- `POST /api/webmail/login` `{email, senha}` → `{ok, token}` (valida IMAP em `imap.skymail.net.br`; só necessário para C125R/C128R).
- `GET /api/almoxarifados` → lista `[{codigo, nome, relatorios:[...]}]`.
- `POST /api/jobs` headers `X-Token` (SIGMA) e `X-Mail-Token` (webmail, se C125R/C128R) corpo `{almoxarifados:[codigos], relatorios:["C100R","C115R","C125R","C128R"]}` → `{ok, id}`. Roda em segundo plano, **consome o token do SIGMA** e **sempre desloga do SIGMA no fim** (mesmo com erro).
- `GET /api/jobs/<id>` → `{passos:[{msg,status: andamento|feito|erro}], concluido, erro, arquivos:[caminhos em saida/], emails_pendentes, avisos}`. A UI faz polling a cada 1,5 s e mostra ✅/⏳/❌.
- `POST /api/logoff` `{matricula|cpf}` → libera a sessão do SIGMA (login com senha `fim` numa sessão nova), mesmo sem token. `POST /api/logout` (header `X-Token`) idem para a sessão do token.
- `/api/debug/*` só existe com `SIGMA_DEBUG=1` (mapeamento de telas). **Nunca ligar em produção.**
Variáveis de ambiente: `PORT` (padrão 5000), `IMAP_HOST` (padrão `imap.skymail.net.br`), `SIGMA_MAIL_FROM` (padrão `iplanrio-gds2-rotinas-e-jobs@prefeitura.rio`), `SIGMA_DEBUG`.

## Webmail (verificado em 26/11/2026)
- `webmail.igedes.org.br` é Roundcube (hospedagem Skymail). **Não automatizar a tela**: usar IMAP `imap.skymail.net.br:993` (SSL, certificado `*.skymail.net.br`). `igedes.org.br:993` é a hospedagem do site e recusa a senha do e-mail.
- E-mail dos relatórios: remetente `iplanrio-gds2-rotinas-e-jobs@prefeitura.rio`, assunto `SIGMA - Solicitacao de relatorio On Line`, anexo `RELC125R.TXT` / `RELC128R.TXT` (text/plain, cp1252). Chegam na **INBOX e também no Spam**, e **duplicados** (2–5x): fica o primeiro de cada (relatório, almoxarifado). Relatório sem movimento chega pequeno (~1–2 KB), mas chega.
- Identificação pelo conteúdo do anexo: C125R `ALMOXARIFADO  00049958 - NOME` (sem dois-pontos); C128R `C128R           49959   Material em Transito` (almoxarifado na linha do código). Conferido em e-mails reais: 16 de 16 anexos do dia reconhecidos.
- Espera: confere a cada 20 s, 15 vezes por rodada, até 2 rodadas; se não chegar, refaz só o pedido que faltou. E-mail do SIGMA que chega e não é reconhecido vira `avisos` na tela (assunto, anexo, início do conteúdo).
- Multiusuário: cada usuário informa a PRÓPRIA caixa. Só caixas Skymail são suportadas sem configurar `IMAP_HOST`.

## Como implementar no sistema web CRVG
1. **Leia o código do CRVG primeiro** (linguagem, framework, autenticação, como roda jobs/filas, onde guarda arquivos) e siga os padrões dele. Se a stack não estiver clara, pergunte. Não invente stack nova.
2. **Caminho recomendado: microsserviço.** Rodar este repositório como serviço interno e o CRVG chamar a API acima (`POST /api/jobs` + polling de `GET /api/jobs/<id>`). Funciona com qualquer linguagem. Colocar atrás do CRVG: HTTPS, autenticação do CRVG na frente, rede interna, sem expor a porta publicamente.
3. **Alternativa (CRVG em Python):** importar `sigma_scraper.client.SigmaClient`, `sigma_scraper.flow.rodar/Job` e `sigma_scraper.mail` direto.
4. **Alternativa (outra linguagem, sem microsserviço):** reimplementar `client.py` (requests + cookie jar, `POST /xmit.asp`) e o fluxo descrito em "Fluxo mapeado por HTTP" e "Webmail".
5. A interface do CRVG deve ter: login no SIGMA (matrícula ou CPF + senha), login no webmail (para C125R/C128R), seleção de almoxarifados (lista com **+**, "Selecionar todos", "Limpar"), escolha de relatórios, **progresso por etapa visível** e aviso para dar Logoff no SIGMA antes. Use `index` de `sigma_scraper/app.py` como referência de comportamento.
6. Produção: servidor WSGI (waitress/gunicorn) com **1 processo** (as sessões/jobs são memória local; para vários workers trocar `SESSIONS`/`JOBS`/`MAILS` por Redis/DB), timeouts altos, `SIGMA_DEBUG` desligado, `saida/` em volume com limpeza (arquivos têm dados reais) e entrega dos .txt ao CRVG (download/armazenamento) em vez de ler do disco do serviço.
7. Limites do SIGMA: 1 sessão por matrícula (nunca rodar 2 jobs da mesma matrícula juntos), sessão ASP ~20 min, requisições da mesma sessão em série, volume baixo. Os arquivos da lista 888 só existem enquanto logado (baixar antes do logoff). O SIGMA (F5) às vezes recusa conexões novas (`Connection refused`, errno 111): `SigmaClient` repete só falhas de conexão (5x, ~45 s, seguro até em POST) e o polling da lista tolera falha passageira.

## Segurança e privacidade (repositório público)
- **Nunca** commitar credenciais, `.env`, e-mails/matrículas reais, nem `saida/`, `scratch/` (dados reais de estoque da Prefeitura).
- A senha do SIGMA e a do e-mail só existem em memória durante a execução e nunca são logadas. Só matrícula/CPF é guardada na sessão (para o logoff).
- Antes de qualquer teste real, confirmar autorização para acessar o SIGMA/webmail; usar volume baixo.

## Status
- [x] Login/logoff por HTTP, sem IE · [x] C100R e C115R ponta a ponta (lista 888 → .txt) · [x] C125R/C128R: pedido + leitura IMAP (INBOX+Spam) reconhecendo e-mails reais
- [x] API + tela de teste com progresso, seleção de almoxarifados e webmail
- [ ] Teste ponta a ponta completo de C125R/C128R com a versão final e dos 36 almoxarifados
- [ ] Integração no CRVG (stack a confirmar)
