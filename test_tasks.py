import unittest,tempfile
from pathlib import Path
from tasks import Controller,new_task,restore,retryable,safe_resume
class Fake:
    def __init__(self):self.calls=[];self.s={"status":"active","totalLength":"100","completedLength":"20","downloadSpeed":"5","connections":"4"};self.n=0
    def add(self,t):self.n+=1;self.calls.append(("add",t["name"]));self.s["status"]="active";return str(self.n)
    def status(self,gid):return dict(self.s)
    def call(self,method,gid):
        self.calls.append((method,gid))
        if method=="forcePause":self.s["status"]="paused"
        if method=="unpause":self.s["status"]="active"
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.now=100;self.c=Controller(clock=lambda:self.now);self.e=Fake();self.c.attach(self.e)
        self.t=new_task("https://example.org/a.iso",self.tmp.name,"",16);self.c.add(self.t);self.c.poll()
    def test_pause_resume(self):
        self.c.pause(self.t);self.c.poll()
        self.assertEqual(self.t["status"],"paused");self.assertEqual(self.t["done"],20)
        self.c.resume(self.t);self.c.poll()
        self.assertEqual(self.t["status"],"active");self.assertIn(("unpause","1"),self.e.calls)
    def test_transient_error_retries(self):
        self.e.s.update(status="error",errorCode="6",errorMessage="Network failure")
        self.c.poll();self.assertEqual(self.t["status"],"retrying");self.assertEqual(self.t["intent"],"run")
        self.now+=6;self.c.poll();self.assertEqual(self.e.n,2)
    def test_permanent_error(self):
        self.e.s.update(status="error",errorCode="3",errorMessage="Not found");self.c.poll()
        self.assertEqual(self.t["status"],"error");self.assertEqual(self.t["intent"],"none")
    def test_restart(self):
        self.assertEqual(restore(self.t)["status"],"waiting")
        self.c.pause(self.t);self.assertEqual(restore(self.t)["status"],"paused")
        old=dict(self.t,status="stopped");old.pop("intent");self.assertEqual(restore(old)["intent"],"run")
    def test_preserve_partial(self):
        p=Path(self.tmp.name)/"a.iso";p.write_bytes(b"partial")
        with self.assertRaises(ValueError):safe_resume(self.t)
        Path(str(p)+".aria2").touch();safe_resume(self.t)
    def test_retry_paused(self):
        self.e.s.update(status="error",errorCode="19");self.c.poll()
        self.c.pause(self.t);self.now+=100;self.c.poll();self.assertEqual(self.e.n,1)
    def test_retry_codes(self):self.assertTrue(retryable("6"));self.assertFalse(retryable("3"))
if __name__=="__main__":unittest.main()
