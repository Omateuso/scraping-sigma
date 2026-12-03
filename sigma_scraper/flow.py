"""Fluxo dos relatórios do SIGMA com progresso visível (etapa a etapa)."""
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from .client import SigmaClient, SigmaError, page_title
from .mail import buscar as mail_buscar

SAIDA = Path("saida")  # onde os .txt baixados são gravados


class Job:
    """Progresso de uma execução: lista de etapas com estado (feito / andamento / erro)."""

    def __init__(self):
        self.id = uuid.uuid4().hex[:10]
        self.passos: list[dict] = []
        self.concluido = False
        self.erro = ""
        self.arquivos: list[str] = []
        self.emails_pendentes: list[dict] = []
        self.avisos: list[str] = []
        self._lock = threading.Lock()

    def etapa(self, msg: str):
        with self._lock:
            if self.passos and self.passos[-1]["status"] == "andamento":
                self.passos[-1]["status"] = "feito"
            self.passos.append({"msg": msg, "status": "andamento"})

    def detalhe(self, msg: str):  # atualiza o texto da etapa atual (ex.: "tentativa 3/18")
        with self._lock:
            if self.passos:
                self.passos[-1]["msg"] = msg

    def fim(self, erro: str = ""):
        with self._lock:
            if self.passos:
                self.passos[-1]["status"] = "erro" if erro else "feito"
            self.erro, self.concluido = erro, True

    def estado(self) -> dict:
        with self._lock:
            return {"id": self.id, "passos": list(self.passos), "concluido": self.concluido,
                    "erro": self.erro, "arquivos": list(self.arquivos),
                    "emails_pendentes": list(self.emails_pendentes), "avisos": list(self.avisos)}


def _texto(html: str) -> str:
    m = re.search(r'var texto="([^"]*)"', html)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def _ir(c: SigmaClient, tela_atual: str, esperado: str | None = None, **campos) -> str:
    """Envia a tela atual e confere em qual tela o SIGMA caiu (é um terminal: a ordem importa)."""
    base = {"CDSELECAOASP": "", "CDPRXTELA": "", "CDSELECAO": "", "CDENTER": "@"}
    html = c.xmit({**base, **campos}, tela_atual)
    if esperado and page_title(html).upper() != esperado:
        raise SigmaError(f"Esperava a tela {esperado}, o SIGMA abriu '{page_title(html)}': {_texto(html)}")
    return html


def abrir_relatorio(c: SigmaClient, codigo: str, job: Job) -> str:
    """SISTE -> Gestão de Estoques -> menu Relatórios -> tela de parâmetros C314T. Devolve o HTML da tela."""
    job.etapa("Abrindo Gestão de Estoques")
    _ir(c, "SISTE", "S002C", CDPRXTELA="C001M")
    job.etapa("Confirmando o aviso (Enter)")
    _ir(c, "S002C", "C001M")
    job.etapa("Abrindo o menu de Relatórios")
    _ir(c, "C001M", "C304M", CDPRXTELA="C304M")
    job.etapa(f"Abrindo o relatório {codigo}")
    return _ir(c, "C304M", "C314T", CDSELECAO=codigo)


def _lista(c: SigmaClient, atualizar: bool = True) -> list[dict]:
    """Lê a lista 888. 'Atualizar Lista' é obrigatório: ela só se atualiza no 1º acesso ou nesse botão."""
    if atualizar:
        r = c.s.post(f"{c.base}/relweb_lista.asp", data={"opcao": "atualizar", "bt1": "Atualizar Lista"}, timeout=60)
    else:
        r = c.s.get(f"{c.base}/relweb_lista.asp", timeout=60)
    r.encoding = "cp1252"
    out = []
    for tr in re.findall(r"<tr>\s*<td class=\"dadoscentro\">.*?</tr>", r.text, re.S):
        cel = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        arq = re.search(r"GeraTxt\('([^']+)','(\d+)'\)", tr)
        if arq and len(cel) >= 4:
            out.append({"relat": cel[0].strip(), "descricao": cel[1].strip(), "datahora": cel[2].strip(),
                        "kb": cel[3].strip(), "arquivo": arq.group(1), "tamanho": arq.group(2)})
    return out


def _baixar_txt(c: SigmaClient, item: dict) -> bytes:
    r = c.s.post(f"{c.base}/RELWEB_TXT.asp", data={"arquivo": item["arquivo"], "tamanho": item["tamanho"]}, timeout=120)
    r.raise_for_status()
    return r.content


def pedir_e_baixar(c: SigmaClient, job: Job, relat: str, webs: str, campos: dict, nome: str,
                   tentativas: int = 36, espera: int = 10) -> str:
    """Envia o pedido na tela C314T, espera aparecer na lista 888, baixa o .txt. Devolve o caminho salvo."""
    antes = {(i["relat"], i["datahora"]) for i in _lista(c)}
    job.etapa(f"Enviando o pedido {relat} ({nome})")
    html = _ir(c, "C314T", "C314T", WEBSESSION=webs, **campos)
    msg = _texto(html)
    if "INICIADO" not in msg.upper():
        raise SigmaError(f"O SIGMA não iniciou o {relat}: {msg}")
    job.etapa(f"Aguardando {relat} ({nome}) na lista de relatórios")
    for n in range(1, tentativas + 1):
        time.sleep(espera)
        try:
            novos = [i for i in _lista(c) if i["relat"] == relat and (i["relat"], i["datahora"]) not in antes]
        except requests.RequestException:  # SIGMA instável (já tentou de novo): é uma espera, tenta na próxima volta
            novos = []
        job.detalhe(f"Aguardando {relat} ({nome}) na lista de relatórios, tentativa {n}/{tentativas}")
        if novos:
            break
    else:
        raise SigmaError(f"{relat} ({nome}) não apareceu na lista em {tentativas * espera}s")
    job.etapa(f"Baixando o .txt de {relat} ({nome})")
    item = novos[-1]
    SAIDA.mkdir(exist_ok=True)
    dest = SAIDA / f"{relat}_{nome}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    dest.write_bytes(_baixar_txt(c, item))
    job.arquivos.append(str(dest))
    return str(dest)


def _padroes_selects(html: str) -> dict:
    """Valor que o navegador enviaria nos <select> da tela (opção marcada, senão a 1ª)."""
    out = {}
    for m in re.finditer(r'<select name= ?"IN(\w+)"[^>]*>(.*?)</select>', html, re.I | re.S):
        ops = re.findall(r'<option([^>]*)value ?= ?"?([^">\s]*)"?([^>]*)>', m.group(2), re.I)
        marcada = [v for a, v, b in ops if "selected" in (a + b).lower()]
        if ops:
            out[m.group(1)] = (marcada or [ops[0][1]])[0]
    return out


def _datas() -> dict:
    """Período dos relatórios: 1º de janeiro do ano atual até hoje."""
    h = time.localtime()
    return {"DDDATA1": "01", "MMDATA1": "01", "AADATA1": str(h.tm_year),
            "DDDATA2": f"{h.tm_mday:02d}", "MMDATA2": f"{h.tm_mon:02d}", "AADATA2": str(h.tm_year)}


# Parâmetros de cada relatório (nomes dos campos da tela C314T, sem prefixo IN) e como o arquivo chega.
RELATORIOS = {
    "C100R": {"entrega": "lista", "campos": lambda: {"AVAL1": "T", "CDIMPRE": "888"}},
    "C115R": {"entrega": "lista", "campos": lambda: {**_datas(), "CDIMPRE": "888"}},
    # código do material = 11 noves (grupo 99, classe 99, subclasse 99, seq 999, dv 9, dv 9)
    "C125R": {"entrega": "email", "campos": lambda: {
        "CDGRUPO": "99", "CDCLASSE": "99", "CDSUBCLASS": "99", "NRSEQMAT": "999", "DV1MAT": "9", "DV2MAT": "9",
        **_datas(), "AVAL1": "M", "CDIMPRE": "9999999999"}},
    "C128R": {"entrega": "email", "campos": lambda: {**_datas(), "CDIMPRE": "9999999999"}},
}


def pedir_email(c: SigmaClient, job: Job, relat: str, webs: str, campos: dict, nome: str, pend: dict) -> None:
    """Envia o pedido; o arquivo chega por e-mail (ver aguardar_emails)."""
    job.etapa(f"Enviando o pedido {relat} ({nome}), resposta chega por e-mail")
    msg = _texto(_ir(c, "C314T", "C314T", WEBSESSION=webs, **campos))
    if "INICIADO" not in msg.upper():
        raise SigmaError(f"O SIGMA não iniciou o {relat}: {msg}")
    pend[(relat, nome)] = {"campos": campos, "pedido_em": datetime.now(timezone.utc)}
    job.emails_pendentes.append({"relatorio": relat, "almoxarifado": nome})


def _trocar(c: SigmaClient, rel: str) -> tuple[str, dict]:
    """De C314T para a tela de parâmetros de outro relatório. Devolve (WEBSESSION, selects padrão)."""
    _ir(c, "C314T", "C304M", CDPRXTELA="C304M")
    html = _ir(c, "C304M", "C314T", CDSELECAO=rel)
    return re.search(r'name="WEBSESSION" value="(\d+)"', html).group(1), _padroes_selects(html)


def aguardar_emails(c: SigmaClient, job: Job, pend: dict, mail: tuple[str, str],
                    espera: int = 20, tentativas: int = 15, rodadas: int = 2) -> None:
    """Espera os e-mails (tentativas x espera s por rodada). Se faltar algum, refaz SÓ o pedido que faltou.
    Duplicados são ignorados: fica o primeiro recebido de cada (relatório, almoxarifado)."""
    vistos: set[bytes] = set()
    faltam = dict(pend)
    rels = {r for r, _ in pend}
    for rodada in range(1, rodadas + 1):
        job.etapa(f"Aguardando e-mails ({len(pend) - len(faltam)}/{len(pend)} recebidos), rodada {rodada}/{rodadas}")
        for n in range(1, tentativas + 1):
            desde = min(p["pedido_em"] for p in faltam.values()) - timedelta(minutes=1)
            for a in sorted(mail_buscar(mail[0], mail[1], desde, rels, vistos), key=lambda x: x["recebido"]):
                if a["relat"] is None:  # chegou do remetente do SIGMA mas não bateu: mostra o motivo na tela
                    job.avisos.append(f"E-mail do SIGMA não reconhecido: assunto '{a['assunto']}', anexo '{a['arquivo']}' "
                                      f"({a['tipo']}), começa com: '{a['inicio'][:80]}'")
                    continue
                chave = (a["relat"], a["almox"])
                if chave not in faltam:
                    continue  # duplicado ou não pedido agora
                SAIDA.mkdir(exist_ok=True)
                dest = SAIDA / f"{a['relat']}_{a['almox']}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
                dest.write_bytes(a["dados"])
                job.arquivos.append(str(dest))
                faltam.pop(chave)
                job.emails_pendentes[:] = [e for e in job.emails_pendentes if (e["relatorio"], e["almoxarifado"]) != chave]
            job.detalhe(f"Aguardando e-mails ({len(pend) - len(faltam)}/{len(pend)} recebidos), "
                        f"rodada {rodada}/{rodadas}, verificação {n}/{tentativas}")
            if not faltam:
                return
            time.sleep(espera)
        if rodada < rodadas:  # não chegou: refaz a requisição só do que faltou
            job.etapa(f"E-mails não chegaram, refazendo {len(faltam)} pedido(s) no SIGMA")
            atual = None
            for (rel, amx), p in faltam.items():
                if atual != rel:
                    webs, padrao = _trocar(c, rel)
                    atual = rel
                msg = _texto(_ir(c, "C314T", "C314T", WEBSESSION=webs, **{**padrao, **p["campos"]}))
                if "INICIADO" not in msg.upper():
                    raise SigmaError(f"O SIGMA não reiniciou o {rel}: {msg}")
                p["pedido_em"] = datetime.now(timezone.utc)
    raise SigmaError("E-mail não recebido: " + ", ".join(f"{r} {a}" for r, a in faltam))


def rodar(c: SigmaClient, almoxarifados: list[dict], relatorios: list[str], job: Job,
          mail: tuple[str, str] | None = None):
    """almoxarifados = itens de almoxarifados.json. Sempre desloga do SIGMA no final (1 sessão por matrícula).
    `mail` = (usuário, senha) do webmail, obrigatório para relatórios entregues por e-mail."""
    try:
        pend: dict = {}
        primeiro = True
        for rel in relatorios:
            alvo = [a for a in almoxarifados if rel in a["relatorios"]]  # ex.: C128R não vale para 53779-53788
            if not alvo:
                continue
            if primeiro:
                html, primeiro = abrir_relatorio(c, rel, job), False
                webs, padrao = re.search(r'name="WEBSESSION" value="(\d+)"', html).group(1), _padroes_selects(html)
            else:
                job.etapa(f"Trocando para o relatório {rel}")
                webs, padrao = _trocar(c, rel)  # o navegador envia os <select> com a opção padrão (Consumo/Resumo)
            for a in alvo:
                campos = {**padrao, "CDAMX": a["codigo"], "AVAL2": "A", **RELATORIOS[rel]["campos"]()}
                if RELATORIOS[rel]["entrega"] == "lista":
                    pedir_e_baixar(c, job, rel, webs, campos, a["codigo"])
                else:
                    pedir_email(c, job, rel, webs, campos, a["codigo"], pend)
        if pend:
            aguardar_emails(c, job, pend, mail)
        job.etapa("Concluído")
        job.fim()
    except Exception as e:  # noqa: BLE001 - qualquer falha vira erro visível no progresso
        job.fim(f"{type(e).__name__}: {e}")
    finally:
        try:
            c.logoff()
        except Exception:  # noqa: BLE001
            pass
