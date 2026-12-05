"""Exercise the real packaged engine using a local HTTP server and hash."""
import hashlib, json, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from engine import Engine, find_engine
def run(report):
    result={}; engine=None; server=None
    payload=(b"FetchFlow runtime smoke test\n"*10000)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length",str(len(payload))); self.end_headers(); self.wfile.write(payload)
        def log_message(self,*args): pass
    try:
        exe=find_engine()
        if not exe: raise RuntimeError("Bundled aria2 not found")
        with tempfile.TemporaryDirectory() as folder:
            server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            engine=Engine(exe,folder)
            end=time.monotonic()+15
            while not engine.ready():
                if time.monotonic()>end: raise RuntimeError("RPC startup timeout")
                time.sleep(.2)
            result["version"]=engine.call("getVersion")["version"]
            gid=engine.add(dict(url=f"http://127.0.0.1:{server.server_port}/sample",directory=folder,name="sample.bin",threads=1))
            end=time.monotonic()+30
            while True:
                status=engine.status(gid)
                if status["status"]=="complete": break
                if status["status"]=="error": raise RuntimeError(status.get("errorMessage"))
                if time.monotonic()>end: raise RuntimeError("Download timeout")
                time.sleep(.2)
            assert hashlib.sha256((Path(folder)/"sample.bin").read_bytes()).digest()==hashlib.sha256(payload).digest()
            result["ok"]=True
            engine.close(); engine=None
    except Exception as e:
        result.update(ok=False,error=str(e))
    finally:
        if engine: engine.close()
        if server: server.shutdown(); server.server_close()
        Path(report).write_text(json.dumps(result,indent=2),encoding="utf-8")
    return 0 if result.get("ok") else 1
