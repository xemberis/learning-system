"""Learning path system — loads path definitions and tracks milestone progress."""

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml
from core.loader import valid_content_component

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_PATHS_DIR = str(Path(__file__).resolve().parent.parent / "content" / "paths")
logger = logging.getLogger(__name__)


@dataclass
class Milestone:
    id: str
    title: str
    description: str
    topics: List[str]  # e.g. ["python/01_hello_and_vars", "python/02_conditionals"]
    estimated_hours: float
    graduation_project: Optional[str] = None
    prereqs: List[str] = field(default_factory=list)
    problem_ids: List[str] = field(default_factory=list)


@dataclass
class LearningPath:
    id: str
    title: str
    subtitle: str
    icon: str
    estimated_hours: float
    milestones: List[Milestone]
    optional_problem_ids: List[str] = field(default_factory=list)


_path_cache: dict = {}


def load_path(path_id: str) -> Optional[LearningPath]:
    """单个路径损坏时其余入口仍可用，文件修复后无需重启 Streamlit。"""
    if not valid_content_component(path_id):
        return None
    filepath = os.path.join(_PATHS_DIR, f"{path_id}.yaml")
    try:
        stat = os.stat(filepath)
    except OSError:
        _path_cache.pop(filepath, None)
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _path_cache.get(filepath)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = yaml.load(f, Loader=_YAML_LOADER)
        path = _parse_path(path_id, data)
    except OSError as exc:
        logger.warning("读取课程路径失败 %s: %s", path_id, exc)
        return None
    except (yaml.YAMLError, KeyError, ValueError, TypeError, RecursionError) as exc:
        logger.warning("跳过损坏的课程路径 %s: %s", path_id, exc)
        path = None
    _path_cache[filepath] = (stamp, path)
    return path


def _parse_path(path_id: str, data: dict) -> LearningPath:
    if not isinstance(data, dict) or not isinstance(data.get("title"), str):
        raise TypeError("路径标题缺失")
    if not isinstance(data.get("milestones"), list):
        raise TypeError("milestones 必须是列表")
    milestones = []
    ids = set()
    for i, m in enumerate(data.get("milestones", []), 1):
        if not isinstance(m, dict) or not isinstance(m.get("title"), str):
            raise ValueError(f"第 {i} 项缺少标题")
        mid = m.get("id", f"m{i}")
        if not valid_content_component(mid) or mid in ids:
            raise ValueError(f"第 {i} 项编号无效或重复")
        ids.add(mid)
        topics = m.get("topics", [])
        prereqs = m.get("prereqs", [])
        if not isinstance(topics, list) or any(
                not isinstance(topic, str) or topic.count("/") != 1
                or not all(valid_content_component(part) for part in topic.split("/")) for topic in topics):
            raise ValueError(f"第 {i} 项的专题格式无效")
        if not isinstance(prereqs, list) or not all(isinstance(p, str) for p in prereqs):
            raise ValueError(f"第 {i} 项的前置要求格式无效")
        milestones.append(Milestone(
            id=mid,
            title=m["title"],
            description=m.get("description", ""),
            topics=list(dict.fromkeys(topics)),
            estimated_hours=m.get("estimated_hours", 2),
            graduation_project=m.get("graduation_project"),
            prereqs=prereqs,
            problem_ids=_parse_problem_ids(m.get("problem_ids", [])),
        ))

    return LearningPath(
        id=path_id,
        title=data["title"],
        subtitle=data.get("subtitle", ""),
        icon=data.get("icon", ""),
        estimated_hours=data.get("estimated_hours", 0),
        milestones=milestones,
        optional_problem_ids=_parse_problem_ids(data.get("optional_problem_ids", [])),
    )


def _parse_problem_ids(value: object) -> List[str]:
    if not isinstance(value, list) or any(
            not isinstance(pid, str) or pid.count("/") != 2
            or not all(valid_content_component(part) for part in pid.split("/"))
            for pid in value):
        raise ValueError("题目必须使用完整题号（课程/专题/题名）")
    return list(dict.fromkeys(value))


def load_all_paths() -> List[LearningPath]:
    paths = []
    try:
        files = sorted(os.listdir(_PATHS_DIR))
    except OSError:
        return paths
    for fname in files:
        if fname.endswith(".yaml"):
            pid = fname[:-5]
            p = load_path(pid)
            if p:
                paths.append(p)
    return paths


def get_milestone_topics_flat(milestone: Milestone) -> List[tuple]:
    """Return list of (lang, topic_slug) tuples for a milestone's topics."""
    results = []
    for t in milestone.topics:
        parts = t.split("/", 1)
        if len(parts) == 2:
            results.append((parts[0], parts[1]))
    return results


def milestone_topic_keys(milestone: Milestone) -> List[tuple]:
    """Return the topics to load for both whole-topic and selected exercises."""
    selected = [tuple(pid.split("/", 2)[:2]) for pid in getattr(milestone, "problem_ids", ())]
    return list(dict.fromkeys(get_milestone_topics_flat(milestone) + selected))


def resolve_milestone_exercises(
    milestone: Milestone, topics: dict
) -> tuple[list[tuple[str, str]], list[str]]:
    """Return available exercises in path order, plus unavailable explicit IDs."""
    chosen = {
        key: None
        for topic in get_milestone_topics_flat(milestone)
        for key in topics.get(topic, ())
    }
    missing = []
    for pid in getattr(milestone, "problem_ids", ()):
        lang, slug, _ = pid.split("/", 2)
        key = (lang, pid)
        if key in topics.get((lang, slug), ()):
            chosen[key] = None
        else:
            missing.append(pid)
    return list(chosen), missing
