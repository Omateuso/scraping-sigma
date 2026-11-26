"""Leitura dos e-mails do SIGMA por IMAP (somente leitura). O e-mail é identificado pelo CONTEÚDO do anexo
(código do relatório + código do almoxarifado no cabeçalho), não pelo assunto."""
import email
import imaplib
import os
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime

HOST = os.environ.get("IMAP_HOST", "imap.skymail.net.br")  # servidor real (MX Skymail); igedes.org.br:993 é a hospedagem do site e recusa a senha do e-mail

REMETENTE = os.environ.get("SIGMA_MAIL_FROM", "iplanrio-gds2-rotinas-e-jobs@prefeitura.rio")  # quem envia os relatórios


class MailError(Exception):
    pass


def _conectar(user: str, senha: str) -> imaplib.IMAP4_SSL:
    try:
        m = imaplib.IMAP4_SSL(HOST, 993, timeout=30)
        m.login(user, senha)
        return m
    except imaplib.IMAP4.error:
        raise MailError("E-mail ou senha do webmail inválidos.") from None
    except OSError as e:
        raise MailError(f"Não consegui conectar ao servidor de e-mail ({HOST}): {e}") from None


def testar_login(user: str, senha: str) -> None:
    _conectar(user, senha).logout()


def _identificar(dados: bytes, relatorios: set[str]):
    """(relatório, almoxarifado) lidos do cabeçalho do .txt, ou None se não for um relatório pedido.
    Formatos reais: C125R -> 'ALMOXARIFADO  00049958 - NOME'; C128R -> 'C128R   49959   Material em Transito'."""
    cab = dados[:4000].decode("cp1252", "replace")
    rel = re.search(r"\b(" + "|".join(map(re.escape, relatorios)) + r")\b", cab)
    if not rel:
        return None
    amx = re.search(r"ALMOXARIFADO\s*:?\s*0*(\d+)", cab, re.I) or re.search(re.escape(rel.group(1)) + r"\s+0*(\d+)\b", cab)
    return (rel.group(1), amx.group(1)) if amx else None


def extrair_anexos(msg: email.message.Message, relatorios: set[str]) -> list[dict]:
    """Anexos reconhecidos como relatório. Anexos não reconhecidos voltam com relat=None (diagnóstico)."""
    out, vistos_anexo = [], False
    for parte in msg.walk():
        nome = parte.get_filename()
        if not nome:
            continue
        vistos_anexo = True
        dados = parte.get_payload(decode=True) or b""
        ident = _identificar(dados, relatorios)
        if ident:
            out.append({"relat": ident[0], "almox": ident[1], "arquivo": nome, "dados": dados})
        else:
            cab = re.sub(r"\s+", " ", dados[:150].decode("cp1252", "replace")).strip()
            out.append({"relat": None, "arquivo": nome, "tipo": parte.get_content_type(), "inicio": cab})
    if not vistos_anexo:
        out.append({"relat": None, "arquivo": "(sem anexo)", "tipo": msg.get_content_type(), "inicio": ""})
    return out


def _pastas(m: imaplib.IMAP4_SSL) -> list[str]:
    """INBOX + pastas de spam/lixo eletrônico (o e-mail do SIGMA às vezes cai lá)."""
    _, linhas = m.list()
    return ["INBOX"] + _pastas_spam(linhas)


def _pastas_spam(linhas) -> list[str]:
    spam = []
    for l in linhas:
        t = l.decode("utf-8", "replace") if isinstance(l, bytes) else str(l)
        mm = re.match(r'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<nome>.+)$', t)
        if not mm:
            continue
        nome = mm.group("nome").strip().strip('"')
        if r"\junk" in mm.group("flags").lower() or re.search(r"spam|junk|lixo", nome, re.I):
            spam.append(nome)
    return spam


def buscar(user: str, senha: str, desde: datetime, relatorios: set[str], vistos: set) -> list[dict]:
    """Anexos de relatório recebidos a partir de `desde` (aware), na caixa de entrada e no spam.
    `vistos` guarda (pasta, UID) já lidos (evita reler)."""
    m = _conectar(user, senha)
    try:
        achados = []
        dia = (desde - timedelta(days=1)).strftime("%d-%b-%Y")
        for pasta in _pastas(m):
            if m.select(f'"{pasta}"', readonly=True)[0] != "OK":  # readonly: não marca nada como lido
                continue
            _, d = m.uid("search", None, "FROM", REMETENTE, "SINCE", dia)
            for uid in d[0].split():
                if (pasta, uid) in vistos:
                    continue
                vistos.add((pasta, uid))
                _, x = m.uid("fetch", uid, "(BODY.PEEK[])")
                msg = email.message_from_bytes(x[0][1])
                try:
                    recebido = parsedate_to_datetime(msg["Date"]).astimezone(timezone.utc)
                except (TypeError, ValueError):
                    recebido = datetime.now(timezone.utc)
                if recebido < desde:
                    continue  # antigo
                for a in extrair_anexos(msg, relatorios):
                    a["recebido"], a["pasta"] = recebido, pasta
                    a["assunto"] = str(make_header(decode_header(msg["Subject"] or "")))[:80]
                    achados.append(a)
        return achados
    finally:
        m.logout()


if __name__ == "__main__":  # auto-teste sem rede
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Date"] = "Thu, 26 Nov 2026 15:52:40 -0300"
    msg.set_content("relatório")
    txt = "SIGMA   Instituto\nC125R   Consumo das UCMs\nALMOXARIFADO  00053779 - X   REFERENCIA\n".encode("cp1252")
    msg.add_attachment(txt, maintype="text", subtype="plain", filename="rel.txt")
    msg.add_attachment(b"nada", maintype="text", subtype="plain", filename="outro.txt")
    r = extrair_anexos(email.message_from_bytes(msg.as_bytes()), {"C125R", "C128R"})
    assert [(a["relat"], a.get("almox")) for a in r] == [("C125R", "53779"), (None, None)], r
    assert r[1]["arquivo"] == "outro.txt" and r[1]["inicio"] == "nada"
    c128 = b"SIGMA  Instituto\r\nC128R           49959            Material em Transito  REFER: JANEIRO\r\nAlmoxarifado Documento\r\n"
    assert _identificar(c128, {"C125R", "C128R"}) == ("C128R", "49959")
    assert _identificar(b"C125R\nALMOXARIFADO: 00053779 - X", {"C125R"}) == ("C125R", "53779")  # formato antigo também
    linhas = [br'(\HasNoChildren) "." "INBOX"', br'(\HasNoChildren \Junk) "." "Junk"',
              br'(\HasNoChildren) "/" "Lixo Eletr&APQ-nico"', br'(\HasNoChildren \Sent) "." "Sent"']
    assert _pastas_spam(linhas) == ["Junk", "Lixo Eletr&APQ-nico"], _pastas_spam(linhas)
    print("mail.py self-test ok")
