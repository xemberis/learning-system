# -*- coding: utf-8 -*-
"""核对题库专题最小题量、题量分布和学习路径练习密度。"""
import collections

from core.loader import find_problem, load_language
from core.paths import load_all_paths

from ui.components import ALL_LANGS  # R-04（361f 遗留2）：语言轴单一来源
LANGS = tuple(ALL_LANGS)

# 保留原薄目录补题后仍在本机的两项快照。
P0_SNAPSHOT = {
    "python/20_numpy_basics": [2, 2, 3, 3, 4],
    "python/21_datetime_ts": [2, 2, 3, 3, 4],
}

MIN_QUESTIONS_PER_TOPIC = 2

# 专题至少有两道题，非薄专题的比例保留 74% 底线。
NON_THIN_RATIO_FLOOR = 0.74

# 旧专题路径和新精选路径均以每小时至少 1.6 道练习为底线。
MILESTONE_Q_PER_HOUR_FLOOR = 1.6


def _difficulty_by_topic():
    """{lang/slug: [difficulty 升序]}，全部从 core.loader 实取。"""
    return {
        f"{lang}/{topic.slug}": sorted(p.difficulty for p in topic.problems)
        for lang in LANGS
        for topic in load_language(lang)
    }


def _modal_count(sizes):
    """题数众数；并列时取**较小**者（薄集合随之变小，判据偏保守不误伤）。"""
    hist = collections.Counter(sizes)
    top = max(hist.values())
    return min(size for size, n in hist.items() if n == top)


def _below_floor(counts, floor=MIN_QUESTIONS_PER_TOPIC):
    """返回题数低于 floor 的目录名（纯函数，供合成自检复用）。"""
    return sorted(name for name, qs in counts.items() if len(qs) < floor)


def _non_thin_ratio_ok(counts, floor=NON_THIN_RATIO_FLOOR):
    """(是否达标, 非薄数, 总数, 众数)；薄 = 题数 < 全仓众数。"""
    if not counts:
        return True, 0, 0, 0
    sizes = [len(qs) for qs in counts.values()]
    mode = _modal_count(sizes)
    non_thin = sum(1 for n in sizes if n >= mode)
    return non_thin >= floor * len(sizes), non_thin, len(sizes), mode


def _milestone_densities(counts):
    """[(题/小时, 'path:milestone')]，分子取磁盘题数、分母取 paths yaml 的 estimated_hours。"""
    sizes = {name: len(qs) for name, qs in counts.items()}
    out = []
    for path in load_all_paths():
        for ms in path.milestones:
            if not ms.estimated_hours:
                continue
            whole_topics = set(ms.topics)
            selected = {
                pid for pid in ms.problem_ids
                if pid.rsplit("/", 1)[0] not in whole_topics
                and find_problem(pid.split("/", 1)[0], pid)[1] is not None
            }
            questions = sum(sizes.get(topic, 0) for topic in whole_topics) + len(selected)
            out.append((questions / ms.estimated_hours, f"{path.id}:{ms.id}"))
    return out


def test_保留专题难度与题量匹配快照():
    live = _difficulty_by_topic()
    assert {key: live.get(key) for key in P0_SNAPSHOT} == P0_SNAPSHOT


def test_topic级题量下限_全仓无单题目录():
    """topic 级下限桩（l922-07 遗留 2 点名的缺口）：任何目录至少 2 题。"""
    offenders = _below_floor(_difficulty_by_topic())
    assert offenders == [], f"以下 topic 题数低于 {MIN_QUESTIONS_PER_TOPIC}：{offenders}"


def test_非薄topic占比_比例式下界():
    """失衡不得恶化：非薄（题数 >= 众数）目录占比 >= NON_THIN_RATIO_FLOOR。

    分子分母都绑磁盘实取，众数本身也算出来——补题只会更宽松，新造薄目录才会红。
    """
    live = _difficulty_by_topic()
    ok, non_thin, total, mode = _non_thin_ratio_ok(live)
    assert ok, (
        f"薄 topic 失衡恶化：非薄 {non_thin}/{total} = {non_thin / total:.1%} "
        f"低于下界 {NON_THIN_RATIO_FLOOR:.0%}（全仓题数众数 {mode}）"
    )


def test_里程碑题时密度_下限绑磁盘():
    """里程碑层面「题/标称小时」>= MILESTONE_Q_PER_HOUR_FLOOR（现值最稀 1.667）。"""
    densities = _milestone_densities(_difficulty_by_topic())
    assert densities, "paths 未取到任何里程碑（口径失效，非真绿）"
    worst = min(densities)
    assert worst[0] >= MILESTONE_Q_PER_HOUR_FLOOR, (
        f"里程碑 {worst[1]} 题时密度降到 {worst[0]:.2f}，低于下限 "
        f"{MILESTONE_Q_PER_HOUR_FLOOR}"
    )


def test_哨兵有牙_合成劣化必红而补齐不红():
    """自证三条下限不是永绿：喂合成 counts，劣化必须被拒、补齐必须放过。"""
    base = _difficulty_by_topic()
    mode = _modal_count([len(qs) for qs in base.values()])

    # ① 新增一个单题目录 → 下限桩必须抓到
    one = dict(base, **{"python/99_synthetic_single": [1]})
    assert _below_floor(one) == ["python/99_synthetic_single"]
    assert _below_floor(base) == []

    # ② 把原本非薄的目录削成 2 题、削到越过比例底线 → 比例桩必须红（劣化方向）
    worsened = dict(base)
    cut = 0
    for name, qs in sorted(base.items()):
        if len(qs) >= mode:
            worsened[name] = [2, 2]
            cut += 1
            if not _non_thin_ratio_ok(worsened)[0]:
                break
    assert cut >= 3, "基线需留出至少两个专题的余量"
    assert _non_thin_ratio_ok(base)[0] is True
    assert _non_thin_ratio_ok(worsened)[0] is False, "比例下界无牙：削到越线仍判绿"

    # ③ 原薄目录补齐到众数 → 两条判据都必须放过（好改动不该红）
    filled = dict(base)
    for name in P0_SNAPSHOT:
        filled[name] = [2, 2, 3, 3, mode] if len(base[name]) < mode else base[name]
    assert _below_floor(filled) == []
    assert _non_thin_ratio_ok(filled)[0] is True
    assert min(_milestone_densities(filled))[0] > MILESTONE_Q_PER_HOUR_FLOOR, (
        "补齐后各学习路径的练习密度仍应高于下限"
    )
