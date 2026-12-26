"""按题目和专题检索当前课程。搜索材料不包含答案、提交、反馈或草稿正文。"""
from dataclasses import dataclass
from unicodedata import normalize


@dataclass(frozen=True)
class CatalogItem:
    lang: str
    pid: str
    title: str
    topic: str
    slug: str
    status: str
    saved_at: str | None
    excerpt: str = ""
    is_open: bool = False
    available: bool = True


def _fold(value: str) -> str:
    return normalize("NFKC", value).casefold()


def _excerpt(statement: str, terms: list[str]) -> str:
    text = " ".join(statement.split())
    folded = _fold(text)
    pos = min((folded.index(term) for term in terms if term in folded), default=0)
    start = max(0, pos - 26)
    end = start + 92
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def catalog_results(courses, statuses, drafts, *, query="", state="all", local_only=False):
    """返回稳定的课程顺序，命中标题或题号优先。草稿按保存时间倒序。"""
    terms = list(dict.fromkeys(_fold(query).split()))
    matches = []
    seen = set()
    for lang, topics in courses.items():
        for topic in topics:
            for problem in topic.problems:
                key = (lang, problem.id)
                seen.add(key)
                status = statuses.get(key, "unseen")
                saved_at = drafts.get(key)
                if state == "draft":
                    if not saved_at:
                        continue
                elif state != "all" and state != status:
                    continue
                is_open = problem.judge_mode == "ai_open"
                if local_only and is_open:
                    continue
                rank, excerpt = 0, ""
                if terms:
                    title = _fold(f"{problem.id} {problem.title}")
                    if not all(term in title for term in terms):
                        rank = 1
                        tags = " ".join(str(tag) for tag in problem.tags)
                        fields = f"{title} {_fold(topic.title)} {_fold(tags)}"
                        if not all(term in fields for term in terms):
                            rank = 2
                            fields += " " + _fold(problem.statement)
                            if not all(term in fields for term in terms):
                                continue
                            excerpt = _excerpt(problem.statement, terms)
                item = CatalogItem(lang, problem.id, problem.title, topic.title, topic.slug,
                                   status, saved_at, excerpt, is_open)
                matches.append((rank, item))

    if state == "draft" and not local_only:
        for (lang, pid), saved_at in drafts.items():
            if (lang, pid) in seen or lang not in courses:
                continue
            if all(term in _fold(pid) for term in terms):
                matches.append((0, CatalogItem(lang, pid, pid, "", "", "missing", saved_at, available=False)))
    matches.sort(key=lambda pair: pair[0])
    if state == "draft":
        matches.sort(key=lambda pair: pair[1].saved_at, reverse=True)
    return [item for _, item in matches]
