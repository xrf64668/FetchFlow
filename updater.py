"""Online version detection with compact verified redirects, gzip API and official-site fallback."""
import gzip, io, json, re, ssl, time, zlib
from html.parser import HTMLParser
from http.client import IncompleteRead, HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, unquote, urljoin
from urllib.request import Request, urlopen, build_opener, HTTPSHandler, HTTPRedirectHandler
URL="https://api.github.com/repos/aria2/aria2/releases/latest"
RELEASES="https://github.com/aria2/aria2/releases"
LATEST_PAGE=RELEASES+"/latest"
OFFICIAL_SITE="https://aria2.github.io/"
MAX_RESPONSE=8*1024*1024
USER_AGENT="FetchFlow/1.4.1"
class UpdateCheckError(RuntimeError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None

def version_tuple(value):
    m=re.search(r"(\d+)\.(\d+)\.(\d+)",str(value))
    if not m:raise ValueError("无法识别版本号")
    return tuple(map(int,m.groups()))
def stable_tag(tag):
    if not isinstance(tag,str):raise ValueError("版本标签格式无效")
    m=re.fullmatch(r"(?:release-|v)?(\d+)\.(\d+)\.(\d+)",tag)
    if not m:raise ValueError("版本标签不是有效的稳定版")
    return ".".join(str(int(x)) for x in m.groups())
def release_from_url(url):
    dest=urlsplit(url);prefix="/aria2/aria2/releases/tag/"
    if dest.scheme!="https" or dest.netloc.lower()!="github.com" or not dest.path.startswith(prefix):
        raise ValueError("官方发布页未返回有效版本标签")
    return stable_tag(unquote(dest.path[len(prefix):]))
def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:return ssl.create_default_context()
def redirect_version(context):
    # GET only the redirect response headers. Do not follow to the release HTML.
    opener=build_opener(HTTPSHandler(context=context),NoRedirect())
    req=Request(LATEST_PAGE,headers={"User-Agent":USER_AGENT,"Accept":"text/html"})
    try:
        with opener.open(req,timeout=7) as response:
            location=response.headers.get("Location") or response.geturl()
    except HTTPError as e:
        if e.code not in (301,302,303,307,308):raise
        location=e.headers.get("Location")
        e.close()
    if not location:raise ValueError("发布页未返回重定向位置")
    return release_from_url(urljoin(LATEST_PAGE,location))
def read_complete(response,limit=MAX_RESPONSE):
    headers=getattr(response,"headers",{});length=headers.get("Content-Length");expected=None
    if length:
        try:expected=int(length)
        except ValueError:raise ValueError("接口响应长度无效")
        if expected<0 or expected>limit:raise ValueError("接口响应过大")
    data=bytearray()
    while True:
        part=response.read(min(64*1024,limit+1-len(data)))
        if not part:break
        data.extend(part)
        if len(data)>limit:raise ValueError("接口响应过大")
    if expected is not None and len(data)!=expected:
        raise ValueError(f"接口响应不完整（{len(data)}/{expected} 字节）")
    return bytes(data)
def read_encoded(response,limit=MAX_RESPONSE):
    encoded=read_complete(response,limit);encoding=getattr(response,"headers",{}).get("Content-Encoding","").lower().strip()
    if encoding=="gzip":
        with gzip.GzipFile(fileobj=io.BytesIO(encoded)) as stream:data=stream.read(limit+1)
        if len(data)>limit:raise ValueError("解压后的接口响应过大")
        return data
    if encoding not in ("","identity"):raise ValueError("接口返回了不支持的编码")
    return encoded
def api_version(context,compressed=True):
    req=Request(URL,headers={"Accept":"application/vnd.github+json","Accept-Encoding":"gzip" if compressed else "identity","User-Agent":USER_AGENT})
    with urlopen(req,timeout=9,context=context) as response:data=read_encoded(response)
    try:obj=json.loads(data)
    except (UnicodeError,json.JSONDecodeError) as e:raise ValueError("官方接口返回了不完整或无效的 JSON") from e
    if not isinstance(obj,dict) or obj.get("draft") or obj.get("prerelease"):raise ValueError("未找到有效的稳定版发布")
    return stable_tag(obj.get("tag_name"))
class DownloadVersionParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.active=None;self.parts=[];self.matches=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":self.active=dict(attrs).get("href");self.parts=[]
    def handle_data(self,data):
        if self.active:self.parts.append(data)
    def handle_endtag(self,tag):
        if tag!="a" or not self.active:return
        try:
            v=release_from_url(self.active)
            title=" ".join("".join(self.parts).split())
            if re.fullmatch(r"version\s+"+re.escape(v),title,re.I):self.matches.append(v)
        except ValueError:pass
        self.active=None;self.parts=[]
def official_site_version(context):
    req=Request(OFFICIAL_SITE,headers={"User-Agent":USER_AGENT,"Accept-Encoding":"gzip","Accept":"text/html"})
    with urlopen(req,timeout=8,context=context) as response:
        dest=urlsplit(response.geturl())
        if dest.scheme!="https" or dest.netloc.lower()!="aria2.github.io":raise ValueError("官网地址不匹配")
        data=read_encoded(response,512*1024)
    parser=DownloadVersionParser();parser.feed(data.decode("utf-8",errors="strict"))
    if len(set(parser.matches))!=1:raise ValueError("无法确认官网公布的下载版本")
    return parser.matches[0]
def check_release(diagnostic=None):
    """Return version and authority; project homepage is not guaranteed latest GitHub release."""
    ctx=ssl_context()
    def note(msg):
        if diagnostic:
            try:diagnostic(msg)
            except Exception:pass
    for name,method,authoritative in (
        ("GitHub 轻量重定向",lambda:redirect_version(ctx),True),
        ("GitHub 压缩 API",lambda:api_version(ctx,True),True),
        ("GitHub API 重试",lambda:api_version(ctx,False),True),
        ("aria2 官方网站",lambda:official_site_version(ctx),False)):
        try:
            if name=="GitHub API 重试":time.sleep(.6)
            version=method();note(f"{name} 检测成功：{version}")
            return {"version":version,"source":name,"authoritative":authoritative}
        except (OSError,ValueError,HTTPException,EOFError,zlib.error) as exc:
            note(f"{name}: {type(exc).__name__}: {exc}")
    raise UpdateCheckError("暂时无法获取最新版本；当前内核不受影响。请检查网络或代理后重试，详细原因见运行日志。")
def latest_release(diagnostic=None):return check_release(diagnostic)["version"]
def needs_update(installed,latest):return version_tuple(latest)>version_tuple(installed)
