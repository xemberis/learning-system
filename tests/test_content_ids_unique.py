# -*- coding: utf-8 -*-
"""全量题号唯一性、路径前缀和跨语言专题名称冲突检查。"""
from collections import Counter

from core.loader import load_language

from ui.components import ALL_LANGS  # R-04（361f 遗留2）：语言轴单一来源
LANGS = tuple(ALL_LANGS)

# 已知跨语言 slug 冲突现状（l918-28 钉桩；修复后更新此清单）
KNOWN_CROSS_SLUG_CONFLICTS = []


def _all():
    for lang in LANGS:
        for topic in load_language(lang):
            yield lang, topic


def test_各语言内题目id唯一():
    for lang in LANGS:
        ids = [p.id for _, t in _all() if _ == lang for p in t.problems] if False else \
              [p.id for lang2, t in _all() for p in t.problems if lang2 == lang]
        dup = [k for k, v in Counter(ids).items() if v > 1]
        assert not dup, f"{lang} 内重复题目 id：{dup}"


def test_跨语言slug冲突匹配已知清单():
    slugs = Counter(t.slug for _, t in _all())
    conflicts = sorted(s for s, c in slugs.items() if c > 1)
    assert conflicts == sorted(KNOWN_CROSS_SLUG_CONFLICTS), f"跨语言 slug 冲突漂移：{conflicts}"


def test_题目id前缀与语言目录一致():
    for lang, t in _all():
        for p in t.problems:
            assert p.id.startswith(f"{lang}/{t.slug}/"), f"{p.id} 前缀与 {lang}/{t.slug} 不一致"
