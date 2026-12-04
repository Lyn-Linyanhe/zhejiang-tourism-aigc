"""旁白事实密度与跨镜重复的回归测试。"""

import unittest

from backend.app.services.narration_quality import (
    fact_count,
    narration_issues,
    repeated_fact_phrases,
)


class NarrationQualityTests(unittest.TestCase):
    def test_fact_heavy_script_is_flagged_per_fact_shot(self):
        shots = [
            {"id": "shot_1", "narration": "雾醒断桥，石栏轮廓浮出水面。2011年，西湖文化景观列入世界遗产名录。"},
            {"id": "shot_2", "narration": "柳浪初醒，莺声穿行新绿间。西湖十景得名于南宋，题名成景。"},
            {"id": "shot_3", "narration": "苏堤春晓，桃红柳绿里行人缓步。三潭石塔立于北宋元祐五年。"},
            {"id": "shot_4", "narration": "雷峰夕照，塔影沉入金色湖面。"},
        ]
        issues = narration_issues(shots, max_facts=2)
        self.assertIn("shot_1", issues)
        self.assertIn("shot_2", issues)
        self.assertIn("shot_3", issues)
        self.assertNotIn("shot_4", issues)
        self.assertTrue(any("超过上限" in item for item in issues["shot_1"]))

    def test_repeated_fact_phrase_is_flagged(self):
        shots = [
            {"id": "shot_1", "narration": "雾醒断桥，石栏缺口留着雨水浅槽。"},
            {"id": "shot_2", "narration": "柳浪初醒，苏堤柳枝垂水。南宋题名的十景，就从这柳浪里展开。"},
            {"id": "shot_3", "narration": "苏堤春晓，桃红柳绿间游人缓行。南宋题名的十景之首，就在这石拱桥影里。"},
        ]
        repeated = repeated_fact_phrases(shots)
        self.assertTrue(any("南宋题名" in phrase for phrase in repeated))
        issues = narration_issues(shots, max_facts=2)
        self.assertTrue(any("重复" in item for item in issues["shot_2"]))
        self.assertTrue(any("重复" in item for item in issues["shot_3"]))

    def test_pure_scenery_narration_passes(self):
        shots = [
            {"id": "shot_1", "narration": "晨雾没散，断桥先醒了。石栏上的雨珠顺着青灰色石缝滑下去。"},
            {"id": "shot_2", "narration": "柳枝垂到水面，风一过，新绿轻轻扫过船篷。"},
        ]
        self.assertEqual(fact_count(shots[0]["narration"]), 0)
        self.assertEqual(narration_issues(shots, max_facts=2), {})


if __name__ == "__main__":
    unittest.main()
