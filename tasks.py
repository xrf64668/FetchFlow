"""Persistent download state and recovery policy for FetchFlow."""
import time, uuid, os, shutil, tempfile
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
MAX_BATCH=100
MAX_CLIPBOARD=256*1024

def parse_links(raw):
    """Accept one HTTP(S) URL per line or whitespace-delimited; keep URL punctuation."""
    if len(raw.encode("utf-8"))>MAX_CLIPBOARD:raise ValueError("链接文本过长，请分批粘贴（每批最多 100 个链接）。")
    links=[];seen=set();invalid=0;duplicates=0
    for token in raw.split():
        try:url=validate_url(token)
        except (ValueError,UnicodeError):invalid+=1;continue
        if url in seen:duplicates+=1;continue
        seen.add(url);links.append(url)
    if len(links)>MAX_BATCH:raise ValueError("每批最多添加 100 个有效链接，请分批下载。")
    return links,duplicates,invalid

def available_name(directory,name,reserved):
    """Allocate a unique name without overwriting files or reusing another task's sidecar."""
    path=Path(directory)
    def available(candidate):
        f=path/candidate
        return str(f).casefold() not in reserved and (str(f)+".aria2").casefold() not in reserved and not os.path.lexists(f) and not os.path.lexists(str(f)+".aria2")
    if available(name):return name
    suffix=Path(name).suffix
    for ext in (".tar.gz",".tar.xz",".tar.bz2",".tar.zst"):
        if name.lower().endswith(ext):suffix=name[-len(ext):];break
    stem=name[:-len(suffix)] if suffix else name
    for i in range(2,10001):
        marker=f" ({i})"
        candidate=stem[:150-len(suffix)-len(marker)].rstrip(" .")+marker+suffix
        validate_name(candidate)
        if available(candidate):return candidate
    raise ValueError("同名文件过多，请选择其他保存目录")

def prepare_batch(raw,directory,threads,existing):
    links,duplicates,invalid=parse_links(raw)
    if not links:raise ValueError("没有有效的 HTTP / HTTPS 链接")
    folder=Path(directory).expanduser().resolve()
    if not folder.is_dir():raise ValueError("请选择存在的保存目录")
    if int(threads) not in (1,2,4,8,16):raise ValueError("连接数无效")
    reserved={p.casefold() for t in existing for p in (str(target(t)),str(target(t))+".aria2")}
    existing_urls={(t["url"],str(Path(t["directory"])).casefold()) for t in existing}
    result={"tasks":[],"duplicates":duplicates,"invalid":invalid,"existing":0,"renamed":0,"errors":[]}
    for url in links:
        if (url,str(folder).casefold()) in existing_urls:
            result["existing"]+=1;continue
        try:
            original=filename(url);name=available_name(folder,original,reserved)
            t=new_task(url,str(folder),name,threads);reserved.update({str(target(t)).casefold(),(str(target(t))+".aria2").casefold()})
            result["tasks"].append(t);result["renamed"]+=int(name!=original)
        except (OSError,ValueError) as e:
            result["errors"].append(str(e))
    return result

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
    def add(self,t,launch=True):
        if any(os.path.normcase(str(target(x)))==os.path.normcase(str(target(t))) for x in self.tasks):
            raise ValueError("相同文件已在任务列表中，请继续原任务或修改文件名。")
        safe_resume(t)
        self.tasks.append(t)
        if launch:self.launch(t)
        else:t["status"]="waiting"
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
    def remove(self,t,delete_cache=False,timeout=7):
        """Stop this GID before touching files; never remove a completed download."""
        if t not in self.tasks:raise ValueError("任务不存在")
        validate_name(t["name"])
        f=target(t);control=Path(str(f)+".aria2")
        gid=t.get("gid");completed=t["status"]=="complete";owned=False;uncertain=False
        def exists(p):return os.path.lexists(p)
        def verify_file(p):
            if exists(p) and (p.is_symlink() or not p.is_file()):
                raise ValueError(f"不是安全的普通下载文件，未删除：{p.name}")
        if delete_cache and not completed:
            verify_file(f);verify_file(control)
        had_control=control.is_file() and not control.is_symlink()
        def status():
            try:return self.engine.status(gid)
            except Exception as e:
                msg=str(e).lower()
                if ("gid" in msg and ("not found" in msg or "does not exist" in msg)) or "no such download" in msg:
                    return {"status":"removed","missing":True}
                raise
        def wait_terminal(allowed):
            deadline=time.monotonic()+timeout
            while True:
                st=status()
                if st["status"] in allowed:return st
                if time.monotonic()>=deadline:raise TimeoutError("内核尚未停止任务，请稍后重试；未删除缓存。")
                time.sleep(.12)
        terminal={"complete","error","removed"}
        # Preserve a paused control file in case the engine discards it on removal.
        with tempfile.TemporaryDirectory(prefix="fetchflow-remove-") as temp:
            backup=Path(temp)/"control"
            if gid:
                if not self.engine:raise RuntimeError("内核尚未连接，请稍后重试；未删除缓存。")
                st=status();uncertain=bool(st.get("missing"));completed=completed or st["status"]=="complete"
                if st["status"] not in terminal:
                    owned=int(st.get("completedLength",0))>0 or (st["status"]=="active" and int(st.get("totalLength",0))>0)
                    if not delete_cache:
                        # aria2 otherwise may discard its control file on removal.
                        self.engine.call("changeOption",gid,{"force-save":"true"})
                    if not delete_cache and st["status"]!="paused":
                        try:self.engine.call("forcePause",gid)
                        except Exception:
                            if status()["status"] not in terminal|{"paused"}:raise
                        st=wait_terminal(terminal|{"paused"});uncertain=bool(st.get("missing"))
                    completed=completed or st["status"]=="complete"
                    had_control=had_control or (control.is_file() and not control.is_symlink())
                    if not delete_cache and not completed and control.is_file() and not control.is_symlink():
                        shutil.copy2(control,backup)
                    if st["status"] not in terminal:
                        acknowledged=False
                        try:
                            self.engine.call("forceRemove",gid);acknowledged=True
                        except Exception:
                            if status()["status"] not in terminal:raise
                        st=wait_terminal(terminal)
                        uncertain=bool(st.get("missing")) and not acknowledged;completed=completed or st["status"]=="complete"
                self.forget_gid(t)
            if completed:
                t.update(status="complete",intent="none",speed=0,conn=0,gid=None)
            else:
                t.update(status="paused",intent="pause",speed=0,conn=0,gid=None,retry_at=0)
            removed=[]
            if delete_cache and not completed:
                verify_file(f);verify_file(control)
                if exists(f) and not (control.is_file() or (not uncertain and (had_control or owned))):
                    raise ValueError("目标文件没有可确认的断点记录，为避免误删已有文件，已保留文件。可选择仅移除记录。")
                for p in (f,control):
                    if exists(p):
                        p.unlink();removed.append(p.name)
            elif not completed and backup.is_file() and not exists(control):
                shutil.copy2(backup,control)
            self.tasks.remove(t)
            return {"cache_removed":removed,"completed_preserved":completed}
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
    def poll(self,limit=None,should_stop=None):
        if not self.engine: return
        candidates=[t for t in self.tasks if t.get("intent")=="run" or (t.get("gid") and t["status"] not in ("paused","complete"))]
        if limit and len(candidates)>limit:
            start=self.poll_index%len(candidates);candidates=(candidates[start:]+candidates[:start])[:limit];self.poll_index+=limit
        for t in candidates:
            if should_stop and should_stop():break
            if t.get("gid") and t["status"]!="complete":
                self.apply(t,self.engine.status(t["gid"]))
            elif t["intent"]=="run" and t["status"] in ("waiting","starting","retrying","stopped") and self.clock()>=t.get("retry_at",0):
                self.launch(t)
    def detach(self):
        self.engine=None
        for t in self.tasks:
            if t["intent"]=="run": t.update(status="waiting",gid=None,speed=0,conn=0,retry_at=0)
            else: t.update(gid=None,speed=0,conn=0)
