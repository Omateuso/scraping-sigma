# Scraping SIGMA

Gera relatórios do SIGMA (Prefeitura do Rio, `sigma.rio.rj.gov.br`) **por HTTP, sem Internet Explorer/Edge modo IE**, e baixa os .txt (pela lista de relatórios do SIGMA ou pelo e-mail). Pensado para ser integrado a um sistema web.

Relatórios: **C100R** (posição de estoque), **C115R** (documentos por período), **C125R** (consumo das UCMs) e **C128R** (material em trânsito). 36 almoxarifados em `almoxarifados.json`.

## Rodar localmente
No Windows: dois cliques em **`iniciar.bat`** (instala as dependências na 1ª vez, sobe o servidor e abre o navegador). Ou manualmente:
```bash
pip install -r requirements.txt
python -m sigma_scraper.app        # http://127.0.0.1:5000  (PORT=5001 para outra porta)
```
Na tela: login no SIGMA → login no webmail (C125R/C128R) → escolha almoxarifados (**+**) e relatórios → acompanhe as etapas. Arquivos em `saida/`.

## Integração
Veja [CLAUDE.md](CLAUDE.md): contrato da API, como funciona o SIGMA (terminal ASP, 1 sessão por matrícula), leitura IMAP do e-mail e o passo a passo para implementar no sistema web CRVG.

> Não há credenciais neste repositório. Use apenas com autorização de acesso ao SIGMA e ao e-mail.
