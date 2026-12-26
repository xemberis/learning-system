# -*- coding: utf-8 -*-
"""逐课程核对难度直方和 4～5 档题目的完整题号。"""
import collections

from core.loader import load_language

from ui.components import ALL_LANGS  # R-04（361f 遗留2）：语言轴单一来源
LANGS = tuple(ALL_LANGS)

PINNED_HIST = {
    "python":    {1: 30, 2: 60, 3: 38, 4: 8, 5: 0},    # 136
    "sql":       {1: 13, 2: 25, 3: 21, 4: 1, 5: 0},    # 60
    "r":         {1: 15, 2: 42, 3: 32, 4: 3, 5: 0},    # 92
    "agent_dev": {1: 14, 2: 42, 3: 43, 4: 14, 5: 2},   # 115
}

# 末档（difficulty >= 4）全量题 id 快照；p.id 自带 "<lang>/<slug>/<prob>" 前缀
PINNED_TOP_TIER = {
    4: {
        "python/20_numpy_basics/03_stats_summary",
        "python/21_datetime_ts/03_group_by_month",
        "python/22_hr_model/03_confusion_matrix",
        "python/22_statsmodels/03_significance",
        "python/23_sklearn_advanced/02_feature_importance",
        "python/23_sklearn_advanced/03_pipeline",
        "python/24_real_world_data/04_dept_avg",
        "sql/12_people_analytics/04_never_submitted",
        "r/14_real_world_data/04_group_avg",
        "agent_dev/05_modular_config/07_coupling",
        "r/15_cfa/05_modification_indices",  # l1028-05 增补
        "r/14_sem_basics/05_sem_model_fit",  # l1028-05 增补
        "python/23_sklearn_advanced/04_grid_search",  # l1028-05 增补
        "agent_dev/07_data_security/05_prompt_injection_defense",  # l1028-05 增补
        "agent_dev/07_data_security/04_minimization_case",
        "agent_dev/08_read_code/02_find_bug_mutable",
        "agent_dev/11_real_tasks/05_decompose_feature",
        "agent_dev/11_real_tasks/06_emergency_rollback",
        "agent_dev/12_spec_iteration/05_iterative_refinement",
        "agent_dev/13_multi_round/05_full_iteration",
        "agent_dev/15_retry_review/b05",
        "agent_dev/16_scoring_rubric/e09",
        "agent_dev/17_prompt_deepening/05_grill_tree_round",
        "agent_dev/18_vertical_slice_tdd/05_dual_axis_review",
        "agent_dev/19_harness_and_verify/03_ablation_and_leak",
        "agent_dev/19_harness_and_verify/04_tight_repro_and_premise",
    },
    5: {
        "agent_dev/11_real_tasks/08_end_to_end",
        "agent_dev/19_harness_and_verify/05_verify_skill_design",
    },
}


def _hist_by_lang():
    out = {}
    for lang in LANGS:
        c = collections.Counter()
        for topic in load_language(lang):
            for p in topic.problems:
                c[p.difficulty] += 1
        out[lang] = {d: c[d] for d in range(1, 6)}
    return out


def test_逐语言难度直方_钉死():
    """形状桩：四课程 1-5 档题数逐格对账。任一档增删题即红。"""
    assert _hist_by_lang() == PINNED_HIST, "难度直方漂移：与第一批试学基线不符"


def test_题数合计403与直方自洽():
    """各难度档之和须与课程题库实载及总题量一致。"""
    per_lang = {lang: sum(h.values()) for lang, h in PINNED_HIST.items()}
    assert sum(per_lang.values()) == 403, per_lang
    live = {lang: sum(h.values()) for lang, h in _hist_by_lang().items()}
    assert live == per_lang, f"语言级题量漂移：{live} != {per_lang}"


def test_分布下限_每语言覆盖1到3档():
    """下限桩（任务书「钉分布下限桩」的字面落点）：
    1-3 档是四课程共同的地基层，任何一格掉到 0 就说明该语言的难度梯度塌了一截。
    4/5 档由完整直方与题号清单另行核对。"""
    hist = _hist_by_lang()
    hollow = [(lang, d) for lang in LANGS for d in (1, 2, 3) if hist[lang][d] == 0]
    assert hollow == [], f"基层难度档空洞：{hollow}"


def test_末档_ge4_题id名单_钉死():
    """末档空洞的正面桩：逐题核对 difficulty>=4 的名单。
    新增难题是好事，但必须显式动这个快照（连带 SRS ease 惩罚的可达面一起扩大）。"""
    live = {4: set(), 5: set()}
    for lang in LANGS:
        for topic in load_language(lang):
            for p in topic.problems:
                if p.difficulty >= 4:
                    live[p.difficulty].add(p.id)
    assert live[4] == PINNED_TOP_TIER[4], (
        f"4 档名单漂移 新增={sorted(live[4] - PINNED_TOP_TIER[4])} "
        f"消失={sorted(PINNED_TOP_TIER[4] - live[4])}"
    )
    assert live[5] == PINNED_TOP_TIER[5], (
        f"5 档名单漂移 新增={sorted(live[5] - PINNED_TOP_TIER[5])} "
        f"消失={sorted(PINNED_TOP_TIER[5] - live[5])}"
    )
