"""首次诊断测试 — 5-8 道轻量题评估用户基础，推荐学习入口。

不依赖 AI（离线可用）。结果写入 meta 表。
"""
import hashlib
import json
from typing import Dict, List, Optional
from core.progress import ProgressDAO

DIAGNOSTIC_RESULT_KEY = "diagnostic_result"
DIAGNOSTIC_RECOMMENDATION_KEY = "diagnostic_recommendation"

DIAGNOSTIC_QUESTIONS = [
    {
        "id": "d1_python_read",
        "topic": ("python", "01_hello_and_vars", "变量和输出"),
        "explanation": "先把 3 存入 x，再计算 x + 2。y 保存的是计算结果 5，print(y) 输出这个数。",
        "question": "下面这段 Python 代码输出什么？\n```python\nx = 3\ny = x + 2\nprint(y)\n```",
        "options": ["3", "5", "x + 2", "报错"],
        "answer": 1,
        "skill": "python_basics",
    },
    {
        "id": "d2_loop",
        "topic": ("python", "03_loops", "循环"),
        "explanation": "range(3) 依次产生 0、1、2，每个值都让循环体运行一次，所以会打印 3 次。",
        "question": "这段代码打印几次 'hi'？\n```python\nfor i in range(3):\n    print('hi')\n```",
        "options": ["1 次", "2 次", "3 次", "4 次"],
        "answer": 2,
        "skill": "python_basics",
    },
    {
        "id": "d3_sql",
        "topic": ("sql", "01_select_where", "查询和筛选"),
        "explanation": "WHERE age > 18 只保留年龄大于 18 的行，刚好 18 岁的行会被排除。SELECT name 只返回名字。",
        "question": "SQL 中 `SELECT name FROM users WHERE age > 18` 的作用是？",
        "options": [
            "删除 18 岁以上的用户",
            "查询年龄大于 18 岁的用户名字",
            "插入一条新记录",
            "修改年龄字段",
        ],
        "answer": 1,
        "skill": "sql_basics",
    },
    {
        "id": "d4_dataframe",
        "topic": ("python", "09_pandas_basics", "pandas 入门"),
        "explanation": "DataFrame 按行和列组织数据，每一列可以有自己的数据类型，结构上最接近电子表格。",
        "question": "pandas 的 DataFrame 最像什么？",
        "options": ["一个数字", "一段文字", "一张 Excel 表格", "一张图片"],
        "answer": 2,
        "skill": "data_analysis",
    },
    {
        "id": "d5_function",
        "topic": ("python", "04_functions", "函数"),
        "explanation": "调用时 a 得到整数 2，b 得到整数 3，返回值是两数相加的 5。两个字符串相加才会拼接。",
        "question": "Python 函数 `def add(a, b): return a + b` 调用 `add(2, 3)` 返回？",
        "options": ["23", "5", "ab", "报错"],
        "answer": 1,
        "skill": "python_basics",
    },
    {
        "id": "d6_git",
        "topic": ("agent_dev", "01_git_basics", "Git 基础"),
        "explanation": "git commit 把已暂存的更改记录为本地提交。要同步到远程仓库还需要 git push。",
        "question": "`git commit` 的作用是？",
        "options": [
            "下载代码到本地",
            "把暂存区的内容提交到本地版本历史",
            "把代码推送到远程",
            "删除最近的修改",
        ],
        "answer": 1,
        "skill": "agent_basics",
    },
]

RECOMMENDATIONS = {
    "zero_base": {
        "path": "agent_mastery",
        "milestone": "a0",
        "message": "按本次 6 题表现推荐从「编程预备」起步，你也可以随时自由切换到任意路径。",
    },
    "has_python": {
        "path": "agent_mastery",
        "milestone": "a1",
        "message": "本次答对了 Python 基础题，推荐从「Agent 指挥主线」的 Git 与读代码起步，也可自由选择其他路径。",
    },
    "data_oriented": {
        "path": "people_analytics",
        "milestone": "m1",
        "message": "本次答对了 SQL 与数据分析基础题，推荐走「People Analytics」路径，也可自由切换。",
    },
    "all_good": {
        "path": "agent_mastery",
        "milestone": "a2",
        "message": "本次 6 题表现较稳，推荐从「读懂代码」起步 Agent 路径，也可以自由挑选更高阶专题。",
    },
}


def _quiz_version() -> str:
    """题意、选项或答案变更后不拿新题复原旧选项。"""
    source = [[q["id"], q["question"], q["options"], q["answer"], q["skill"]]
              for q in DIAGNOSTIC_QUESTIONS]
    return hashlib.sha256(json.dumps(source, ensure_ascii=False).encode("utf-8")).hexdigest()


def _valid_choice(q: Dict, choice) -> bool:
    return type(choice) is int and 0 <= choice < len(q["options"])


def evaluate_diagnostic(answers: Dict[str, int]) -> Dict:
    """评估诊断结果，返回推荐。answers: {question_id: selected_option_index}"""
    skills = {"python_basics": 0, "sql_basics": 0, "data_analysis": 0, "agent_basics": 0}
    total_correct = 0

    choices = {}
    for q in DIAGNOSTIC_QUESTIONS:
        user_answer = answers.get(q["id"])
        if not _valid_choice(q, user_answer):
            continue
        choices[q["id"]] = user_answer
        if user_answer == q["answer"]:
            total_correct += 1
            skills[q["skill"]] += 1

    if total_correct <= 1:
        rec_key = "zero_base"
    elif skills["python_basics"] >= 2 and total_correct >= 4:
        rec_key = "all_good"
    elif skills["data_analysis"] >= 1 and skills["sql_basics"] >= 1:
        rec_key = "data_oriented"
    elif skills["python_basics"] >= 2:
        rec_key = "has_python"
    else:
        rec_key = "zero_base"

    return {
        "total_correct": total_correct,
        "total_questions": len(DIAGNOSTIC_QUESTIONS),
        "skills": skills,
        "quiz_version": _quiz_version(),
        "choices": choices,
        "recommendation_key": rec_key,
        "recommendation": dict(RECOMMENDATIONS[rec_key]),
    }


def save_diagnostic_result(dao: ProgressDAO, result: Dict) -> None:
    """保存诊断结果到 meta 表。"""
    dao.set_meta_batch({
        DIAGNOSTIC_RESULT_KEY: json.dumps(result, ensure_ascii=False),
        DIAGNOSTIC_RECOMMENDATION_KEY: result["recommendation_key"],
    })


def get_diagnostic_result(dao: ProgressDAO) -> Optional[Dict]:
    """读取现有或迁移的总分。导航和说明只采用本地路径表，不使用导入的任意文本。"""
    return decode_diagnostic_result(dao.get_meta(DIAGNOSTIC_RESULT_KEY))


def decode_diagnostic_result(raw: Optional[str]) -> Optional[Dict]:
    """Return the summary and canonical recommendation supported by this version."""
    if not raw:
        return None
    try:
        result = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(result, dict):
        return None
    correct, total = result.get("total_correct"), result.get("total_questions")
    if type(correct) is not int or type(total) is not int or total <= 0 or not 0 <= correct <= total:
        return None
    key = result.get("recommendation_key")
    if not isinstance(key, str) or key not in RECOMMENDATIONS:
        legacy = result.get("recommendation")
        if not isinstance(legacy, dict):
            return None
        key = next((name for name, rec in RECOMMENDATIONS.items()
                    if rec["path"] == legacy.get("path") and rec["milestone"] == legacy.get("milestone")), None)
    if not key:
        return None
    return {**result, "recommendation_key": key, "recommendation": dict(RECOMMENDATIONS[key])}


def diagnostic_review(result: Dict) -> List[Dict]:
    """仅当本次题目、答案序号与总分可以相互核实时生成回顾。旧档仍显示总分和路径。"""
    choices = result.get("choices")
    if (not isinstance(choices, dict) or result.get("quiz_version") != _quiz_version()
            or result.get("total_questions") != len(DIAGNOSTIC_QUESTIONS)):
        return []
    rows = []
    for number, question in enumerate(DIAGNOSTIC_QUESTIONS, start=1):
        choice = choices.get(question["id"])
        if not _valid_choice(question, choice):
            return []
        rows.append({
            "number": number, "question": question,
            "selected": question["options"][choice],
            "correct": choice == question["answer"],
            "expected": question["options"][question["answer"]],
        })
    if sum(row["correct"] for row in rows) != result.get("total_correct"):
        return []
    return sorted(rows, key=lambda row: row["correct"])
