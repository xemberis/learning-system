# -*- coding: utf-8 -*-
"""agent_dev 题库纵向普查钉桩（l920-05）。

口径同 l920-01，只读题库文件，零写库零源码改动。
agent_dev 专属：rubric 键集形态——多数题为「多评分点」题（judge_mode=ai_open），
loader 把 yaml 的 rubric list 渲染成「- 要点」行文本；本文件钉 rubric 行数分布与行前缀契约。

当前试学批次包含 100 题、18 个专题，逐项核对难度、评分方式、答案字段和提示。
"""
import collections

from core.loader import load_language

LANG = "agent_dev"
EXPECTED_TOPICS = 21
EXPECTED_PROBLEMS = 115
EXPECTED_DIFF = {1: 14, 2: 42, 3: 43, 4: 14, 5: 2}
EXPECTED_RUBRIC_LINES = {3: 31, 4: 25, 5: 10, 6: 9, 7: 3}
EXPECTED_SLUGS = (
    "01_git_basics", "02_debug_read", "03_spec_writing", "04_review_agent",
    "05_modular_config", "06_frontier", "07_data_security", "07_write_spec",
    "08_read_code", "08_review_pr", "09_decompose", "10_debug_logs",
    "11_real_tasks", "12_spec_iteration", "13_multi_round",
    "14_api_json", "15_retry_review", "16_scoring_rubric",
    "17_prompt_deepening", "18_vertical_slice_tdd", "19_harness_and_verify",
)
TRIAL_TOPIC_IDS = {
    "14_api_json": [f"a{n:02}" for n in range(1, 9)],
    "15_retry_review": [f"b{n:02}" for n in range(1, 6)],
    "16_scoring_rubric": [f"e{n:02}" for n in range(5, 10)],
}


def _topics():
    return load_language(LANG)


def _problems():
    return [p for t in _topics() for p in t.problems]


def test_题数100且专题18():
    topics = _topics()
    problems = [p for t in topics for p in t.problems]
    assert len(topics) == EXPECTED_TOPICS, f"agent_dev topic 数漂移：{len(topics)} != {EXPECTED_TOPICS}"
    assert len(problems) == EXPECTED_PROBLEMS, f"agent_dev 题数漂移：{len(problems)} != {EXPECTED_PROBLEMS}"


def test_topic_slug集合精确():
    slugs = tuple(t.slug for t in _topics())
    assert slugs == EXPECTED_SLUGS, (
        f"agent_dev topic slug 集合漂移：新增={sorted(set(slugs) - set(EXPECTED_SLUGS))} "
        f"缺失={sorted(set(EXPECTED_SLUGS) - set(slugs))}"
    )


def test_difficulty直方图精确():
    got = dict(sorted(collections.Counter(p.difficulty for p in _problems()).items()))
    assert got == EXPECTED_DIFF, f"agent_dev difficulty 分布漂移：{got} != {EXPECTED_DIFF}"
    # agent_dev 是现有课程里唯一覆盖满 1-5 档的题库
    assert set(got) == {1, 2, 3, 4, 5}, f"agent_dev 应覆盖 1-5 全档：{sorted(got)}"


def test_试学专题题号精确且离线可做():
    topics = {topic.slug: topic.problems for topic in _topics()}
    for slug, suffixes in TRIAL_TOPIC_IDS.items():
        assert [p.id for p in topics[slug]] == [
            f"{LANG}/{slug}/{suffix}" for suffix in suffixes
        ]
        for problem in topics[slug]:
            assert problem.judge_mode in {"run", "self_check"}, problem.id
            if problem.judge_mode == "self_check":
                assert problem.reference_answer, problem.id


def test_rubric行数直方图与行前缀契约():
    problems = _problems()
    lines_dist = collections.Counter()
    no_rubric = 0
    list_style = 0   # yaml rubric 为 list → loader 渲染成「- 要点」行
    str_style = 0    # yaml rubric 为字符串 → loader 原样透传（含「评分维度：」「1. …」等混合前缀）
    for p in problems:
        if not p.rubric:
            no_rubric += 1
            continue
        lines = [l for l in p.rubric.split("\n") if l.strip()]
        lines_dist[len(lines)] += 1
        if all(l.startswith("- ") for l in lines):
            list_style += 1
        else:
            str_style += 1
    assert no_rubric == 37, f"agent_dev 无 rubric 题数漂移：{no_rubric} != 37"
    assert dict(sorted(lines_dist.items())) == EXPECTED_RUBRIC_LINES, (
        f"agent_dev rubric 行数分布漂移：{dict(sorted(lines_dist.items()))} != {EXPECTED_RUBRIC_LINES}")
    # 分别统计列表与原样文本格式。
    assert (list_style, str_style) == (66, 12), (
        f"agent_dev rubric 形态漂移：list式={list_style} str式={str_style}")


def test_judge_mode与答案面配对():
    problems = _problems()
    fields = collections.Counter()
    for p in problems:
        for key in ("expected_output", "tests", "rubric", "reference_answer"):
            if getattr(p, key, None):
                fields[key] += 1
    assert dict(fields) == {
        "expected_output": 37, "tests": 11, "rubric": 78, "reference_answer": 68,
    }, f"agent_dev 答案字段计数漂移：{dict(fields)}"
    judge = dict(collections.Counter(p.judge_mode for p in problems))
    assert judge == {"run": 37, "ai_open": 52, "self_check": 26}, f"agent_dev judge_mode 分布漂移：{judge}"
    # 模型评分和离线自评均须有评分量规。
    bad = [p.id for p in problems if p.judge_mode in {"ai_open", "self_check"} and not p.rubric]
    assert bad == [], f"开放题缺少评分量规：{bad}"
    missing = [p.id for p in problems if not p.hints]
    assert missing == [], f"agent_dev 缺 hints 名单漂移：{sorted(missing)}"
