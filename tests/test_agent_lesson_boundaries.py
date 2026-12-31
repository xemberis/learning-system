"""离线核对开放题评分材料和正式迁移题的验收约定。"""

import json

import pytest

from core import ai_review
from core.loader import find_problem
from core.self_check import assess, exercise_page


def _lesson(slug):
    topic, lesson = find_problem("agent_dev", f"agent_dev/{slug}")
    assert lesson is not None
    return topic, lesson


@pytest.mark.parametrize(
    ("slug", "scenario", "rubric_checks", "reference_checks", "obsolete_reference"),
    [
        (
            "05_modular_config/07_coupling",
            "UI 调核心服务；核心服务取数，把行交给可单测的纯计算函数。",
            ("UI 调 core，core 调 data", "接口注入数据源", "界面直接查库", "业务规则"),
            ("st.write(dept_average_scores())", "avg_by_dept(get_survey_rows())", "假取数器"),
            "data = get_survey_rows(); st.write",
        ),
        (
            "07_write_spec/02_api_spec",
            "成功 200 返回 {user_id: 整数}；失败 400 返回 {code: 字符串}，区分用户名占用和邮箱无效。",
            ("成功响应体的字段和类型", "失败响应体", "业务错误码"),
            ("201", '"created_at"', '"error"'),
            None,
        ),
        (
            "08_read_code/04_silent_error",
            "成功可返回空列表；解析失败返回失败标志，或向调用方抛出异常。",
            ("调用方", "仅记录日志或打印后仍返回", "不满足"),
            ("空文件正常返回", "失败状态", "FileNotFoundError", "ValueError"),
            "至少要**留痕**",
        ),
    ],
)
def test_open_grading_receives_aligned_criteria(
    monkeypatch, slug, scenario, rubric_checks, reference_checks, obsolete_reference,
):
    _, lesson = _lesson(slug)

    def capture(prompt, system, models):
        rubric = prompt.split("评分标准（rubric）：", 1)[1].split("参考答案：", 1)[0]
        reference = prompt.split("参考答案：", 1)[1].split("学生回答：", 1)[0]
        for point in rubric_checks:
            assert point in rubric
        for point in reference_checks:
            assert point in reference
        if obsolete_reference:
            assert obsolete_reference not in reference
        assert scenario in prompt
        assert "只要实质等价就给同样的分" in system
        return json.dumps({"passed": True, "score": 90, "feedback": "离线替身"}), "fixture-only"

    monkeypatch.setattr(ai_review, "_call_chain", capture)
    result = ai_review.grade_open_answer("agent_dev", lesson.to_dict(), scenario)
    assert result["model"] == "fixture-only"


def _transfer_page(monkeypatch, slug):
    topic, lesson = _lesson(slug)
    monkeypatch.setattr("core.self_check._transfer_window", lambda *args: (0, None, 0))
    page, phase, _ = exercise_page(lesson, topic, dao=None)
    assert phase == "transfer"
    return page


def test_callback_transfer_distinguishes_null_and_missing_score(monkeypatch):
    page = _transfer_page(monkeypatch, "14_api_json/a08")
    assert "score 字段存在但值为 null" in page["statement"]
    assert "缺少 score 字段" in page["statement"]
    assert "两种输入分别" in page["reference_answer"]
    assert "不覆盖已生效的 6 分" in page["reference_answer"]
    assert "不写成 0 分" in page["reference_answer"]
    assert "不覆写已有有效分" in page["rubric"][2]
    assert page["options"][page["correct"]] == "6 分（保留 r2 有效分）"


def test_retry_transfer_reference_shows_every_stage(monkeypatch):
    page = _transfer_page(monkeypatch, "15_retry_review/b05")
    required_stages = [
        ("X 首发", "1 行、累计 3 分"),
        ("Y 主动重做", "2 行、累计 4 分"),
        ("X 迟到重发", "每次仍为 2 行、累计 4 分"),
        ("Y 同号冲突", "累计仍为 4 分", "Y 原记录仍为 1 分"),
    ]
    lines = page["reference_answer"].strip().splitlines()
    assert len(lines) == len(required_stages)
    for line, stage in zip(lines, required_stages):
        assert all(phrase in line for phrase in stage), line
    assert page["options"][page["correct"]] == "2 行、4 分"
    assert "按时间顺序" in page["statement"]


def test_arbitration_transfer_asks_for_original_evaluations(monkeypatch):
    page = _transfer_page(monkeypatch, "16_scoring_rubric/e09")
    assert "保留甲乙两人的原评分，另记仲裁分和理由" in page["statement"]
    assert "保留原评记录" in page["rubric"][2]
    assert "保留两人原分和仲裁理由" in page["reference_answer"]
    assert page["options"][page["correct"]] == "3 分"

    answer = {"choice": page["correct"]}
    assert assess(page, answer, ["hit", "hit", "hit"])[:2] == (True, 10)
    passed, score, feedback = assess(page, answer, ["hit", "hit", "miss"])
    assert (passed, score) == (True, 8)
    assert page["rubric"][2] in feedback
