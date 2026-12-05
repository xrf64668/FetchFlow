"""Read-only update check against aria2's official GitHub release API."""
import json, re, ssl
from urllib.request import Request, urlopen
URL="https://api.github.com/repos/aria2/aria2/releases/latest"
RELEASES="https://github.com/aria2/aria2/releases"
def version_tuple(value):
    m=re.search(r"(\d+)\.(\d+)\.(\d+)",str(value))
    if not m: raise ValueError("无法识别版本号")
    return tuple(map(int,m.groups()))
def latest_release():
    try:
        import certifi
        context=ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        context=ssl.create_default_context()
    req=Request(URL,headers={"Accept":"application/vnd.github+json","User-Agent":"FetchFlow/1.1"})
    with urlopen(req,timeout=12,context=context) as response:
        obj=json.loads(response.read(1024*1024))
    if obj.get("draft") or obj.get("prerelease"): raise ValueError("未找到稳定版")
    tag=obj.get("tag_name",""); version=version_tuple(tag)
    return ".".join(map(str,version))
def needs_update(installed,latest):
    return version_tuple(latest)>version_tuple(installed)
