import io, json, unittest
from urllib.error import HTTPError,URLError
from unittest.mock import patch
from updater import latest_release, needs_update, version_tuple, URL,LATEST_PAGE,UpdateCheckError,MAX_RESPONSE,read_complete,stable_tag

class Response(io.BytesIO):
    def __init__(self,data=b"",url=LATEST_PAGE,headers=None,fragment=0):
        super().__init__(data);self.url=url;self.headers=headers or {};self.fragment=fragment
    def geturl(self):return self.url
    def read(self,n=-1):return super().read(min(n,self.fragment) if self.fragment and n>=0 else n)
def release(tag="release-1.37.0",**kwargs):
    return json.dumps(dict(tag_name=tag,draft=False,prerelease=False,**kwargs)).encode()
class TestUpdater(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(needs_update("1.9.0","1.10.0"))
        self.assertTrue(needs_update("aria2 1.37.0","release-1.38.0"))
        self.assertFalse(needs_update("1.37.0","1.37.0"))
        self.assertFalse(needs_update("1.37.1","1.37.0"))
    def test_invalid(self):
        with self.assertRaises(ValueError):version_tuple("no version")
        for tag in ("release-1.38.0-rc1","not-1.2.3","release-1.2","release-1.2.3/other"):
            with self.assertRaises(ValueError):stable_tag(tag)
    @patch("updater.urlopen")
    def test_official_page_redirect(self,mock):
        mock.return_value=Response(url="https://github.com/aria2/aria2/releases/tag/release-1.37.0")
        self.assertEqual(latest_release(),"1.37.0")
        self.assertEqual(mock.call_count,1)
        self.assertEqual(mock.call_args.args[0].get_method(),"HEAD")
    @patch("updater.urlopen")
    def test_api_fallback(self,mock):
        data=release()
        mock.side_effect=[URLError("blocked"),Response(data,headers={"Content-Length":str(len(data))},fragment=9)]
        self.assertEqual(latest_release(),"1.37.0")
        self.assertEqual(mock.call_args.args[0].full_url,URL)
    @patch("updater.urlopen")
    def test_truncated_json_fails_cleanly(self,mock):
        data=release(body="notes"*3000);notes=[]
        mock.side_effect=[URLError("blocked"),Response(data[:-50],headers={"Content-Length":str(len(data))})]
        with self.assertRaises(UpdateCheckError):latest_release(notes.append)
        self.assertTrue(any("不完整" in n for n in notes))
    @patch("updater.urlopen")
    def test_large_json_full_response(self,mock):
        data=release(body="x"*(1024*1024+1000))
        mock.side_effect=[URLError("blocked"),Response(data,headers={"Content-Length":str(len(data))},fragment=16384)]
        self.assertEqual(latest_release(),"1.37.0")
    @patch("updater.urlopen")
    def test_invalid_json_or_html(self,mock):
        for data in (b'{"body":"incomplete',b'<html>proxy</html>',b'[]'):
            mock.side_effect=[URLError("blocked"),Response(data)]
            with self.assertRaises(UpdateCheckError):latest_release()
    @patch("updater.urlopen")
    def test_prerelease(self,mock):
        mock.side_effect=[Response(url="https://github.com/aria2/aria2/releases/tag/release-1.38.0-rc1"),Response(b'{"tag_name":"release-1.38.0","prerelease":true}')]
        with self.assertRaises(UpdateCheckError):latest_release()
    @patch("updater.urlopen")
    def test_external_redirect_rejected(self,mock):
        mock.side_effect=[Response(url="https://example.org/aria2/aria2/releases/tag/release-9.9.9"),URLError("unavailable")]
        with self.assertRaises(UpdateCheckError):latest_release()
    def test_size_bound(self):
        with self.assertRaises(ValueError):read_complete(Response(headers={"Content-Length":str(MAX_RESPONSE+1)}))
if __name__=="__main__":unittest.main()
