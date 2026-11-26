"""API web + tela de login. Rodar: python -m sigma_scraper.app"""
import json
import os
from pathlib import Path
import secrets
from flask import Flask, Response, abort, jsonify, request
import threading
from .client import SigmaClient, SigmaError
from .flow import Job, RELATORIOS, rodar
from .mail import MailError, testar_login

app = Flask(__name__)
MAILS: dict[str, tuple[str, str]] = {}  # token do webmail -> (usuário, senha), só em memória
JOBS: dict[str, Job] = {}
SESSIONS: dict[str, SigmaClient] = {}  # shortcut: memória de 1 processo, trocar por Redis/DB se houver >1 worker

PAGE = r"""<!doctype html><meta charset=utf-8><title>SIGMA</title>
<style>*{box-sizing:border-box}body{margin:0;padding:16px;font:16px sans-serif}
#f{width:100%;max-width:560px;margin:24px auto;display:flex;flex-direction:column;gap:10px;min-width:0}
#f>*{min-width:0;max-width:100%}input[name],button{width:100%}
#out,#prog{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;margin:0}.col li{overflow-wrap:anywhere}#mailbox input,#mailbox>button{display:block;width:100%;margin-top:6px}</style>
<form id=f>
<h3>Login SIGMA</h3>
<p style="background:#fff3cd;padding:8px;border-radius:6px;font-size:14px;margin:0">
⚠️ Se você estiver logado no SIGMA (Edge/modo IE ou outra aba), faça <b>Logoff</b> antes. O SIGMA aceita só uma sessão por matrícula e recusa o login sem avisar.</p>
<input name=matricula placeholder="Matrícula" autocomplete=username>
<input name=cpf placeholder="CPF (só se não tiver matrícula)">
<input name=senha type=password placeholder="Senha" autocomplete=current-password>
<button>Entrar no SIGMA</button>
<div class=col id=mailbox><b>Webmail</b> (para C125R e C128R, que chegam por e-mail)
<input id=mu placeholder="E-mail" autocomplete=off><input id=mp type=password placeholder="Senha do e-mail" autocomplete=off>
<button type=button id=ml>Entrar no e-mail</button></div>
<style>.col{flex:1 1 0;min-width:0;border:1px solid #ccc;border-radius:6px;padding:6px}.col>button{width:auto}.col ul{list-style:none;margin:6px 0 0;padding:0;max-height:220px;overflow:auto;font-size:14px}
.col li{display:flex;gap:6px;align-items:center;padding:2px 0}.col li button{width:24px;padding:0;flex:none}</style>
<div style="display:flex;gap:10px;align-items:flex-start">
<div class=col><b>Disponíveis</b> <button type=button id=todos>Selecionar todos</button><ul id=disp></ul></div>
<div class=col><b>Solicitação (<span id=n>0</span>)</b> <button type=button id=limpar>Limpar</button><ul id=sel></ul></div></div>
<div id=rels style="display:flex;gap:10px"><label><input type=checkbox value=C100R checked> C100R</label><label><input type=checkbox value=C115R> C115R</label><label><input type=checkbox value=C125R> C125R</label><label><input type=checkbox value=C128R> C128R</label></div>
<button type=button id=go>Gerar relatórios</button>
<ol id=prog style="padding-left:20px"></ol>
<button type=button id=lo>Logoff SIGMA</button><pre id=out></pre></form>
<script>lo.onclick=async()=>{const d=Object.fromEntries(new FormData(f));
const r=await fetch('/api/logoff',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({matricula:d.matricula,cpf:d.cpf})});out.textContent=JSON.stringify(await r.json(),null,1)};
var TOKEN='';
var MAILTOKEN='',ALL=[],SEL=new Set();
ml.onclick=async()=>{const r=await fetch('/api/webmail/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:mu.value,senha:mp.value})});
const j=await r.json();MAILTOKEN=j.token||'';mp.value='';out.textContent=j.ok?'Logado no e-mail.':j.erro};
const li=(x,b)=>'<li><button type=button data-c="'+x.codigo+'">'+b+'</button>'+x.codigo+' '+x.nome+'</li>';
function draw(){disp.innerHTML=ALL.filter(x=>!SEL.has(x.codigo)).map(x=>li(x,'+')).join('');
sel.innerHTML=ALL.filter(x=>SEL.has(x.codigo)).map(x=>li(x,'−')).join('');n.textContent=SEL.size}
disp.onclick=e=>{const c=e.target.dataset.c;if(c){SEL.add(c);draw()}};
sel.onclick=e=>{const c=e.target.dataset.c;if(c){SEL.delete(c);draw()}};
todos.onclick=()=>{ALL.forEach(x=>SEL.add(x.codigo));draw()};
limpar.onclick=()=>{SEL.clear();draw()};
fetch('/api/almoxarifados').then(r=>r.json()).then(a=>{ALL=a;draw()});
f.onsubmit=async e=>{e.preventDefault();
const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(f)))});
const j=await r.json();TOKEN=j.token||'';out.textContent=j.ok?'Logado no SIGMA.':j.erro};
go.onclick=async()=>{prog.innerHTML='';
const r=await fetch('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json','X-Token':TOKEN,'X-Mail-Token':MAILTOKEN},body:JSON.stringify({almoxarifados:[...SEL],relatorios:[...rels.querySelectorAll('input:checked')].map(i=>i.value)})});
const j=await r.json();if(!j.ok){out.textContent=j.erro;return}
const t=setInterval(async()=>{const e=await (await fetch('/api/jobs/'+j.id)).json();
prog.innerHTML=e.passos.map(p=>'<li>'+(p.status=='feito'?'✅ ':p.status=='erro'?'❌ ':'⏳ ')+p.msg+'</li>').join('');
out.textContent=e.erro?e.erro:(e.concluido?'Concluído. Arquivos: '+e.arquivos.join(', ')+' (SIGMA deslogado)'+(e.emails_pendentes.length?'. Aguardando e-mail: '+e.emails_pendentes.map(p=>p.relatorio+' '+p.almoxarifado).join(', '):''):'');
if(e.avisos.length)out.textContent+='\n\n'+e.avisos.join('\n');
if(e.concluido)clearInterval(t)},1500)};
</script>"""


@app.get("/")
def index():
    return PAGE


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    c = SigmaClient()
    try:
        c.login(d.get("senha", ""), d.get("matricula", "").strip(), d.get("cpf", "").strip())
    except SigmaError as e:
        return jsonify(ok=False, erro=str(e)), 401
    token = secrets.token_urlsafe(24)
    SESSIONS[token] = c
    return jsonify(ok=True, token=token)


@app.get("/api/almoxarifados")
def almoxarifados():
    """Lista de almoxarifados e quais relatórios se aplicam a cada um (almoxarifados.json)."""
    return jsonify(json.loads(Path("almoxarifados.json").read_text(encoding="utf-8")))


@app.post("/api/webmail/login")
def webmail_login():
    d = request.get_json(silent=True) or {}
    user, senha = d.get("email", "").strip(), d.get("senha", "")
    if not user or not senha:
        return jsonify(ok=False, erro="Informe e-mail e senha do webmail."), 400
    try:
        testar_login(user, senha)
    except MailError as e:
        return jsonify(ok=False, erro=str(e)), 401
    t = secrets.token_urlsafe(24)
    MAILS[t] = (user, senha)
    return jsonify(ok=True, token=t)


@app.post("/api/jobs")
def criar_job():
    """Gera relatórios em segundo plano. O fluxo sempre desloga do SIGMA no final (a sessão do token acaba)."""
    token = request.headers.get("X-Token", "")
    d = request.get_json(silent=True) or {}
    rels = [r for r in d.get("relatorios", ["C100R"]) if r in RELATORIOS]
    todos = json.loads(Path("almoxarifados.json").read_text(encoding="utf-8"))
    pedidos = set(map(str, d.get("almoxarifados", [])))
    amx = [a for a in todos if a["codigo"] in pedidos]
    if not rels or not amx:
        return jsonify(ok=False, erro="Escolha ao menos um relatório e um almoxarifado da lista."), 400
    por_email = any(RELATORIOS[r]["entrega"] == "email" for r in rels)
    mail = MAILS.get(request.headers.get("X-Mail-Token", ""))
    if por_email and not mail:
        return jsonify(ok=False, erro="C125R e C128R chegam por e-mail: faça login no webmail primeiro."), 400
    c = SESSIONS.pop(token, None)
    if not c:
        return jsonify(ok=False, erro="Faça login primeiro."), 401
    MAILS.pop(request.headers.get("X-Mail-Token", ""), None)  # credencial do webmail vale para 1 execução
    job = Job()
    JOBS[job.id] = job
    threading.Thread(target=rodar, args=(c, amx, rels, job, mail), daemon=True).start()
    return jsonify(ok=True, id=job.id)


@app.get("/api/jobs/<job_id>")
def ver_job(job_id):
    job = JOBS.get(job_id)
    return (jsonify(job.estado()), 200) if job else (jsonify(erro="job inexistente"), 404)


@app.post("/api/logout")
def logout():
    c = SESSIONS.pop(request.headers.get("X-Token", ""), None)
    if c:
        c.logoff()  # o SIGMA só aceita 1 sessão por matrícula: libera a vaga
    return jsonify(ok=True)


@app.post("/api/logoff")
def logoff():
    """Libera a sessão do SIGMA (login com senha 'fim'), mesmo sem token. Não precisa de senha."""
    d = request.get_json(silent=True) or {}
    try:
        msg = SigmaClient().logoff(d.get("matricula", "").strip(), d.get("cpf", "").strip())
    except SigmaError as e:
        return jsonify(ok=False, erro=str(e)), 400
    for t in [t for t, c in SESSIONS.items() if (c.matricula, c.cpf) == (d.get("matricula", "").strip(), d.get("cpf", "").strip())]:
        SESSIONS.pop(t)
    return jsonify(ok=True, sigma=msg)


# --- Só para mapear telas durante o desenvolvimento (SIGMA_DEBUG=1). Remover/ficar desligado em produção. ---
def _debug_client():
    if os.environ.get("SIGMA_DEBUG") != "1":
        abort(404)
    c = SESSIONS.get(request.headers.get("X-Token", ""))
    if not c:
        abort(401)
    return c


@app.get("/api/debug/tela/<tela>")
def debug_get(tela):
    return Response(_debug_client().get(tela), mimetype="text/plain; charset=utf-8")


@app.get("/api/debug/raw/<path:caminho>")
def debug_raw(caminho):
    return Response(_debug_client().get_path(caminho), mimetype="text/plain; charset=utf-8")


@app.post("/api/debug/xmit/<tela>")
def debug_xmit(tela):
    c = _debug_client()
    return Response(c.xmit(request.get_json() or {}, tela), mimetype="text/plain; charset=utf-8")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
