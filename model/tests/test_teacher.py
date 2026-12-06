"""python -m unittest discover -s tests（不需要 PyTorch）"""
import random
import unittest

import numpy as np

from petmodel.data import run_episode
from petmodel.scenarios import SCENARIOS, run_teacher, summarize
from petmodel.schema import FEATURES, N_FEATURES
from petmodel.teacher import Needs, Stim, Teacher, Traits


class TeacherTest(unittest.TestCase):
    def test_same_seed_same_episode(self):
        a, b = run_episode(7, 300), run_episode(7, 300)
        for x, y in zip(a, b):
            np.testing.assert_array_equal(x, y)
        self.assertEqual(a[0].shape, (300, N_FEATURES))
        self.assertEqual(len(FEATURES), N_FEATURES)

    def test_scenarios_match_rules(self):
        want = {  # 依 brain.dart 的規則推得出來的結果
            "親人的貓，慢慢摸臉頰 10 秒": (0.95, 1.0),
            "膽小的貓，突然拍手": (0.95, 1.0),
            "一般的貓，一直摸肚子 40 秒": (0.95, 1.0),
            "高冷的貓，很快地亂摸背": (0.95, 1.0),
            "睡著的貓，被摸頭": (0.95, 1.0),
        }
        for sc in SCENARIOS:
            if sc.name in want:
                v = summarize(sc, run_teacher(sc, 50))[0][1]
                lo, hi = want[sc.name]
                self.assertTrue(lo <= v <= hi, f"{sc.name}: {v}")

    def test_talking_makes_clingy_cat_come(self):
        by = {sc.name: summarize(sc, run_teacher(sc, 100))[0][1] for sc in SCENARIOS if "黏人" in sc.name}
        self.assertGreater(by["黏人的貓，叫牠 4 秒"], by["黏人的貓，不叫牠（對照組）"] + 0.3)

    def test_poke_wakes_sleeping_cat(self):
        t = Teacher(Traits(), random.Random(1))
        t.needs = Needs(0.5, 0.2, 0.3)
        t.start_asleep()
        t.step(Stim(poke=True))
        self.assertFalse(t.asleep)


if __name__ == "__main__":
    unittest.main()
