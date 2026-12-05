"""Local aria2 engine and portable task model. No shell invocation."""
import json, os, secrets, shutil, socket, subprocess, sys, time
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

APP = "FetchFlow"
def data_dir():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support" / APP
    return Path(os.environ.get("XDG_STATE_HOME", Path.home()/".local/state")) / APP

def find_engine(custom=""):
    name = "aria2c.exe" if sys.platform == "win32" else "aria2c"
    roots = [Path(sys.executable).parent, Path(__file__).resolve().parent]
    if getattr(sys, "_MEIPASS", None):
        roots.insert(0, Path(sys._MEIPASS))
    candidates = [Path(custom).expanduser()] if custom else []
    if not custom:
        for root in roots:
            candidates += [root/"bin"/name, root/name]
        if getattr(sys,"frozen",False):
            return next((str(p.resolve()) for p in candidates if p.is_file() and (sys.platform=="win32" or os.access(p,os.X_OK))),None)
        found = shutil.which(name)
        if found: candidates.append(Path(found))
        if sys.platform == "darwin":
            candidates += [Path("/opt/homebrew/bin/aria2c"), Path("/usr/local/bin/aria2c")]
        if sys.platform == "win32":
            candidates += [Path(os.environ.get("LOCALAPPDATA",""))/"Microsoft/WinGet/Links"/name,
                           Path(os.environ.get("USERPROFILE",""))/"scoop/shims"/name]
    for p in candidates:
        if p.is_file() and (sys.platform == "win32" or os.access(p, os.X_OK)):
            return str(p.resolve())
    return None

def filename(url):
    name = unquote(urlsplit(url).path.rsplit("/",1)[-1]) or "download"
    name = "".join("_" if c in '<>:"/\\|?*' or ord(c)<32 else c for c in name).strip(" .")
    if not name or name in (".",".."): name = "download"
    if name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}:
        name = "_"+name
    return name[:150].rstrip(" .") or "download"

def validate_url(url):
    p = urlsplit(url.strip())
    if p.scheme not in ("http","https") or not p.hostname or any(c.isspace() or ord(c)<32 for c in url):
        raise ValueError("请输入有效的 HTTP / HTTPS 下载链接")
    return url.strip()

def validate_name(value):
    if not value or value != value.strip(" .") or len(value)>150 or any(c in '<>:"/\\|?*' or ord(c)<32 for c in value) or value.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}:
        raise ValueError("文件名不能包含路径、特殊字符或系统保留名称")
    return value

def human(n, speed=False):
    n = max(0, int(n or 0)); value = float(n)
    for unit in ("B","KB","MB","GB","TB"):
        if value < 1024 or unit=="TB": break
        value /= 1024
    return (f"{value:.0f}" if unit=="B" else f"{value:.2f}")+" "+unit+("/s" if speed else "")

def eta(seconds):
    if seconds is None: return "—"
    seconds=max(0,int(seconds))
    return f"{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}"

def options(task):
    threads = str(task["threads"])
    return {"dir":task["directory"],"out":task["name"],"continue":"true",
            "max-connection-per-server":threads,"split":threads,"min-split-size":"10M",
            "file-allocation":"none","max-tries":"0","retry-wait":"5","timeout":"60",
            "connect-timeout":"15","auto-file-renaming":"false","allow-overwrite":"false",
            "check-certificate":"true","max-download-limit":"0"}

class Engine:
    def __init__(self, executable, state_dir):
        self.secret=secrets.token_hex(24)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0)); self.port=sock.getsockname()[1]
        self.opener=build_opener(ProxyHandler({}))
        self.log=Path(state_dir)/"aria2.log"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        # Keep a previous session for diagnosis, without touching older app data.
        if self.log.exists() and self.log.stat().st_size>5*1024*1024:
            try: os.replace(self.log,self.log.with_name("aria2.previous.log"))
            except OSError: pass
        console=self.log.with_name("aria2-console.log")
        if console.exists() and console.stat().st_size>2*1024*1024:
            try:os.replace(console,console.with_name("aria2-console.previous.log"))
            except OSError:pass
        with console.open("ab") as log_output:
            self.proc=subprocess.Popen([executable,"--no-conf=true","--enable-rpc=true",
            "--rpc-listen-all=false",f"--rpc-listen-port={self.port}",f"--rpc-secret={self.secret}",
            "--rpc-allow-origin-all=false","--max-concurrent-downloads=3",
            "--summary-interval=5","--enable-color=false","--console-log-level=warn",
            "--auto-save-interval=5",f"--log={self.log}","--log-level=notice"],
            stdin=subprocess.DEVNULL,stdout=log_output,stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    def call(self, method, *params):
        req=Request(f"http://127.0.0.1:{self.port}/jsonrpc",
            data=json.dumps({"jsonrpc":"2.0","id":"fetchflow","method":"aria2."+method,
                "params":["token:"+self.secret,*params]}).encode(),
            headers={"Content-Type":"application/json"})
        try:
            with self.opener.open(req,timeout=0.6) as resp:data=json.load(resp)
        except HTTPError as exc:
            # aria2 uses HTTP 400 for JSON-RPC errors (including a removed GID).
            # Keep the specific RPC message; do not mask it with generic HTTP status.
            try:
                data=json.loads(exc.read(65536))
            except (ValueError,OSError):
                raise exc
            if not isinstance(data,dict) or "error" not in data:raise exc
        if "error" in data: raise RuntimeError(data["error"].get("message","RPC error"))
        return data["result"]
    def ready(self):
        if self.proc.poll() is not None: raise RuntimeError("aria2 启动失败，请检查内核路径或日志")
        try: return bool(self.call("getVersion"))
        except Exception: return False
    def add(self,task): return self.call("addUri",[task["url"]],options(task))
    def status(self,gid):
        return self.call("tellStatus",gid,["status","totalLength","completedLength","downloadSpeed","connections","errorMessage","errorCode"])
    def close(self):
        """Request fast aria2-native shutdown; allow time for checkpoint flush."""
        started=time.monotonic();method="already-stopped"
        if self.proc.poll() is None:
            try:
                self.call("forceShutdown");method="forceShutdown"
            except Exception:
                if self.proc.poll() is None:
                    try:self.call("shutdown");method="shutdown"
                    except Exception:method="RPC-unavailable"
            try:self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                method="terminate";self.proc.terminate()
                try:self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    method="kill";self.proc.kill();self.proc.wait(timeout=3)
        return {"method":method,"elapsed":round(time.monotonic()-started,3),"returncode":self.proc.poll()}

def load_state(path):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError): return {}

def save_state(path,state):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
    os.replace(tmp,path)
