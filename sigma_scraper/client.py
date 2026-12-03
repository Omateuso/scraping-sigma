"""Cliente HTTP do SIGMA (headless, sem IE). Uma instância = uma sessão de usuário."""
import re
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = "https://sigma.rio.rj.gov.br"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36"


class SigmaError(Exception):
    pass


def page_title(html: str) -> str:
    m = re.search(r"<title>\s*(.*?)\s*</title>", html, re.I | re.S)
    return m.group(1).strip() if m else ""


class SigmaClient:
    base = BASE

    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        # O SIGMA (F5) recusa conexões novas de vez em quando ("Connection refused"). Tenta de novo (~45 s no total)
        # SÓ falha de conexão: a requisição ainda não foi enviada, então repetir é seguro até em POST. Erro de leitura não repete.
        retry = Retry(total=None, connect=5, read=0, status=0, other=0, backoff_factor=1.5, allowed_methods=None)
        self.s.mount("https://", HTTPAdapter(max_retries=retry))
        self.s.mount("http://", HTTPAdapter(max_retries=retry))
        self.matricula = self.cpf = ""  # guardados só para o logoff; a senha nunca é guardada

    def get(self, tela: str) -> str:
        r = self.s.get(f"{BASE}/lang1/{tela}IspecViewCust.asp", timeout=30)
        r.encoding = "cp1252"
        return r.text

    def get_path(self, path: str) -> str:
        """GET de um caminho relativo à raiz do SIGMA (ex.: 'relweb_lista.asp')."""
        r = self.s.get(f"{BASE}/{path.lstrip('/')}", timeout=60)
        r.encoding = "cp1252"
        return r.text

    def xmit(self, campos: dict, referer_tela: str) -> str:
        """Envia uma tela (campos sem o prefixo IN) — equivale ao grabData()+submit do site."""
        r = self.s.post(f"{BASE}/xmit.asp", data=campos, timeout=60,
                        headers={"Referer": f"{BASE}/lang1/{referer_tela}IspecViewCust.asp"})
        r.encoding = "cp1252"
        return r.text

    def logoff(self, matricula: str = "", cpf: str = "") -> str:
        """Encerra a sessão no SIGMA como o usuário faria: login com a senha 'fim'.
        Funciona mesmo sem estar logado neste cliente (libera sessão presa). Devolve a mensagem do SIGMA."""
        matricula, cpf = matricula or self.matricula, cpf or self.cpf
        if not (matricula or cpf):
            raise SigmaError("Informe matrícula (ou CPF).")
        # sessão NOVA: com o cookie da sessão logada o SIGMA trata o 'fim' como dado da tela atual e não desloga
        novo = SigmaClient()
        novo.get("LOGON")
        html = novo.xmit({"CDSELECAOASP": "", "CDMATRIC": matricula, "NRCPF": cpf,
                          "CDSENHA1": "fim", "CDENTER": "@"}, "LOGON")
        m = re.search(r'var texto="([^"]*)"', html)
        return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

    def login(self, senha: str, matricula: str = "", cpf: str = ""):
        if not (matricula or cpf) or not senha:
            raise SigmaError("Informe matrícula (ou CPF) e senha.")
        self.get("LOGON")  # abre a sessão ASP
        html = self.xmit({"CDSELECAOASP": "", "CDMATRIC": matricula, "NRCPF": cpf,
                          "CDSENHA1": senha, "CDENTER": "@"}, "LOGON")
        # shortcut: sucesso = tela SISTE; ajustar se o SIGMA mudar o título
        if "SISTE" not in page_title(html).upper():
            # Falha = 302 de volta ao LOGON; o motivo vem em `var texto="ERRO ..."` (MensagemErro)
            m = re.search(r'var texto="([^"]*)"', html)
            motivo = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
            # recusa sem mensagem = quase sempre sessão já aberta para essa matrícula
            motivo = motivo or "sem mensagem do SIGMA. Se você estiver logado no SIGMA, faça Logoff e tente de novo"
            raise SigmaError(f"Login recusado pelo SIGMA: {motivo}")
        self.matricula, self.cpf = matricula, cpf
        return html
