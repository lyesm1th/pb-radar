// This worker only records opt-outs. It never sends email or tracks opens.
const headers = {"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
  "X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; form-action 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'"};
const html = (body,status=200) => new Response(
  '<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>POLSKI BRAMY — відписка</title><style>body{font:18px system-ui;max-width:38rem;margin:12vh auto;padding:24px;color:#20242b}button{font:inherit;padding:12px 22px;background:#173354;color:white;border:0;border-radius:6px}h1{font-size:26px}</style><main>'+body+'</main></html>',
  {status,headers:{...headers,"Content-Type":"text/html; charset=utf-8"}});
const json = (data,status=200) => new Response(JSON.stringify(data),{status,headers:{...headers,"Content-Type":"application/json"}});
const bytes = s => new TextEncoder().encode(s);
async function digest(s) { return [...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes(s)))].map(v=>v.toString(16).padStart(2,"0")).join(""); }
async function authorized(req,env) {
  if (!env.ADMIN_TOKEN || env.ADMIN_TOKEN.length<32) return false;
  const supplied=req.headers.get("Authorization")||"";
  const a=await digest(supplied),b=await digest("Bearer "+env.ADMIN_TOKEN);
  let diff=0;for(let i=0;i<a.length;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);
  return diff===0;
}
function address(value) {
  if(typeof value!=="string")return null;
  const s=value.trim().toLowerCase();
  return s.length<=254 && /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(s)?s:null;
}
export default {
  async fetch(req,env) {
    try {
      const u=new URL(req.url);
      if(u.pathname==="/api/token"||u.pathname==="/api/check"){
        if(req.method!=="POST")return json({error:"method"},405);
        if(!await authorized(req,env))return json({error:"unauthorized"},401);
        const raw=await req.text();
        if(raw.length>2048)return json({error:"invalid body"},400);
        let data;try{data=JSON.parse(raw)}catch{return json({error:"invalid body"},400)}
        const email=address(data?.email);
        if(!email)return json({error:"invalid email"},400);
        const blocked=!!await env.DB.prepare("SELECT 1 FROM suppressions WHERE email=?").bind(email).first();
        if(u.pathname==="/api/check")return json({suppressed:blocked});
        if(blocked)return json({error:"suppressed"},409);
        const token=[...crypto.getRandomValues(new Uint8Array(32))].map(v=>v.toString(16).padStart(2,"0")).join("");
        await env.DB.prepare("INSERT INTO unsubscribe_tokens(token_hash,email) VALUES(?,?)").bind(await digest(token),email).run();
        return json({token});
      }
      const match=/^\/u\/([a-f0-9]{64})$/.exec(u.pathname);
      if(!match)return html("<h1>Сторінку не знайдено</h1>",404);
      if(req.method!=="GET"&&req.method!=="POST")return html("<h1>Метод не підтримується</h1>",405);
      const row=await env.DB.prepare("SELECT email FROM unsubscribe_tokens WHERE token_hash=?").bind(await digest(match[1])).first();
      if(!row)return html("<h1>Посилання недійсне</h1>",404);
      if(req.method==="GET")return html('<h1>Відписатися від POLSKI BRAMY</h1><p>Ви можете припинити отримання маркетингових повідомлень.</p><form method="post"><button type="submit">Відписатися</button></form>');
      // Both a human form and RFC 8058 one-click POST are explicit opt-out actions.
      await env.DB.prepare("INSERT OR IGNORE INTO suppressions(email) VALUES(?)").bind(row.email).run();
      return html("<h1>Ви відписалися</h1><p>Маркетингові листи більше не надсилатимуться на цю адресу.</p>");
    }catch{
      return json({error:"service unavailable"},503);
    }
  }
};
