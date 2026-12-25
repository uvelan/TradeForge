"""Loopback-only view of the coordinator's local overnight implementation checklist."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1] / "docs/implementation/overnight-v3"
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TradeForge · Overnight V3</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:992px;font:16px/1.48 system-ui;color:#182c30;background:#f6f7f3;padding:4vh 4vw}
header,article,section{display:flex;align-items:center;justify-content:space-between;gap:14px}
header{font:700 13px monospace;letter-spacing:.05em}h1{font:500 clamp(32px,5vw,58px)/1.1 Georgia;margin:36px 0 8px}
small,footer,p{color:#526368}p{margin:0;font-size:14px}article{border-top:1px solid #d3dbd9;padding:16px 0}
article div{flex:1}em{font:600 12px monospace;width:68px;color:#516667}strong{font-size:18px}
progress{width:100%;height:12px;accent-color:#007864;margin:13px 0 24px}b{font-size:13px;color:#5d6767}
.pass{color:#007457}.active{color:#1859ae}.fail{color:#a32e2e}footer{margin-top:24px;font-size:13px}
@media(max-width:560px){em{display:none}article{align-items:flex-start}header{font-size:11px}strong{font-size:15px}}
</style><header>TRADEFORGE / ENGINEERING<span id="health"></span></header>
<h1>Overnight research V3</h1><section><small id="stamp"></small><strong id="count"></strong></section>
<progress id="meter" value="0" max="11"></progress><main></main>
<footer>Paper only · Base e1ca9fa · Coordinator updates · Refreshes every 4 seconds<br>
Each completed stage has verification evidence. This page cannot start or change trading.</footer>
<script>
const el=id=>document.getElementById(id), add=(root,tag,text,style='')=>{
 const node=document.createElement(tag);node.className=style;node.textContent=text;root.append(node);return node
}
async function refresh(){try{
 const res=await fetch('/progress',{cache:'no-store'});if(!res.ok)throw Error()
 const {rows,time}=await res.json(), done=rows.filter(x=>x.state==='pass').length
 const stale=Date.now()-time*1000>900000 && done<rows.length
 el('health').textContent=stale?'Check update age':'● Connected'
 el('health').className=stale?'fail':'pass'
 el('stamp').textContent='Updated '+new Date(time*1000).toLocaleString()
 el('count').textContent=done+' / '+rows.length+' verified'
 el('meter').max=rows.length;el('meter').value=done
 const list=document.createDocumentFragment()
 for(const x of rows){
   const row=add(list,'article','');add(row,'em',x.id);const item=add(row,'div','')
   add(item,'strong',x.title);const missing=x.deps.filter(id=>!rows.some(r=>r.id===id&&r.state==='pass'))
   add(item,'p',x.owner+' · '+(x.note||(missing.length?'Waiting for '+missing.join(', '):'Ready to start')))
   add(row,'b',({pass:'Verified',active:'In progress',todo:'Queued',fail:'Blocked'})[x.state],x.state)
 }
 document.querySelector('main').replaceChildren(list)
}catch{el('health').textContent='Disconnected · last snapshot';el('health').className='fail'}}
refresh();setInterval(refresh,4000)
</script></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in ("127.0.0.1:4396", "localhost:4396"):
            return self.send_error(403)
        if self.path == "/":
            data, mime = PAGE.encode(), "text/html"
        elif self.path == "/progress":
            path = ROOT / "progress.json"
            try:
                rows = json.loads(path.read_text(encoding="utf-8-sig"))
                data = json.dumps(dict(rows=rows, time=path.stat().st_mtime)).encode()
            except (OSError, ValueError):
                return self.send_error(503)
            mime = "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 4396), Handler).serve_forever()
