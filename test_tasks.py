import unittest,tempfile
from pathlib import Path
from tasks import Controller,new_task,restore,retryable,safe_resume
class Fake:
    def __init__(self):self.calls=[];self.s={"status":"active","totalLength":"100","completedLength":"20","downloadSpeed":"5","connections":"4"};self.n=0
    def add(self,t):self.n+=1;self.calls.append(("add",t["name"]));self.s["status"]="active";return str(self.n)
    def status(self,gid):return dict(self.s)
    def call(self,method,gid,*args):
        self.calls.append((method,gid))
        if method=="forcePause":self.s["status"]="paused"
        if method=="unpause":self.s["status"]="active"
        if method=="forceRemove":self.s["status"]="removed"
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
    def make_partial(self):
        p=Path(self.tmp.name)/"a.iso";p.write_bytes(b"partial");control=Path(str(p)+".aria2");control.write_bytes(b"checkpoint");return p,control
    def test_remove_paused_and_cache(self):
        p,control=self.make_partial();sentinel=Path(self.tmp.name)/"keep.txt";sentinel.write_text("keep")
        self.c.pause(self.t);result=self.c.remove(self.t,True)
        self.assertIn(("forceRemove","1"),self.e.calls);self.assertNotIn(self.t,self.c.tasks)
        self.assertFalse(p.exists());self.assertFalse(control.exists());self.assertTrue(sentinel.exists())
        self.assertEqual(set(result["cache_removed"]),{"a.iso","a.iso.aria2"})
    def test_remove_gid_disappears_after_ack(self):
        p,control=self.make_partial();self.c.pause(self.t)
        original=self.e.status
        def status(gid):
            if self.e.s["status"]=="removed":
                control.unlink(missing_ok=True)
                raise RuntimeError("GID 1 is not found")
            return original(gid)
        self.e.status=status
        self.c.remove(self.t,True)
        self.assertFalse(p.exists());self.assertFalse(self.c.tasks)
    def test_remove_active_without_restart(self):
        p,control=self.make_partial();self.c.remove(self.t,True)
        self.assertFalse(p.exists());self.assertFalse(control.exists());self.assertFalse(self.c.tasks)
    def test_remove_preserve_partial(self):
        p,control=self.make_partial();self.c.pause(self.t);self.c.remove(self.t,False)
        self.assertTrue(p.exists());self.assertTrue(control.exists());self.assertFalse(self.c.tasks)
    def test_remove_complete_preserves_file(self):
        p,control=self.make_partial();control.unlink();self.e.s.update(status="complete",completedLength="100");self.c.poll()
        result=self.c.remove(self.t,True);self.assertTrue(p.exists());self.assertTrue(result["completed_preserved"])
    def test_unowned_file_protected(self):
        p=Path(self.tmp.name)/"a.iso";p.write_text("do not delete")
        self.t.update(gid=None,status="error",intent="none")
        with self.assertRaises(ValueError):self.c.remove(self.t,True)
        self.assertTrue(p.exists());self.assertIn(self.t,self.c.tasks)
    def test_failed_stop_preserves_files(self):
        p,control=self.make_partial()
        original=self.e.call
        def call(method,gid):
            if method=="forceRemove":return "ok"
            return original(method,gid)
        self.e.call=call
        with self.assertRaises(TimeoutError):self.c.remove(self.t,True,timeout=0)
        self.assertTrue(p.exists());self.assertTrue(control.exists());self.assertIn(self.t,self.c.tasks)
    def test_retry_codes(self):self.assertTrue(retryable("6"));self.assertFalse(retryable("3"))
if __name__=="__main__":unittest.main()
