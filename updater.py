"""Read-only stable release check, with two independent official GitHub routes."""
import json, re, ssl, socket
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, unquote
from urllib.request import Request, urlopen
URL="https://api.github.com/repos/aria2/aria2/releases/latest"
RELEASES="https://github.com/aria2/aria2/releases"
LATEST_PAGE=RELEASES+"/latest"
MAX_RESPONSE=8*1024*1024
class UpdateCheckError(RuntimeError):pass

def version_tuple(value):
    m=re.search(r"(\d+)\.(\d+)\.(\d+)",str(value))
    if not m: raise ValueError("无法识别版本号")
    return tuple(map(int,m.groups()))

def stable_tag(tag):
    if not isinstance(tag,str):raise ValueError("版本标签格式无效")
    m=re.fullmatch(r"(?:release-|v)?(\d+)\.(\d+)\.(\d+)",tag)
    if not m:raise ValueError("版本标签不是有效的稳定版")
    return ".".join(str(int(x)) for x in m.groups())

def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()

def page_version(context):
    # HEAD follows the repository's stable latest-release redirect without
    # downloading the HTML or the release's potentially very large notes.
    req=Request(LATEST_PAGE,method="HEAD",headers={"User-Agent":"FetchFlow/1.3.2","Accept":"text/html"})
    with urlopen(req,timeout=10,context=context) as response:
        dest=urlsplit(response.geturl())
    prefix="/aria2/aria2/releases/tag/"
    if dest.scheme!="https" or dest.netloc.lower()!="github.com" or not dest.path.startswith(prefix):
        raise ValueError("官方发布页未返回有效版本标签")
    return stable_tag(unquote(dest.path[len(prefix):]))

def read_complete(response):
    """Read to EOF, never parse a clipped prefix; bound memory use explicitly."""
    headers=getattr(response,"headers",{})
    length=headers.get("Content-Length")
    expected=None
    if length:
        try:expected=int(length)
        except ValueError:raise ValueError("接口响应长度无效")
        if expected<0 or expected>MAX_RESPONSE:raise ValueError("接口响应过大")
    data=bytearray()
    while True:
        part=response.read(min(64*1024,MAX_RESPONSE+1-len(data)))
        if not part:break
        data.extend(part)
        if len(data)>MAX_RESPONSE:raise ValueError("接口响应过大")
    if expected is not None and len(data)!=expected:
        raise ValueError(f"接口响应不完整（{len(data)}/{expected} 字节）")
    return bytes(data)

def api_version(context):
    req=Request(URL,headers={"Accept":"application/vnd.github+json","Accept-Encoding":"identity","User-Agent":"FetchFlow/1.3.2"})
    with urlopen(req,timeout=12,context=context) as response:
        data=read_complete(response)
    try:obj=json.loads(data)
    except (UnicodeError,json.JSONDecodeError) as e:raise ValueError("官方接口返回了不完整或无效的 JSON") from e
    if not isinstance(obj,dict) or obj.get("draft") or obj.get("prerelease"):
        raise ValueError("未找到有效的稳定版发布")
    return stable_tag(obj.get("tag_name"))

def latest_release(diagnostic=None):
    """Return a verified online version; never pretend a failed check is current."""
    ctx=ssl_context()
    def note(message):
        if diagnostic:
            try:diagnostic(message)
            except Exception:pass
    failures=[]
    for name,method in (("GitHub 官方发布页",page_version),("GitHub 官方 API",api_version)):
        try:
            result=method(ctx);note(f"{name} 检测成功：{result}");return result
        except (OSError,ValueError,IncompleteRead,HTTPError,URLError) as exc:
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
            note(failures[-1])
    raise UpdateCheckError("暂时无法获取 aria2 最新版本。请检查网络或代理设置后重试。详细原因已记录到运行日志。")
def needs_update(installed,latest):
    return version_tuple(latest)>version_tuple(installed)
