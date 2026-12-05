import json, tempfile, unittest, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import build_opener, ProxyHandler
from engine import *
class EngineTests(unittest.TestCase):
    def test_filename(self):
        self.assertEqual(filename("https://ex.org/a%20b.iso?q=1"),"a b.iso")
        self.assertEqual(filename("https://ex.org/CON"),"_CON")
        self.assertEqual(filename("https://ex.org/%2Fetc%2Fabc"),"_etc_abc")
        self.assertEqual(validate_name("中文 100% #测试.iso"),"中文 100% #测试.iso")
        for name in ("../a","a/b","a\\b","NUL","a?b"," x"):
            with self.assertRaises(ValueError): validate_name(name)
    def test_url(self):
        self.assertEqual(validate_url("https://ex.org/test.iso"),"https://ex.org/test.iso")
        for value in ("file:///tmp/a","http://","javascript:alert(1)","https://ex.org/a b"):
            with self.assertRaises(ValueError): validate_url(value)
    def test_options(self):
        o=options(dict(threads=16,directory="/tmp",name="test.iso"))
        for key,value in {"max-connection-per-server":"16","split":"16","min-split-size":"10M","continue":"true","max-tries":"0","retry-wait":"5","file-allocation":"none","timeout":"60","allow-overwrite":"false"}.items(): self.assertEqual(o[key],value)
    def test_state(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.json"; s={"tasks":[{"name":"测试.iso"}]}
            save_state(p,s); self.assertEqual(load_state(p),s)
    def test_format(self):
        self.assertEqual(human(1024),"1.00 KB")
        self.assertEqual(eta(3661),"01:01:01")
    def test_rpc_protocol(self):
        received=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"]))); received.append(data)
                reply=json.dumps({"jsonrpc":"2.0","id":data["id"],"result":"test-gid" if data["method"]=="aria2.addUri" else {"status":"active","totalLength":"100","completedLength":"50","downloadSpeed":"10","connections":"4"}}).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(reply)
            def log_message(self,*args): pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            e=Engine.__new__(Engine); e.port=server.server_port; e.secret="test"; e.opener=build_opener(ProxyHandler({}))
            gid=e.add(dict(url="https://ex.org/a.iso",directory="/tmp",name="a.iso",threads=16))
            self.assertEqual(gid,"test-gid"); self.assertEqual(e.status(gid)["completedLength"],"50")
            self.assertEqual(received[0]["params"][0],"token:test")
            self.assertEqual(received[0]["params"][2]["split"],"16")
        finally: server.shutdown(); server.server_close(); thread.join()
    def test_rpc_http_400_preserves_json_error(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                reply=json.dumps({"jsonrpc":"2.0","id":"test","error":{"code":1,"message":"GID 1234 is not found"}}).encode()
                self.send_response(400);self.end_headers();self.wfile.write(reply)
            def log_message(self,*args):pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            e=Engine.__new__(Engine);e.port=server.server_port;e.secret="test";e.opener=build_opener(ProxyHandler({}))
            with self.assertRaisesRegex(RuntimeError,"GID 1234 is not found"):e.status("1234")
        finally:server.shutdown();server.server_close();thread.join()
    def test_close_prefers_native_fast_shutdown(self):
        class Proc:
            code=None
            def poll(self):return self.code
            def wait(self,timeout):self.code=0;return 0
        e=Engine.__new__(Engine);e.proc=Proc();calls=[]
        e.call=lambda method,*args:calls.append(method)
        result=e.close()
        self.assertEqual(calls,["forceShutdown"]);self.assertEqual(result["returncode"],0)
        self.assertEqual(result["method"],"forceShutdown")
if __name__=="__main__": unittest.main()
