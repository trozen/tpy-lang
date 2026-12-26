"""How the results of a function are written: a row for each answer."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import Enum
from typing import Any

from tpy_thir import FunctionDecl, Program, fail_text, quote
from tpy_thir import to_text as thir_text

from ..model.results import AnyPlace, BodyId, MirResult, Saves, Slot


def _body_id(b: BodyId) -> str:
    return b.part.value if b.number is None else f"#{b.number}.{b.part.value}"


def _slot(s: Slot) -> str:
    flags = [w for w, on in (("starts", s.starts), ("optional", s.optional),
                             ("static", s.static)) if on]
    return " ".join([_body_id(s.body), str(s.position), f"at #{s.at}", *flags])


def _saves(s: Saves) -> str:
    return (f"{_listed(f'(#{n}, {k.value})' for n, k in s.operands)}"
            f"{' in the body' if s.in_body else ''}")


def _number(n: int) -> str:
    return f"#{n}"


def _listed(parts: Iterable[str]) -> str:
    return f"[{', '.join(parts)}]"


def _word(e: Enum) -> str:
    return str(e.value)


# The tables of a `MirResult`, by name: how a key and how an answer is written.
TABLES: dict[str, tuple[Callable[[Any], str], Callable[[Any], str]]] = {
    "slots": (str, _slot),
    "fills": (_number, str),
    "means": (_number, lambda v: v if v is not None else "?"),
    "holds": (_number, _word),
    "drops": (lambda k: _number(k) if isinstance(k, int) else _body_id(k), _listed),
    "saves": (_number, _saves),
    "storage": (str, _word),
    "counter": (_number, _word),
    "moves": (_number, lambda v: "yes" if v else "no"),
    "fails": (_number, lambda fs: _listed(sorted(map(fail_text, fs)))),
}


def result_text(program: Program, fn: FunctionDecl, r: MirResult) -> list[str]:
    def path(p: AnyPlace) -> str:
        return thir_text(p, program, fn)

    def at(line: int | None) -> str:
        return f" line {line}" if line is not None else ""

    s, e = r.summary, r.summary.effects
    no_line = e.writes - {(p, change) for p, change, _ in s.lines}
    out = sorted([*(f"{change.value} {path(p)}" for p, change in no_line),
                  *(f"{change.value} {path(p)}{at(line)}" for p, change, line in s.lines)])
    out += ["anything"] if not e.known else []
    out += sorted(f"reads {path(p)}" for p in e.reads)
    out += sorted(f"keeps {path(a)} <- {path(b)}" for a, b in e.keeps)
    out += sorted(f"result_from {path(p)}" for p in e.result_from)
    out += ["output"] if e.output else []
    out += sorted(f"runs {who} {method}" for who, method in s.runs)
    out += sorted(f"fails {fail_text(f)}" for f in e.fails)
    out += sorted(f"walks {path(w.walked)} changes {path(w.changed)}{at(w.line)}"
                  for w in s.while_walking)
    for name, (key, answer) in TABLES.items():
        out += [f"{name}[{key(k)}] = {answer(v)}" for k, v in getattr(r, name).items()]
    out += [f"leading {_listed(map(_number, r.leading))}"] if r.leading is not None else []
    out += [f"warning line {w.line} {quote(w.text)}" for w in r.warnings]
    return [f"result {thir_text(fn.id, program)}", *(f"  {line}" for line in out)]
