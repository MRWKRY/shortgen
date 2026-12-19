"""PyYAML 読み書きユーティリティおよびプロジェクト内の全 YAML 設定ファイルの検証テスト。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from shortgen.config import get_project_root
from shortgen.utils.yaml_io import YamlParseError, dump_yaml, dumps_yaml, load_yaml, loads_yaml


class TestYamlIO(unittest.TestCase):
    def test_pyyaml_roundtrip_complex(self) -> None:
        sample = """
# コメント行
project:
  name: "テスト：ショート動画"  # インラインコメント
  fps: 30
  scale: 0.08
  enabled: true
  optional: null
items:
  - id: first
    patterns: ["あいう", "か: き"]
    offsets: [0.0, -2.5, 1.4]
  - id: second
    note: 'シングル''クォート'
multiline: |
  1行目
  2行目
"""
        parsed = loads_yaml(sample)
        self.assertEqual(parsed["project"]["name"], "テスト：ショート動画")
        self.assertEqual(parsed["project"]["fps"], 30)
        self.assertAlmostEqual(parsed["project"]["scale"], 0.08)
        self.assertTrue(parsed["project"]["enabled"])
        self.assertIsNone(parsed["project"]["optional"])
        self.assertEqual(parsed["items"][0]["patterns"], ["あいう", "か: き"])
        self.assertEqual(parsed["items"][0]["offsets"], [0.0, -2.5, 1.4])
        self.assertEqual(parsed["items"][1]["note"], "シングル'クォート")
        self.assertEqual(parsed["multiline"], "1行目\n2行目\n")

        dumped = dumps_yaml(parsed)
        reparsed = loads_yaml(dumped)
        self.assertEqual(reparsed, parsed)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "out.yaml"
            dump_yaml(parsed, p)
            self.assertEqual(load_yaml(p), parsed)

        with self.assertRaises(YamlParseError):
            loads_yaml("broken: [1, 2")

    def test_all_repo_yaml_files_parse_cleanly(self) -> None:
        root = get_project_root()
        yaml_files = list((root / "configs").rglob("*.yaml"))
        self.assertGreaterEqual(len(yaml_files), 5)
        for yf in yaml_files:
            data = load_yaml(yf)
            self.assertIsInstance(data, dict, f"{yf} should parse to dict")


if __name__ == "__main__":
    unittest.main()
