# -*- coding: utf-8 -*-
"""organize.py 的 v5.3 回归测试：全部在临时目录里跑，不碰真实工作区。

运行：在本仓库根目录执行 python -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("organize", ROOT / "scripts" / "organize.py")
organize = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(organize)

CHAPTERS = {
    "第十五章-电流和电路": ["第十五章", "15.2", "电路", "串联", "并联", "电流"],
    "第十六章-电压 电阻": ["第十六章", "16.2", "电压", "电阻", "电压的规律"],
    "第十七章-欧姆定律": ["第十七章", "17.2", "欧姆定律", "电阻的测量"],
    "第十八章-电功率": ["第十八章", "18.1", "电功率", "电能 电功"],
    "第十九章-生活用电": ["第十九章", "19.1", "生活用电", "安全用电", "家庭电路"],
    "第二十章-电与磁": ["第二十章", "20.1", "电与磁", "磁现象"],
    "期末复习文件夹": ["期末复习文件夹", "期末复习"],
}


def make_config(**over):
    cfg = {
        "general": {"inbox": "待处理/收件箱"},
        "chapters": CHAPTERS,
        "owned": {"待处理": "x"},
        "rules": [],
        "structure": [],
    }
    cfg.update(over)
    return cfg


class ChapterTest(unittest.TestCase):
    def test_section_number_beats_generic_keyword(self):
        self.assertEqual(organize.chapter_of("19.1家庭电路-详案.docx", CHAPTERS),
                         "第十九章-生活用电")

    def test_section_number_with_pdf_suffix(self):
        self.assertEqual(organize.chapter_of("16.2电压-课件.pdf", CHAPTERS),
                         "第十六章-电压 电阻")

    def test_unregistered_section_is_not_guessed(self):
        cfg = make_config(rules=[{
            "id": "R-教案", "locations": ["**"],
            "filter": {"name": "详案", "ext": [".docx"]},
            "action": {"target": "教学/教案/{chapter}"} }])
        d = organize.resolve("21.1现代顺风耳-详案.docx", "21.1现代顺风耳-详案.docx", "",
                             cfg, workspace=".")
        self.assertEqual(d["action"], "inbox")
        self.assertEqual(d["confidence"], "low")
        self.assertIn("--dest", d["reason"])

    def test_tied_keywords_are_ambiguous(self):
        chapters = {"第十五章-电流和电路": ["电路"], "第十六章-电压 电阻": ["电压"]}
        self.assertIsNone(organize.chapter_of("电路电压-详案.docx", chapters))

    def test_longest_keyword_wins(self):
        self.assertEqual(
            organize.chapter_of("串、并联电路中电压的规律-第1课时-仅多媒体-详案.docx", CHAPTERS),
            "第十六章-电压 电阻")

    def test_review_folder_wins(self):
        self.assertEqual(
            organize.chapter_of("15.0电流和电路-期末复习-第1课时-仅多媒体-详案.docx", CHAPTERS),
            "期末复习文件夹")


class StructureTest(unittest.TestCase):
    def test_chapter_placeholder_only_accepts_registered_chapters(self):
        cfg = make_config(structure=[{"path": "教学/教案/{chapter}", "files": {".docx": ""}}])
        specs = organize.load_structure(cfg)
        self.assertEqual(organize.structure_eval(
            "教学/教案/第十五章-电流和电路/a.docx", specs)[0], "ok")
        self.assertNotEqual(organize.structure_eval(
            "教学/教案/随便一个文件夹/a.docx", specs)[0], "ok")

    def test_dirs_glob(self):
        cfg = make_config(structure=[{
            "path": "教学/课件与文本/{chapter}", "files": {".enbx": ""},
            "dirs": ["课件素材", "*解包"]}])
        specs = organize.load_structure(cfg)
        self.assertEqual(organize.structure_eval(
            "教学/课件与文本/第二十章-电与磁/第1节 解包/抽帧/a.png", specs)[0], "ok")


class DestSafetyTest(unittest.TestCase):
    def test_drive_absolute_and_dotdot_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNotNone(organize.validate_dest("D:/escape", "x.md", td))
            self.assertIsNotNone(organize.validate_dest("../x", "x.md", td))
            self.assertIsNone(organize.validate_dest("工具与方案", "x.md", td))

    def test_resolve_rejects_escaping_dest(self):
        cfg = make_config()
        with tempfile.TemporaryDirectory() as td:
            d = organize.resolve("x.md", "x.md", "D:/escape", cfg, td)
            self.assertEqual(d["action"], "inbox")
            self.assertIn("dest_error", d)

    def test_name_with_separator_rejected(self):
        d = organize.resolve("../x.md", "../x.md", "", make_config(), ".")
        self.assertIn("dest_error", d)


class LintCoverageTest(unittest.TestCase):
    def test_rule_target_structure_gap_warns(self):
        cfg = make_config(
            structure=[{"path": "教学/试卷与命题/{学年学期}/{考试}",
                        "files": {".docx": ""}}],
            rules=[{"id": "R-试卷", "locations": ["**"],
                    "filter": {"ext": [".docx"]},
                    "action": {"target": "教学/试卷与命题"}}])
        specs = organize.load_structure(cfg)
        problem = organize.rule_target_problem(cfg["rules"][0], specs, cfg)
        self.assertTrue(problem)
        self.assertIn("结构", problem)
        cfg["rules"][0]["requires_dest"] = True
        self.assertIsNone(organize.rule_target_problem(cfg["rules"][0], specs, cfg))

    def test_requires_dest_goes_inbox(self):
        cfg = make_config(rules=[{
            "id": "R-试卷", "locations": ["**"],
            "filter": {"name": "答题卡", "ext": [".pdf"]},
            "action": {"target": "教学/试卷与命题"},
            "requires_dest": True}])
        d = organize.resolve("答题卡-期中.pdf", "答题卡-期中.pdf", "", cfg, ".")
        self.assertEqual(d["action"], "inbox")
        self.assertIn("--dest", d["reason"])


class ScanCategoryTest(unittest.TestCase):
    def test_structure_bad_and_unknown_are_separated(self):
        with tempfile.TemporaryDirectory() as td:
            for rel in ["教学/培优辅潜/培优/a.png", "教学/培优辅潜/随便.png",
                        "教学/培优辅潜/好的.docx", "无规则.png"]:
                p = os.path.join(td, rel.replace("/", os.sep))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write("x")
            cfg = make_config(chapters={}, structure=[{
                "path": "教学/培优辅潜", "files": {".docx": ""}}])
            res = organize.scan(td, cfg)
            bad = {s["source"] for s in res["structure_bad"]}
            self.assertIn("教学/培优辅潜/培优/a.png", bad)
            self.assertIn("教学/培优辅潜/随便.png", bad)
            self.assertIn("无规则.png", res["unknown"])
            self.assertEqual(res["counts"]["structure_ok"], 1)
            self.assertIn("结构不合规：2", organize.summary_counts(res))


class ApplyUndoTest(unittest.TestCase):
    def test_partial_failure_leaves_undo_record(self):
        with tempfile.TemporaryDirectory() as td:
            for n in ("报告1.md", "报告2.md"):
                with open(os.path.join(td, n), "w", encoding="utf-8") as f:
                    f.write(n)
            cfg = make_config(chapters={}, rules=[{
                "id": "R-报告", "locations": ["**"],
                "filter": {"name": "报告", "ext": [".md"]},
                "action": {"target": "归档区"}}])
            res = organize.scan(td, cfg)
            self.assertEqual(len(res["moves"]), 2)
            rp = os.path.join(td, "report.json")
            with open(rp, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False)
            real_move = organize.shutil.move
            calls = {"n": 0}
            def flaky(a, b):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("disk busy (test)")
                return real_move(a, b)
            args = SimpleNamespace(workspace=td, dry_run=False, from_report=rp,
                                   prune_empty=False)
            with mock.patch.object(organize.shutil, "move", side_effect=flaky):
                rc = organize.cmd_apply(args, cfg)
            self.assertEqual(rc, 1)
            moved = os.path.join(td, "归档区", "报告1.md")
            self.assertTrue(os.path.exists(moved))
            with open(os.path.join(td, ".organize", "journal", "last.json"),
                      encoding="utf-8") as f:
                last = json.load(f)
            self.assertEqual(len(last), 1)
            rc2 = organize.cmd_undo(SimpleNamespace(workspace=td, batch=""), cfg)
            self.assertEqual(rc2, 0)
            self.assertTrue(os.path.exists(os.path.join(td, "报告1.md")))
            self.assertFalse(os.path.exists(moved))


if __name__ == "__main__":
    unittest.main()
