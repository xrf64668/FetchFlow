import unittest,tempfile
from pathlib import Path
from tasks import Controller,new_task,restore,retryable,safe_resume,parse_links,prepare_batch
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
    def test_batch_parsing(self):
        raw="https://example.org/a?q=a,b&x=1\nhttps://example.org/b  https://example.org/b ftp://example.org/c"
        links,dup,invalid=parse_links(raw)
        self.assertEqual(links,["https://example.org/a?q=a,b&x=1","https://example.org/b"])
        self.assertEqual((dup,invalid),(1,1))
    def test_batch_limit(self):
        with self.assertRaises(ValueError):parse_links(" ".join(f"https://example.org/{i}" for i in range(101)))
    def test_batch_dedup_and_rename(self):
        folder=Path(self.tmp.name);(folder/"dump.tar.gz").write_text("original")
        (folder/"dump (2).tar.gz.aria2").touch()
        text="https://example.org/a/dump.tar.gz\nhttps://other.org/dump.tar.gz\nhttps://example.org/a/dump.tar.gz\nhttps://example.org/a.iso"
        plan=prepare_batch(text,folder,16,self.c.tasks)
        self.assertEqual([t["name"] for t in plan["tasks"]],["dump (3).tar.gz","dump (4).tar.gz"])
        self.assertEqual((plan["duplicates"],plan["existing"],plan["renamed"]),(1,1,2))
        self.assertEqual((folder/"dump.tar.gz").read_text(),"original")
        self.assertTrue((folder/"dump (2).tar.gz.aria2").exists())
    def test_batch_queued_then_launches(self):
        plan=prepare_batch("https://example.org/b.iso https://example.org/c.iso",self.tmp.name,8,self.c.tasks)
        for task in plan["tasks"]:self.c.add(task,launch=False)
        self.assertEqual(self.e.n,1);self.assertEqual([t["status"] for t in plan["tasks"]],["waiting","waiting"])
        self.c.poll();self.assertEqual(self.e.n,3)
    def test_poll_stops_launching_when_exit_requested(self):
        plan=prepare_batch("https://example.org/b.iso https://example.org/c.iso",self.tmp.name,8,self.c.tasks)
        for task in plan["tasks"]:self.c.add(task,launch=False)
        self.c.poll(16,should_stop=lambda:True)
        self.assertEqual(self.e.n,1)
        self.assertTrue(all(t["gid"] is None for t in plan["tasks"]))
    def test_retry_codes(self):self.assertTrue(retryable("6"));self.assertFalse(retryable("3"))
if __name__=="__main__":unittest.main()
