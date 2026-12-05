"""Persistent download state and recovery policy for FetchFlow."""
import time, uuid, os
from pathlib import Path
from engine import validate_url, validate_name, filename
RUNNING={"starting","active","waiting","retrying","stopped"}
TRANSIENT={"2","5","6","19","29"}
def retryable(code,message=""):
    return str(code) in TRANSIENT or (str(code)=="22" and any(x in message for x in (" 500"," 502"," 503"," 504")))
def target(task):
    return Path(task["directory"])/task["name"]
def safe_resume(task):
    f=target(task); control=Path(str(f)+".aria2")
    if f.exists() and not control.exists():
        raise ValueError("已有文件但缺少 .aria2 断点记录，为保护已有数据，无法自动继续。")
    if control.exists() and not f.exists():
        raise ValueError("断点记录存在，但原下载文件已丢失。")
def new_task(url,directory,name,threads):
    url=validate_url(url.strip())
    p=Path(directory).expanduser().resolve()
    if not p.is_dir(): raise ValueError("请选择存在的保存目录")
    name=validate_name(name.strip() or filename(url))
    if int(threads) not in (1,2,4,8,16): raise ValueError("连接数无效")
    return dict(id=uuid.uuid4().hex,url=url,directory=str(p),name=name,threads=int(threads),
                status="starting",intent="run",gid=None,total=0,done=0,speed=0,conn=0,error="",retry_count=0,retry_at=0)
def restore(task):
    t=dict(task)
    old=t.get("status","stopped")
    t["intent"]=t.get("intent") or ("pause" if old=="paused" else "run" if old in RUNNING else "none")
    t.update(gid=None,speed=0,conn=0,retry_at=0,retry_count=0,stalled_at=0)
    if old=="complete": t.update(intent="none",status="complete")
    elif t["intent"]=="pause": t["status"]="paused"
    elif t["intent"]=="run": t["status"]="waiting"
    return t
class Controller:
    def __init__(self,tasks=None,clock=time.monotonic):
        self.tasks=[restore(t) for t in (tasks or [])]; self.engine=None; self.clock=clock;self.poll_index=0
    def attach(self,engine):
        self.engine=engine
    def add(self,t):
        if any(os.path.normcase(str(target(x)))==os.path.normcase(str(target(t))) for x in self.tasks):
            raise ValueError("相同文件已在任务列表中，请继续原任务或修改文件名。")
        safe_resume(t)
        self.tasks.append(t)
        self.launch(t)
    def launch(self,t):
        if not self.engine: return
        try:
            safe_resume(t)
            if not Path(t["directory"]).is_dir(): raise ValueError("保存目录不存在")
            t.update(gid=self.engine.add(t),status="waiting",speed=0,conn=0,error="",stalled_at=self.clock())
        except Exception as e:
            t.update(status="error",error=str(e),gid=None,intent="none",speed=0,conn=0)
    def pause(self,t):
        if t["status"]=="complete": return
        if t.get("gid") and self.engine:
            try: self.engine.call("forcePause",t["gid"])
            except Exception:
                s=self.engine.status(t["gid"])
                if s["status"] not in ("paused","error","removed","complete"): raise
                if s["status"]=="complete": self.apply(t,s); return
                if s["status"] in ("error","removed"): t["gid"]=None
        t.update(intent="pause",status="paused",speed=0,conn=0,retry_at=0)
    def resume(self,t):
        if t["status"]=="complete": return
        t.update(intent="run",retry_count=0,retry_at=0,error="")
        if t.get("gid") and self.engine:
            s=self.engine.status(t["gid"])
            if s["status"]=="paused":
                self.engine.call("unpause",t["gid"]); t.update(status="waiting",stalled_at=self.clock()); return
            if s["status"] in ("active","waiting"):
                t["status"]=s["status"]; return
            if s["status"]=="complete": self.apply(t,s); return
            self.forget_gid(t)
        t.update(status="waiting",gid=None)
        self.launch(t)
    def forget_gid(self,t):
        if t.get("gid") and self.engine:
            try: self.engine.call("removeDownloadResult",t["gid"])
            except Exception: pass
        t["gid"]=None
    def apply(self,t,s):
        status=s["status"]; now=self.clock()
        done=int(s.get("completedLength",0)); total=int(s.get("totalLength",0))
        speed=int(s.get("downloadSpeed",0)); conn=int(s.get("connections",0))
        # aria2 can report 0 during initial metadata/connection establishment.
        if total>0: t["total"]=total
        if total>0 or done>0:
            if done>t.get("done",0): t.update(stalled_at=now,retry_count=0)
            t["done"]=done
        t.update(speed=speed,conn=conn)
        if status=="complete":
            t.update(status="complete",intent="none",speed=0,conn=0,error="",done=total or t.get("total",0)); return
        if t["intent"]=="pause":
            t.update(status="paused",speed=0,conn=0); return
        if status=="error":
            code=s.get("errorCode",""); msg=s.get("errorMessage","下载失败")
            self.forget_gid(t)
            if retryable(code,msg) and t["intent"]=="run":
                count=t.get("retry_count",0)+1
                t.update(status="retrying",retry_at=now+min(60,5*2**min(count-1,4)),retry_count=count,speed=0,conn=0,error=msg)
            else: t.update(status="error",intent="none",speed=0,conn=0,error=msg)
            return
        if status=="removed":
            self.forget_gid(t); t.update(status="error",intent="none",speed=0,conn=0,error="内核移除了任务"); return
        if status=="paused" and t["intent"]=="run":
            self.engine.call("unpause",t["gid"]);t["status"]="waiting";return
        t["status"]=status
    def poll(self,limit=None):
        if not self.engine: return
        candidates=[t for t in self.tasks if t.get("intent")=="run" or (t.get("gid") and t["status"] not in ("paused","complete"))]
        if limit and len(candidates)>limit:
            start=self.poll_index%len(candidates);candidates=(candidates[start:]+candidates[:start])[:limit];self.poll_index+=limit
        for t in candidates:
            if t.get("gid") and t["status"]!="complete":
                self.apply(t,self.engine.status(t["gid"]))
            elif t["intent"]=="run" and t["status"] in ("waiting","starting","retrying","stopped") and self.clock()>=t.get("retry_at",0):
                self.launch(t)
    def detach(self):
        self.engine=None
        for t in self.tasks:
            if t["intent"]=="run": t.update(status="waiting",gid=None,speed=0,conn=0,retry_at=0)
            else: t.update(gid=None,speed=0,conn=0)
