import unittest
from pathlib import Path

from shortgen.audio.mixer import _merge, attach_bgm

CFG = {"bgm": {"default_track": "a", "tracks": {"a": {"file": "pyproject_missing.wav"}, "b": {"file": "README.md"}}}}
ROOT = Path(__file__).resolve().parents[1]


class BgmTest(unittest.TestCase):
    def test_missing_default_only_warns(self):
        spec = {"warnings": []}
        attach_bgm(spec, CFG, ROOT)
        self.assertEqual(len(spec["warnings"]), 1)
        self.assertNotIn("bgm_tracks", spec)

    def test_override(self):
        spec = {"warnings": []}
        attach_bgm(spec, CFG, ROOT, "b")
        self.assertEqual(spec["bgm_tracks"][0]["id"], "b")
        with self.assertRaises(FileNotFoundError):
            attach_bgm(spec, CFG, ROOT, "no_such_file.mp3")

    def test_merge_close_voices(self):
        self.assertEqual(_merge([(3, 4), (0, 1), (1.2, 2)]), [(0, 2), (3, 4)])


if __name__ == "__main__":
    unittest.main()
