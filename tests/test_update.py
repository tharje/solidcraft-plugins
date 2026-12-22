import os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import update


def asset(name, downloads=0):
    return {"name": name, "download_count": downloads,
            "browser_download_url": f"https://example.test/dl/{name}"}


def release(tag, assets, date, body=""):
    return {"tag_name": tag, "html_url": f"https://example.test/rel/{tag}", "published_at": date,
            "body": body, "assets": assets, "draft": False, "prerelease": False}


REPO = {"full_name": "alice/plugins", "name": "plugins", "default_branch": "main", "topics": [],
        "html_url": "https://github.com/alice/plugins", "owner": {"login": "alice", "avatar_url": ""},
        "description": "Three plugins", "archived": False, "private": False}


def manifest(pid):
    return (f"{pid}/plugin.json", {"id": pid, "name": pid, "version": "1.0.0", "runtime": {"commands": []}})


def collect(found, releases):
    """plugins() for a repo whose releases are newest first, with no network."""
    def fake_get(path, raw=False):
        if path.endswith("/releases/latest"):
            return releases[0]
        if "/releases?" in path:
            return releases
        return REPO
    with mock.patch.object(update, "get", fake_get), \
         mock.patch.object(update, "manifests", lambda *a: found), \
         mock.patch.object(update, "readme_image", lambda *a, **k: None), \
         mock.patch.object(update, "icon", lambda *a, **k: None):
        return {p["id"]: p for p in update.plugins("alice/plugins")}


class PerPluginRelease(unittest.TestCase):
    def setUp(self):
        self.found = [manifest("skadis-hooks"), manifest("snap-fit-pins"), manifest("voronoi-holes")]
        self.releases = [  # newest first, one release per plugin
            release("skadis-hooks-v0.6.0", [asset("skadis-hooks.zip", 3)], "2026-12-12T10:00:00Z", "hooks notes"),
            release("snap-fit-pins-v0.2.0", [asset("snap-fit-pins.zip", 5)], "2026-12-10T10:00:00Z", "pins notes"),
            release("voronoi-holes-v1.1.0", [asset("voronoi-holes.zip", 7)], "2026-12-01T10:00:00Z", "voronoi notes"),
        ]

    def test_every_plugin_gets_the_release_its_zip_came_from(self):
        out = collect(self.found, self.releases)
        for pid, tag, notes in [("skadis-hooks", "skadis-hooks-v0.6.0", "hooks notes"),
                                ("snap-fit-pins", "snap-fit-pins-v0.2.0", "pins notes"),
                                ("voronoi-holes", "voronoi-holes-v1.1.0", "voronoi notes")]:
            rel = out[pid]["release"]
            self.assertEqual(rel["tag"], tag)
            self.assertEqual(rel["notes"], notes)
            self.assertEqual(rel["zip"], f"https://example.test/dl/{pid}.zip")

    def test_the_newest_release_with_the_plugins_zip_wins(self):
        self.releases.insert(2, release("snap-fit-pins-v0.1.0", [asset("snap-fit-pins.zip", 1)], "2026-11-01T10:00:00Z"))
        out = collect(self.found, self.releases)
        self.assertEqual(out["snap-fit-pins"]["release"]["tag"], "snap-fit-pins-v0.2.0")

    def test_downloads_are_still_counted_per_plugin(self):
        self.assertEqual(collect(self.found, self.releases)["voronoi-holes"]["downloads"], 7)

    def test_a_plugin_with_no_zip_anywhere_keeps_the_latest_release_without_a_zip(self):
        out = collect(self.found + [manifest("no-zip")], self.releases)
        self.assertIsNone(out["no-zip"]["release"]["zip"])


class OnePluginRepo(unittest.TestCase):
    def test_mesh_check_viewer_is_a_printing_tool_even_with_the_model_context_protocol_topic(self):
        self.assertEqual(update.category({"id": "mesh-check-viewer", "name": "Mesh Check Viewer",
                                          "description": "STL check", "topics": ["model-context-protocol"]}),
                         "3D printing")

    def test_a_repo_with_one_plugin_still_uses_the_latest_release(self):
        releases = [release("v2.0.0", [asset("anything.zip")], "2026-12-12T10:00:00Z", "new"),
                    release("v1.0.0", [asset("solo.zip")], "2026-11-01T10:00:00Z", "old")]
        out = collect([manifest("solo")], releases)
        self.assertEqual(out["solo"]["release"]["tag"], "v2.0.0")
        self.assertEqual(out["solo"]["release"]["zip"], "https://example.test/dl/anything.zip")


if __name__ == "__main__":
    unittest.main()
