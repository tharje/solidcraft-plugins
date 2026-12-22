import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import build_site, compat


class Compatibility(unittest.TestCase):
    def test_only_recheck_changed_downloads_and_failed_legacy_results(self):
        old = {"solidcraft": "1", "release": "v2", "loads": True, "tested": "2026-12-01"}
        results = {"changed": dict(old, zip="dataset.zip"), "unchanged": dict(old, zip="unchanged.zip"),
                   "legacy": old, "failed": dict(old, loads=False)}
        plugins = [{"slug": slug, "release": {"tag": "v2", "zip": slug + ".zip"}} for slug in results]
        self.assertIsNone(build_site.tested(plugins[0], results))
        self.assertIsNotNone(build_site.tested(plugins[2], results))

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(compat, "DATA", tmp), \
             mock.patch.object(sys, "argv", ["compat.py"]), mock.patch.object(build_site, "build"), \
             mock.patch.object(compat, "solidcraft", return_value=("1", "build")), \
             mock.patch.object(compat, "try_plugin", side_effect=lambda *_: {"loads": False}) as check:
            Path(tmp, "plugins.json").write_text(json.dumps({"plugins": plugins}))
            path = Path(tmp, "compat.json")
            path.write_text(json.dumps({"plugins": results}))
            compat.main()
            self.assertEqual(check.call_args_list, [mock.call("build", "changed.zip"), mock.call("build", "failed.zip")])
            saved = json.loads(path.read_text())["plugins"]
            self.assertEqual(saved["legacy"], dict(old, zip="legacy.zip"))
            self.assertEqual(saved["changed"]["zip"], "changed.zip")
            check.reset_mock()
            compat.main()
            check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
