"""PyYAML を用いた UTF-8 YAML / JSON 読み書きユーティリティ。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml


class YamlParseError(ValueError):
    """YAML パース失敗時の例外。"""


def loads_yaml(text: str) -> Any:
    """YAML テキストを Python オブジェクトへ変換する。"""
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise YamlParseError(f"YAML パースエラー: {exc}") from exc


def dumps_yaml(data: Any) -> str:
    """Python オブジェクトを UTF-8 YAML テキストへ変換する。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def load_yaml(path: str | Path) -> Any:
    """YAML または JSON ファイルを UTF-8 で読み込む。"""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        return json.loads(text)
    return loads_yaml(text)


def dump_yaml(data: Any, path: str | Path) -> Path:
    """YAML または JSON ファイルへ UTF-8 で書き出す。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".json":
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        p.write_text(dumps_yaml(data), encoding="utf-8")
    return p
