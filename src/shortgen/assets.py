"""登場人物の登録簿（assets.yaml）。カット表の文章から、誰が出ているかを見分ける。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shortgen.config import get_project_root, load_config_file

MOB = "モブ"


@dataclass(frozen=True)
class Character:
    name: str
    skin: str
    aliases: tuple[str, ...] = ()
    about: str = ""
    scale: float = 1.0


@dataclass(frozen=True)
class AssetsConfig:
    characters: dict[str, Character]
    crowd_skins: tuple[str, ...]
    crowd_aliases: tuple[str, ...]
    blender: str | None = None

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AssetsConfig":
        local = get_project_root() / "configs" / "assets.local.yaml"  # 自分だけの割り当て（git に入らない）
        raw: dict[str, Any] = load_config_file(path or (local if local.exists() else None), "assets.yaml")
        chars = {}
        for name, d in (raw.get("characters") or {}).items():
            if not isinstance(d, dict) or not d.get("skin"):
                raise ValueError(f"assets.yaml: 「{name}」に skin（スキンのファイル名）がありません。")
            chars[str(name)] = Character(
                str(name), str(d["skin"]), tuple(map(str, d.get("aliases") or ())),
                str(d.get("about") or ""), float(d.get("scale") or 1.0),
            )
        crowd = raw.get("crowd") or {}
        if not crowd.get("skins"):
            raise ValueError("assets.yaml: crowd.skins に通行人のスキンを1つ以上書いてください。")
        cfg = cls(
            chars, tuple(crowd["skins"]), tuple(crowd.get("aliases") or ()),
            (raw.get("blender") or {}).get("executable"),
        )
        cfg._alias_map()
        return cfg

    @property
    def skins_dir(self) -> Path:
        return get_project_root() / "assets" / "skins"

    def _alias_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        pairs = [(a, c.name) for c in self.characters.values() for a in (c.name, *c.aliases)]
        for alias, name in [*pairs, *((a, MOB) for a in self.crowd_aliases)]:
            if out.setdefault(alias, name) != name:
                raise ValueError(f"assets.yaml: 呼び名「{alias}」が {out[alias]} と {name} で重複しています。")
        return out

    def people_in(self, text: str) -> list[str]:
        """文章に出てくる人物を、現れる順に返す（長い呼び名を優先。モブは「モブ」）。"""
        aliases = self._alias_map()
        ordered = sorted(aliases, key=len, reverse=True)
        found: list[str] = []
        i = 0
        while i < len(text):
            hit = next((a for a in ordered if text.startswith(a, i)), None)
            if hit and aliases[hit] not in found:
                found.append(aliases[hit])
            i += len(hit) if hit else 1
        return found

    def missing_skins(self) -> list[str]:
        wanted = {c.skin for c in self.characters.values()} | set(self.crowd_skins)
        return sorted(s for s in wanted if not (self.skins_dir / s).exists())

    def prompt_lines(self) -> str:
        """カット表を作る AI に渡す、使える登場人物の一覧。"""
        lines = [f"   - {c.name}: {c.about}" for c in self.characters.values()]
        lines.append(f"   - {'・'.join(self.crowd_aliases[:5])}: 名前のない人々（セリフは原則なし）")
        return "\n".join(lines)
