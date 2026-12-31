"""Read ordinary R console vectors, preserving separate print calls."""

import re


_INDEX = re.compile(r"^\[([1-9][0-9]*)\][ \t]+")
_QUOTED = re.compile(r'"(?:[^"\\\r\n]|\\["\\abfnrtv])*"(?=[ \t]|$)')
_ESCAPES = {'"': '"', "\\": "\\", "a": "\a", "b": "\b", "f": "\f",
            "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


def _strings(text: str) -> list[str]:
    if '"' not in text:
        return text.split()
    tokens, pos = [], 0
    while pos < len(text):
        match = _QUOTED.match(text, pos)
        if match is None:
            raise ValueError("malformed or mixed quoted vector")
        tokens.append(re.sub(r"\\(.)", lambda m: _ESCAPES[m[1]], match[0][1:-1]))
        pos = match.end()
        while pos < len(text) and text[pos] in " \t":
            pos += 1
    return tokens


def display_vectors(lines: list[str], *, character: bool = False) -> list[list[str]]:
    """Each [1] or plain row starts a new vector. Only indexed rows can wrap."""
    rows = []
    indexed = quoted = False
    for raw in lines:
        line = raw.strip(" \t")
        index = _INDEX.match(line)
        body = line[index.end():] if index else line
        if index is None or index[1] == "1":
            rows.append([])
            quoted = body.startswith('"')
        elif not indexed or index[1] != str(len(rows[-1]) + 1):
            raise ValueError("unexpected R continuation index")
        if character and quoted != body.startswith('"'):
            raise ValueError("mixed quote style in a vector")
        tokens = _strings(body) if character else body.split()
        if not tokens:
            raise ValueError("empty vector row")
        rows[-1].extend(tokens)
        indexed = index is not None
    return rows


def display_scalar(line: str) -> str:
    """Unwrap a single printed string. Keep unindexed cat output literal."""
    line = line.strip(" \t")
    index = _INDEX.match(line)
    if not index:
        return line
    if index[1] != "1":
        raise ValueError("unexpected index on scalar")
    body = line[index.end():]
    if not body.startswith('"'):
        return body
    value, = _strings(body)
    return value
