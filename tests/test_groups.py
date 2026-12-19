import unittest

from shortgen.config import get_project_root
from shortgen.direction.groups import expand_cut, expand_duels, expand_groups
from shortgen.direction.plan import SETS, load_plan


class GroupsTest(unittest.TestCase):
    def test_ring_faces_center_and_skips_gap(self):
        g = {"kind": "ring", "center": [0, 10], "radius": 4, "count": 8, "jitter": 0, "gaps": [[80, 100]]}
        people = expand_groups([g])
        self.assertEqual(len(people), 7)
        self.assertEqual(people[0]["at"], [0, 6, 0])   # 角度0は手前
        self.assertEqual(people[0]["face"], 180)       # 中央（奥）を向く

    def test_same_seed_gives_same_people(self):
        g = {"kind": "rows", "x": [0, 8], "y": 1, "skip": 0.3, "seed": 5}
        self.assertEqual(expand_groups([g]), expand_groups([g]))

    def test_duel_alternates(self):
        actors, hits = expand_duels([{"id": "d", "ranks": ["D", "E"], "at": [0, 0], "first": 0.5, "every": 0.5}], 2.2)
        self.assertEqual([a["robot"] for a in actors], ["D", "E"])
        self.assertEqual([h["by"] for h in hits], ["d_a", "d_b", "d_a", "d_b"])

    def test_hit_puts_everything_on_the_same_moment(self):
        raw = {
            "actors": [{"id": "r", "robot": "A", "at": [0, 0]}, {"id": "h", "who": "主人公", "at": [0, 2]}],
            "hits": [{"at": "sub1-0.05", "by": "r", "target": "h", "limb": "leg_r", "power": 1, "sfx": "ガンッ", "firm": True}],
        }
        d = expand_cut(raw, 3)
        moments = [d["effects"][0]["at"], d["shakes"][0]["at"], d["sfx"][0]["at"], d["actors"][0]["strikes"][0]["at"]]
        self.assertEqual(set(moments), {"sub1-0.05"})
        self.assertTrue(d["actors"][1]["struck"][0]["firm"])
        self.assertNotIn("hits", d)
        self.assertNotIn("strikes", raw["actors"][0])  # 元のプランは書き換えない

    def test_hit_on_unknown_actor_is_an_error(self):
        with self.assertRaises(ValueError):
            expand_cut({"actors": [], "hits": [{"at": 1, "by": "x", "target": "y"}]}, 3)

    def test_sample_plan_covers_every_story_cut(self):
        plan = load_plan(get_project_root() / "samples" / "appendix_a_plan.yaml")
        self.assertEqual(sorted(map(int, plan)), list(range(1, 28)))
        self.assertLessEqual({c["set"] for c in plan.values() if "set" in c}, SETS)


if __name__ == "__main__":
    unittest.main()
