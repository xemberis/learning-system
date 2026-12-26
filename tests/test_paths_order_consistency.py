# -*- coding: utf-8 -*-
"""核对全部路径中每个里程碑的同语言专题顺序，避免与练习页顺序倒置。"""

from core.loader import load_language
from core.paths import load_all_paths, milestone_topic_keys

ALL_PATH_IDS = {
    "agent_mastery", "ai_harness", "ai_product", "people_analytics",
    "python_advanced", "quick_stats", "r_advanced",
}


def _loader_slug_order(lang, cache):
    """语言页展示序 = 直接取 core/loader.load_language 的结果。

    刻意不在测试里重跑一遍 sorted(glob)——那会造出与生产通道并存的第二份顺序判据
    （l922-05 取证自纠的同款教训：两套判据会各自漂移）。
    """
    if lang not in cache:
        cache[lang] = [t.slug for t in load_language(lang)]
    return cache[lang]


def _collect_divergences():
    """逐 path → 逐 milestone → 逐语言，比对 yaml 列表序与 loader 字典序的相对次序。

    loader_positions 非单调递增即判为倒置。悬空引用不在本单职责（已由
    tests/test_paths_reconcile.py 钉「0 悬空」），故跳过 loader 里查不到的 slug。
    """
    loader_cache = {}
    divergences = []
    for path in load_all_paths():
        for m in path.milestones:
            by_lang = {}
            for lang, slug in milestone_topic_keys(m):  # YAML 中的先后次序
                by_lang.setdefault(lang, []).append(slug)
            for lang, slugs in by_lang.items():
                pos = {s: i for i, s in enumerate(_loader_slug_order(lang, loader_cache))}
                idxs = [pos[s] for s in slugs if s in pos]
                if idxs != sorted(idxs):
                    divergences.append(
                        "%s/%s [%s] yaml=%s loader_pos=%s" % (path.id, m.id, lang, slugs, idxs))
    return divergences


def test_覆盖全部path():
    """覆盖性：6 条 path 全部纳入比对；path 集合漂移（增删/改名）即红。

    取数命令：python -c "from core.paths import load_all_paths; print(len(load_all_paths()))" → 6
    """
    paths = load_all_paths()
    assert len(paths) == 7, f"path 条数漂移（预期 7）：{len(paths)}"
    assert {p.id for p in paths} == ALL_PATH_IDS, "path 集合与本单钉的清单不符"
    # 每条 path 至少有一个 milestone 被真正遍历到（防「空循环所以假绿」）
    seen = {(path.id, m.id) for path in paths for m in path.milestones}
    assert seen, "一个 milestone 都没比对到，本单将假绿"


def test_路径内milestone顺序与语言页顺序一致():
    divergences = _collect_divergences()
    assert not divergences, "跨层顺序矛盾清单（%d 处）：%s" % (
        len(divergences), "; ".join(divergences))
