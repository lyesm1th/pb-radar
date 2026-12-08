"""Local browser block editor. No cloud service, no email transmission."""
import base64
import json
import queue
import secrets
import threading
import webbrowser
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .mailhunt_blocks import decode_blocks,encode_blocks,check_images
from .mailhunt_attachments import attach
from .mailhunt_batch import add_marketing_content

PAGE=r"""<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MailHunt · Редактор листа</title><style>
*{box-sizing:border-box}body{margin:0;background:#101b2b;color:#e7edf5;font:15px Arial,sans-serif}header{padding:16px 24px;background:#18283c;display:flex;gap:12px;align-items:center;flex-wrap:wrap}h1{font-size:20px;margin:0 auto 0 0}button,input,textarea,select{font:inherit;border:1px solid #39516d;border-radius:6px;padding:9px;background:#101b2b;color:#e7edf5}button{cursor:pointer;background:#24528a}button:hover{background:#3568a2}.primary{background:#b62938}.layout{display:grid;grid-template-columns:minmax(300px,420px) 1fr;min-height:85vh}.edit{padding:20px;overflow:auto}.preview{padding:20px;background:#26374b;text-align:center}.block{background:#1b2b40;border:1px solid #354a63;padding:12px;border-radius:9px;margin:12px 0}.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.row strong{margin-right:auto}textarea,input[type=url]{width:100%;margin:8px 0}textarea{min-height:85px;resize:vertical}input[type=color]{padding:3px;width:42px;height:36px}iframe{background:white;border:0;border-radius:8px;width:100%;max-width:760px;height:75vh;margin:12px auto;display:block}#status{color:#f7c96b;min-height:20px}small{color:#b6c4d6}@media(max-width:800px){.layout{grid-template-columns:1fr}}</style>
<header><h1>MailHunt / Редактор HTML-листа</h1><button id="desktop">Комп’ютер</button><button id="mobile">Телефон</button><button class="primary" id="apply">Застосувати до листа</button></header>
<div class="layout"><section class="edit"><div class="row" id="add"></div><p><small>Зображення додаються в MailHunt із режимом «В тілі листа». Відписка та підпис додаються автоматично.</small></p><div id="blocks"></div><div id="status" role="status"></div></section><section class="preview"><strong>Вигляд одержувача</strong><iframe id="preview" sandbox title="Попередній перегляд листа"></iframe></section></div>
<script>
let blocks=[],images=[],rev=0,timer;
const $=id=>document.getElementById(id), labels={heading:'Заголовок',text:'Текст',button:'Кнопка',image:'Зображення',divider:'Розділювач'};
function el(tag,txt){let e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;return e}
function btn(txt,fn){let e=el('button',txt);e.onclick=fn;return e}
function change(){clearTimeout(timer);let n=++rev;timer=setTimeout(async()=>{try{let r=await fetch('preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(blocks)});let j=await r.json();if(n!==rev)return;if(!r.ok)throw Error(j.error);$('preview').srcdoc=j.html;$('status').textContent='';}catch(e){if(n===rev)$('status').textContent=e.message}},160)}
function render(){let root=$('blocks');root.replaceChildren();blocks.forEach((b,i)=>{let card=el('div');card.className='block';let bar=el('div');bar.className='row';bar.append(el('strong',labels[b.type]),btn('↑',()=>{if(i){[blocks[i-1],blocks[i]]=[blocks[i],blocks[i-1]];render()}}),btn('↓',()=>{if(i<blocks.length-1){[blocks[i+1],blocks[i]]=[blocks[i],blocks[i+1]];render()}}),btn('×',()=>{blocks.splice(i,1);render()}));card.append(bar);
if(['heading','text','button'].includes(b.type)){let t=el('textarea');t.value=b.text||'';t.placeholder=labels[b.type];t.oninput=()=>{b.text=t.value;change()};card.append(t);let row=el('div');row.className='row';let c=el('input');c.type='color';c.value=b.color;c.title='Колір';c.oninput=()=>{b.color=c.value;change()};let a=el('select');for(let [v,l] of [['left','Ліворуч'],['center','По центру'],['right','Праворуч']]){let o=el('option',l);o.value=v;a.append(o)}a.value=b.align;a.onchange=()=>{b.align=a.value;change()};row.append(c,a);if(b.type==='text'){let l=el('label',' Жирний');let x=el('input');x.type='checkbox';x.checked=b.bold;x.onchange=()=>{b.bold=x.checked;change()};l.prepend(x);row.append(l)}card.append(row);if(b.type==='button'){let u=el('input');u.type='url';u.placeholder='https://...';u.value=b.url||'';u.oninput=()=>{b.url=u.value;change()};card.append(u)}}
if(b.type==='image'){let s=el('select');images.forEach((name,n)=>{let o=el('option',name);o.value=n;s.append(o)});s.value=b.index;s.onchange=()=>{b.index=Number(s.value);change()};card.append(s);if(!images.length)card.append(el('p','Спочатку додайте зображення у MailHunt.'))}root.append(card)});change()}
for(let k of Object.keys(labels))$('add').append(btn('+ '+labels[k],()=>{if(k==='image'&&!images.length){$('status').textContent='Додайте зображення у MailHunt та відкрийте редактор заново.';return}blocks.push(k==='image'?{type:k,index:0}:k==='divider'?{type:k}:{type:k,text:'',color:k==='button'?'#24528a':'#222222',align:'left',bold:false,...(k==='button'?{url:'https://'}:{})});render()}));
$('desktop').onclick=()=>$('preview').style.maxWidth='760px';$('mobile').onclick=()=>$('preview').style.maxWidth='375px';
$('apply').onclick=async()=>{try{let r=await fetch('apply',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(blocks)});let j=await r.json();if(!r.ok)throw Error(j.error);$('status').textContent='Збережено. Поверніться до MailHunt.';$('apply').disabled=true}catch(e){$('status').textContent=e.message}};
fetch('data').then(r=>r.json()).then(j=>{blocks=j.blocks;images=j.images;render()}).catch(e=>$('status').textContent=e.message);
</script></html>"""

def preview_html(body,files,logo):
    check_images(body,files)
    msg=EmailMessage()
    add_marketing_content(msg,body,"https://example.invalid/unsubscribe")
    parsed=BytesParser(policy=policy.default).parsebytes(attach(msg,files,logo))
    html=parsed.get_body(preferencelist=("html",)).get_content()
    for part in parsed.walk():
        cid=part.get("Content-ID")
        if cid and part.get_content_maintype()=="image":
            uri="data:"+part.get_content_type()+";base64,"+base64.b64encode(part.get_payload(decode=True)).decode("ascii")
            html=html.replace('src="cid:'+cid.strip("<>")+'"','src="'+uri+'"')
    # The preview is inert: no navigation or remote content.
    return html.replace("<body ","<body ").replace("</html>",'<style>a{pointer-events:none}</style></html>')

def open_editor(win,body,files,logo,on_apply):
    from tkinter import messagebox
    blocks=decode_blocks(body) or [{"type":"text","text":body,"color":"#222222","align":"left","bold":False}]
    token=secrets.token_urlsafe(32)
    events=queue.Queue()
    files=list(files)
    images=[n for n,m,_ in files if m.startswith("inline:")]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def respond(self,code,data,kind="application/json"):
            if kind=="application/json": data=json.dumps(data,ensure_ascii=False)
            raw=data.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type",kind+"; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(raw)
        def valid(self):
            return self.headers.get("Host")==f"127.0.0.1:{server.server_port}"
        def do_GET(self):
            if not self.valid(): return self.respond(403,{"error":"Forbidden"})
            if self.path=="/"+token+"/": return self.respond(200,PAGE,"text/html")
            if self.path=="/"+token+"/data": return self.respond(200,{"blocks":blocks,"images":images})
            self.respond(404,{"error":"Not found"})
        def do_POST(self):
            if not self.valid() or self.headers.get("Origin")!=f"http://127.0.0.1:{server.server_port}" or self.path not in ("/"+token+"/preview","/"+token+"/apply"):
                return self.respond(403,{"error":"Forbidden"})
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=2_500_000 or self.headers.get_content_type()!="application/json": raise ValueError("Некоректні дані")
                encoded=encode_blocks(json.loads(self.rfile.read(size)))
                check_images(encoded,files)
                if self.path.endswith("/preview"):
                    return self.respond(200,{"html":preview_html(encoded,files,logo)})
                self.respond(200,{"ok":True})
                events.put(encoded)
            except (ValueError,TypeError,KeyError) as exc:
                self.respond(400,{"error":str(exc)})
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    closed=[False]
    def close():
        if not closed[0]:
            closed[0]=True
            threading.Thread(target=lambda:(server.shutdown(),server.server_close()),daemon=True).start()
    def poll():
        if closed[0]: return
        try: result=events.get_nowait()
        except queue.Empty:
            if win.winfo_exists(): win.after(200,poll)
            else: close()
            return
        close()
        if win.winfo_exists(): on_apply(result)
    win.after(200,poll)
    win.after(30*60*1000,close)
    if not webbrowser.open(f"http://127.0.0.1:{server.server_port}/{token}/"):
        close()
        messagebox.showerror("MailHunt","Не вдалося відкрити браузер",parent=win)
    return close
