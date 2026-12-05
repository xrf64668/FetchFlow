"""Real engine: pause, resume, restart, intermittent outage, byte integrity."""
import hashlib,json,tempfile,threading,time,re,traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from engine import Engine,find_engine
from tasks import Controller,new_task,prepare_batch

def run(report):
    result={};engine=None;server=None;tmp=None;stage="startup"
    payload=(bytes(range(256))*32768)
    control={"outage":False,"ranges":[],"unavailable":0}
    class Handler(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def do_GET(self):
            if control["outage"]:
                control["unavailable"]+=1;self.send_response(503);self.send_header("Content-Length","0");self.send_header("Connection","close");self.end_headers();self.close_connection=True;return
            start=0;end=len(payload)-1
            if self.headers.get("Range"):
                m=re.fullmatch(r"bytes=(\d+)-(\d*)",self.headers["Range"])
                if not m:self.send_error(416);return
                start=int(m.group(1));end=min(end,int(m.group(2))) if m.group(2) else end
                control["ranges"].append(start)
                self.send_response(206);self.send_header("Content-Range",f"bytes {start}-{end}/{len(payload)}")
            else:self.send_response(200)
            self.send_header("Accept-Ranges","bytes");self.send_header("Content-Length",str(end-start+1));self.send_header("Connection","close");self.end_headers();self.close_connection=True
            try:
                for i in range(start,end+1,65536):
                    if control["outage"]:break
                    self.wfile.write(payload[i:min(i+65536,end+1)]);self.wfile.flush();time.sleep(.035)
            except (BrokenPipeError,ConnectionResetError,OSError):pass
        def log_message(self,*args):pass
    def wait(c,predicate,seconds=40):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            c.poll()
            if predicate(): return
            t=c.tasks[0]
            if t["status"]=="error":raise RuntimeError(t.get("error"))
            time.sleep(.15)
        raise RuntimeError(f"Wait timed out: {c.tasks[0]}")
    def start(exe,folder):
        e=Engine(exe,folder);end=time.monotonic()+15
        while not e.ready():
            if time.monotonic()>end:e.close();raise RuntimeError("RPC startup timeout")
            time.sleep(.2)
        return e
    try:
        exe=find_engine()
        if not exe:raise RuntimeError("Bundled aria2 not found")
        tmp=tempfile.TemporaryDirectory();folder=tmp.name
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        engine=start(exe,folder);result["version"]=engine.call("getVersion")["version"]
        c=Controller();c.attach(engine);t=new_task(f"http://127.0.0.1:{server.server_port}/sample",folder,"sample.bin",1);c.add(t)
        wait(c,lambda:t["done"]>=524288)
        c.pause(t);wait(c,lambda:engine.status(t["gid"])["status"]=="paused")
        result["pause"]=True;paused=t["done"];time.sleep(.4);c.poll();assert t["done"]==paused
        c.resume(t);wait(c,lambda:t["done"]>paused)
        result["resume"]=True
        # Close an active task, then restore persisted state while server is unavailable.
        shutdown=engine.close();assert shutdown["returncode"] is not None
        result["active_shutdown"]=shutdown
        engine=None;c.detach();snapshot=c.tasks
        assert (Path(folder)/"sample.bin.aria2").exists()
        control["outage"]=True
        engine=start(exe,folder);c=Controller(snapshot);c.attach(engine);t=c.tasks[0]
        wait(c,lambda:control["unavailable"]>0,30)
        result["restart_with_partial"]=True
        time.sleep(1);control["outage"]=False
        wait(c,lambda:t["status"]=="complete",60)
        assert any(x>0 for x in control["ranges"]),control
        assert hashlib.sha256((Path(folder)/"sample.bin").read_bytes()).digest()==hashlib.sha256(payload).digest()
        result.update(network_recovery=True,range_resume=True,sha256=True)
        # Completed files are never treated as temporary cache.
        stage="remove completed";c.remove(t,True);assert (Path(folder)/"sample.bin").exists()
        # Remove a real paused GID without restarting, preserving its control file.
        stage="remove keep";keep=new_task(f"http://127.0.0.1:{server.server_port}/sample",folder,"keep.bin",1);c.add(keep)
        wait(c,lambda:keep["done"]>=524288);c.pause(keep);wait(c,lambda:engine.status(keep["gid"])["status"]=="paused")
        stage="remove keep RPC";c.remove(keep,False);assert not c.tasks
        stage="verify kept files";assert (Path(folder)/"keep.bin").exists(),"missing keep.bin";assert (Path(folder)/"keep.bin.aria2").exists(),"missing keep.bin.aria2"
        result["remove_preserves_partial"]=True
        # Delete just the selected paused task's cache and confirm no other bytes are affected.
        stage="remove cache";delete=new_task(f"http://127.0.0.1:{server.server_port}/sample",folder,"delete.bin",1);c.add(delete)
        wait(c,lambda:delete["done"]>=524288);c.pause(delete);wait(c,lambda:engine.status(delete["gid"])["status"]=="paused")
        stage="remove cache RPC";deleted=c.remove(delete,True)
        stage="verify deleted cache";assert not c.tasks and not (Path(folder)/"delete.bin").exists() and not (Path(folder)/"delete.bin.aria2").exists()
        assert (Path(folder)/"keep.bin").exists() and (Path(folder)/"sample.bin").exists()
        result.update(remove_paused_cache=True,completed_preserved=True,cache_files=deleted["cache_removed"])
        stage="batch parallel downloads"
        raw="\n".join(f"http://127.0.0.1:{server.server_port}/batch{i}.bin" for i in range(4))
        plan=prepare_batch(raw,folder,1,c.tasks)
        assert len(plan["tasks"])==4
        for task in plan["tasks"]:c.add(task,launch=False)
        wait(c,lambda:sum(t["status"]=="active" for t in c.tasks)>=2 and any(t["status"]=="waiting" for t in c.tasks),30)
        result["batch_concurrent"]=True
        wait(c,lambda:all(t["status"]=="complete" for t in c.tasks),60)
        for task in c.tasks:assert hashlib.sha256((Path(folder)/task["name"]).read_bytes()).digest()==hashlib.sha256(payload).digest()
        result.update(ok=True,batch_four_completed=True)
        result["idle_shutdown"]=engine.close();engine=None
    except Exception as e:result.update(ok=False,stage=stage,error=str(e),traceback=traceback.format_exc())
    finally:
        if engine:engine.close()
        if server:server.shutdown();server.server_close()
        if tmp:
            try:tmp.cleanup()
            except OSError as e:result["cleanup_warning"]=str(e)
        Path(report).write_text(json.dumps(result,indent=2),encoding="utf-8")
    return 0 if result.get("ok") else 1
