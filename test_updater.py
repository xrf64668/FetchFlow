import gzip, io, json, unittest
from urllib.error import HTTPError,URLError
from http.client import RemoteDisconnected
from unittest.mock import patch
from updater import (latest_release, check_release, needs_update, version_tuple, URL,LATEST_PAGE,OFFICIAL_SITE,
    UpdateCheckError,MAX_RESPONSE,read_complete,stable_tag,redirect_version,api_version,official_site_version)
class Response(io.BytesIO):
    def __init__(self,data=b"",url=URL,headers=None,fragment=0):
        super().__init__(data);self.url=url;self.headers=headers or {};self.fragment=fragment
    def geturl(self):return self.url
    def read(self,n=-1):return super().read(min(n,self.fragment) if self.fragment and n>=0 else n)
def release(tag="release-1.37.0",**kwargs):return json.dumps(dict(tag_name=tag,draft=False,prerelease=False,**kwargs)).encode()
class TestUpdater(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(needs_update("1.9.0","1.10.0"));self.assertTrue(needs_update("aria2 1.37.0","release-1.38.0"))
        self.assertFalse(needs_update("1.37.0","1.37.0"));self.assertFalse(needs_update("1.37.1","1.37.0"))
    def test_invalid(self):
        with self.assertRaises(ValueError):version_tuple("no version")
        for tag in ("release-1.38.0-rc1","not-1.2.3","release-1.2","release-1.2.3/other"):
            with self.assertRaises(ValueError):stable_tag(tag)
    @patch("updater.build_opener")
    def test_official_page_redirect(self,mock):
        mock.return_value.open.side_effect=HTTPError(LATEST_PAGE,302,"Found",{"Location":"/aria2/aria2/releases/tag/release-1.37.0"},io.BytesIO())
        result=check_release()
        self.assertEqual(result["version"],"1.37.0");self.assertTrue(result["authoritative"])
        self.assertEqual(mock.return_value.open.call_args.args[0].get_method(),"GET")
    @patch("updater.urlopen")
    def test_gzip_api(self,mock):
        data=gzip.compress(release(body="notes"*3000));mock.return_value=Response(data,headers={"Content-Encoding":"gzip","Content-Length":str(len(data))},fragment=7)
        self.assertEqual(api_version(None),"1.37.0")
        self.assertEqual(mock.call_args.args[0].get_header("Accept-encoding"),"gzip")
    @patch("updater.redirect_version",side_effect=RemoteDisconnected("closed"))
    @patch("updater.urlopen")
    @patch("updater.time.sleep")
    def test_truncated_api_retried(self,sleep,mock,redirect):
        data=release(body="notes"*3000);notes=[]
        mock.side_effect=[Response(data[:-100],headers={"Content-Length":str(len(data))}),Response(data,headers={"Content-Length":str(len(data))},fragment=9)]
        result=check_release(notes.append)
        self.assertEqual(result["version"],"1.37.0");self.assertTrue(result["authoritative"]);self.assertTrue(any("不完整" in n for n in notes));self.assertEqual(mock.call_count,2)
    @patch("updater.redirect_version",side_effect=RemoteDisconnected("closed"))
    @patch("updater.urlopen")
    @patch("updater.time.sleep")
    def test_official_site_fallback(self,sleep,mock,redirect):
        html=b'<html><a href="https://github.com/aria2/aria2/releases/tag/release-1.37.0">version 1.37.0</a></html>'
        mock.side_effect=[Response(b'{"a":"truncated'),URLError("blocked"),Response(html,url=OFFICIAL_SITE)]
        result=check_release();self.assertEqual(result["version"],"1.37.0");self.assertFalse(result["authoritative"])
    @patch("updater.urlopen")
    def test_large_json_full_response(self,mock):
        data=release(body="x"*(1024*1024+1000));mock.return_value=Response(data,headers={"Content-Length":str(len(data))},fragment=16384)
        self.assertEqual(api_version(None),"1.37.0")
    @patch("updater.urlopen")
    def test_invalid_json_or_html(self,mock):
        for data in (b'{"body":"incomplete',b'<html>proxy</html>',b'[]',b'{"tag_name":"release-1.38.0","prerelease":true}'):
            mock.return_value=Response(data)
            with self.assertRaises(ValueError):api_version(None)
    @patch("updater.build_opener")
    def test_external_redirect_rejected(self,mock):
        mock.return_value.open.return_value=Response(url="https://example.org/aria2/aria2/releases/tag/release-9.9.9")
        with self.assertRaises(ValueError):redirect_version(None)
    @patch("updater.redirect_version",side_effect=URLError("blocked"))
    @patch("updater.urlopen",side_effect=URLError("blocked"))
    @patch("updater.time.sleep")
    def test_all_fail(self,sleep,mock,redirect):
        with self.assertRaises(UpdateCheckError):latest_release()
    @patch("updater.urlopen")
    def test_site_wrong_version_rejected(self,mock):
        mock.return_value=Response(b'<a href="https://github.com/aria2/aria2/releases/tag/release-1.37.0">version 9.9.9</a>',url=OFFICIAL_SITE)
        with self.assertRaises(ValueError):official_site_version(None)
    def test_size_bound(self):
        with self.assertRaises(ValueError):read_complete(Response(headers={"Content-Length":str(MAX_RESPONSE+1)}))
if __name__=="__main__":unittest.main()
