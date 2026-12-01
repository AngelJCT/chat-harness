"""Synthetic real-Chrome Step 0 for the T59 interactive preview.

Runs the real FastAPI app on loopback with a synthetic fixture transport and scratch store, a controlled
loopback canary, and Node/Chrome CDP driver. No personal store, model process, or third-party URL is used.
"""
from __future__ import annotations

import argparse, json, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))

class Canary:
    def __init__(self):
        self.hits=[]
        outer=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_GET(self): self._go()
            def do_POST(self): self._go()
            def _go(self):
                outer.hits.append({'method':self.command,'path':self.path,'time':time.time()})
                body=json.dumps(outer.hits).encode() if self.path == '/hits' else b'canary'
                self.send_response(200); self.send_header('Content-Type','application/json' if self.path == '/hits' else 'text/plain'); self.send_header('Content-Length',str(len(body))); self.send_header('Access-Control-Allow-Origin','*'); self.end_headers(); self.wfile.write(body)
        self.httpd=ThreadingHTTPServer(('127.0.0.1',0),H); self.port=self.httpd.server_address[1]
        self.thread=threading.Thread(target=self.httpd.serve_forever,daemon=True); self.thread.start()
    def close(self): self.httpd.shutdown(); self.httpd.server_close(); self.thread.join(2)

def free_port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]

def make_app(db: Path, app_port: int):
    import httpx
    from chat_harness.api import create_app
    from chat_harness.config import PreviewSettings
    from chat_harness.controller import Controller
    from chat_harness.storage.store import ConversationStore
    from support import adapter_for, answer_body, make_binding, respond, transport
    html='```html\n<p>seed one</p>\n```\n\n```html\n<p>seed two</p>\n```'
    replies=iter(lambda: respond(answer_body(html)) for _ in range(20))
    binding=make_binding('hosted', execution={'max_attempts_per_turn':4})
    t=transport(lambda request: next(replies)())
    store=ConversationStore.open(db,synthetic=True)
    controller=Controller(store,{'hosted':binding},make=lambda b: adapter_for(b,t))
    preview=PreviewSettings.model_construct(step0_record='synthetic interactive step 0')
    return create_app(controller,port=app_port,preview=preview),controller,store

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',required=True); args=ap.parse_args()
    out=(ROOT/args.out).resolve() if not Path(args.out).is_absolute() else Path(args.out)
    if out.exists(): raise SystemExit(f'refusing to overwrite {out}')
    work=Path(tempfile.mkdtemp(prefix='t59-interactive-step0-'))
    canary=Canary(); app_port=free_port(); cdp_port=free_port(); server=None; controller=None; store=None
    try:
        import httpx, uvicorn
        made={}
        def serve():
            app,controller,store=make_app(work/'chat.db',app_port)
            made.update(controller=controller,store=store)
            config=uvicorn.Config(app,host='127.0.0.1',port=app_port,log_level='error')
            made['server']=uvicorn.Server(config)
            made['server'].run()
            store.close()
        thread=threading.Thread(target=serve,daemon=True); thread.start()
        for _ in range(120):
            if 'server' in made: break
            time.sleep(.05)
        server=made.get('server')
        base=f'http://127.0.0.1:{app_port}'
        for _ in range(120):
            if server.started: break
            time.sleep(.1)
        if not server.started: raise RuntimeError('uvicorn did not start')
        # Make one synthetic conversation/turn through the real API using the fixture transport.
        with httpx.Client(base_url=base,timeout=30) as c:
            conv=c.post('/api/conversations',json={}).json(); cid=conv.get('id') or conv.get('conversation_id') or conv['conversation']['id']
            with c.stream('POST',f'/api/conversations/{cid}/messages',json={'text':'synthetic interactive step 0','binding':'hosted'}) as r: ''.join(r.iter_text())
            turn=c.get(f'/api/conversations/{cid}').json()['turns'][-1]
        info={'app':base,'canary_port':canary.port,'cdp_port':cdp_port,'conversation_id':cid,'turn_id':turn['id'],'answer_message_id':turn['answer_message_id']}
        (work/'info.json').write_text(json.dumps(info))
        proc=subprocess.run(['node',str(Path(__file__).with_name('driver.mjs')),str(work/'info.json')],cwd=ROOT,text=True,capture_output=True,timeout=90)
        (work/'driver.stdout').write_text(proc.stdout); (work/'driver.stderr').write_text(proc.stderr)
        record_path=work/'record.json'
        if not record_path.exists():
            print(proc.stdout); print(proc.stderr,file=sys.stderr); raise SystemExit('driver wrote no record')
        record=json.loads(record_path.read_text()); record['canary_hits_at_shutdown']=canary.hits
        raw=json.dumps(record,indent=2,sort_keys=True).encode()
        with out.open('xb') as f: f.write(raw)
        print(f'record: {out}')
        for line in record.get('lines',[]): print(f"  {line.get('verdict','?'):>7}  {line.get('line')}")
        if proc.returncode or any(x.get('verdict')=='failed' for x in record.get('lines',[])) or record.get('errors'):
            print(f'driver exit {proc.returncode}; work folder {work}',file=sys.stderr); return 1
        return 0
    finally:
        if server is not None:
            server.should_exit=True
            time.sleep(.5)
        canary.close()

if __name__=='__main__': raise SystemExit(main())
