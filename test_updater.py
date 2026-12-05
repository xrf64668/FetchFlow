import io, json, unittest
from unittest.mock import patch
from updater import latest_release, needs_update, version_tuple, URL
class TestUpdater(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(needs_update("1.9.0","1.10.0"))
        self.assertTrue(needs_update("aria2 1.37.0","release-1.38.0"))
        self.assertFalse(needs_update("1.37.0","1.37.0"))
        self.assertFalse(needs_update("1.37.1","1.37.0"))
    def test_invalid(self):
        with self.assertRaises(ValueError): version_tuple("no version")
    @patch("updater.urlopen")
    def test_official_release(self,mock):
        fake=io.BytesIO(json.dumps({"tag_name":"release-1.37.0","draft":False,"prerelease":False}).encode())
        mock.return_value=fake
        self.assertEqual(latest_release(),"1.37.0")
        self.assertEqual(mock.call_args.args[0].full_url,URL)
    @patch("updater.urlopen")
    def test_prerelease(self,mock):
        mock.return_value=io.BytesIO(b'{"tag_name":"release-1.38.0","prerelease":true}')
        with self.assertRaises(ValueError): latest_release()
if __name__=="__main__": unittest.main()
