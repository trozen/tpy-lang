"""A branch no feasible path takes changes no MIR result: each body compiled
with and without one (contradictory `is None` / `is not None` tests on an
Optional parameter) has the same verdict, summary, warnings and line facts
on its live lines, and its dead lines state no fact."""

import itertools
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields

import pytest

from ..compilation_context import activate_compiler
from ..thir.testutil import _compile, _entry
from .call_contract import MIRSummaryState
from .collect import MIRBodyVerdict, MIRLineFacts, enumerate_bodies, line_facts
from .testutil import dump_compiled_mir

# Lines tagged `# guard` are the contradictory tests, live code of their own;
# lines tagged `# dead` are the branch no feasible path takes. Without both,
# the source is the body's dead-branch-free twin. A slot only dead code
# names counts nowhere (`MIRPresence.feasible_slots`); the dead lines name
# no record member the live ones do not, since lowering registers a record
# layout for dead code too (and a borrow the storage certificate demands
# there is BUGS.md#mir-storage-borrow-demand-at-dead-point).
TEMPLATE = '''\
from typing import Optional
from tpy import Own, StrView, int32

LIMIT = 3


class Tok:
    s: StrView
    n: int32
    k: int32

    def __init__(self, s: StrView, n: int32) -> None:
        self.s = s
        self.n = n
        self.k = 0


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Node:
    link: "Link"
    k: int32

    def __init__(self, link: "Link", k: int32) -> None:
        self.link = link
        self.k = k


class Link:
    node: Node

    def __init__(self, node: Node) -> None:
        self.node = node


def sink(b: Own[Box]) -> int32:
    return b.n


def ident(t: Tok) -> Tok:
    return t


def set_v(t: Tok, v: StrView) -> None:
    t.s = v


def raising(opt: Optional[int32]) -> int32:
    n = 7
    if opt is None:  # guard
        if opt is not None:  # guard
            print(LIMIT)  # dead
    return n


def printing(opt: Optional[int32]) -> int32:
    n = 7
    print(n)
    if opt is None:  # guard
        if opt is not None:  # guard
            n = 8  # dead
    return n


def field_write(t: Tok, opt: Optional[int32]) -> int32:
    t.n = 1
    if opt is None:  # guard
        if opt is not None:  # guard
            t.k = 2  # dead
    return t.n


def stored(t: Tok, x: str, opt: Optional[int32]) -> int32:
    buf = x + "!"
    if opt is None:  # guard
        if opt is not None:  # guard
            t.s = buf  # dead
    return len(buf) + len(t.s)


def escaping(t: Tok, x: str, opt: Optional[int32]) -> int32:
    buf = x + "!"
    t.s = buf  # live escape
    if opt is None:  # guard
        if opt is not None:  # guard
            t.s = "dead"  # dead
    return len(buf)


def renamed(opt: Optional[int32]) -> int32:
    b = Box(1)
    if opt is None:  # guard
        if opt is not None:  # guard
            b = Box(2)  # dead
    return b.n


def dead_optional(opt: Optional[int32]) -> int32:
    if opt is None:  # guard
        if opt is not None:  # guard
            xs: Optional[Node] = None  # dead
            return 1 if xs is None else 2  # dead
    return 0


def dead_backing(opt: Optional[int32]) -> int32:
    if opt is None:  # guard
        if opt is not None:  # guard
            return Box(2).n  # dead
    return Box(1).n


def dead_name(x: str, opt: Optional[int32]) -> int32:
    if opt is None:  # guard
        if opt is not None:  # guard
            invisible: StrView = x  # dead
            return len(invisible)  # dead
    return 17


def handed(opt: Optional[int32]) -> int32:
    b = Box(1)
    if opt is None:  # guard
        if opt is not None:  # guard
            return sink(b)  # dead
    return b.n


def recursive(a: Node, opt: Optional[int32]) -> int32:
    if opt is None:  # guard
        if opt is not None:  # guard
            return a.link.node.k  # dead
    return 0


def looped(xs: list[int32], opt: Optional[int32]) -> int32:
    total = 0
    for x in xs:
        s = str(x)
        if opt is None:  # guard
            if opt is not None:  # guard
                break  # dead
        total += len(s)
    return total


def dead_alias(a: Tok, x: str, c: bool, opt: Optional[int32]) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h = ident(Tok(x, 1))
        set_v(a, h2.s)
        set_v(h, buf)
        if opt is None:  # guard
            if opt is not None:  # guard
                h2 = h  # dead


def summary_alias(a: Tok, x: str, c: bool, opt: Optional[int32]) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x, 1))
        set_v(a, h2.s)
        set_v(h, buf)
        if opt is None:  # guard
            if opt is not None:  # guard
                h2 = a  # dead
'''

# Each body's summary as its twin publishes it, so two equal results are
# never two refusals: an opaque one by the reason its live code gives.
EXPECTED = {
    "raising": None,
    "printing": None,
    "field_write": None,
    "stored": None,
    "escaping": "summary stores a loan of the body's storage",
    "renamed": None,
    "dead_optional": None,
    "dead_backing": None,
    "dead_name": None,
    "handed": None,
    "recursive": "summary record: member definition: member definition: cyclic record definition",
    "looped": None,
    # A loop temporary only a dead alias would keep reachable is no summary slot.
    "dead_alias": None,
    # One a live alias keeps reachable is, with or without a dead alias.
    "summary_alias": "summary stores a loan of the body's storage",
}
BODIES = tuple(EXPECTED)

_DEAD = "dead"


def _twin_lines() -> dict[int, int | str | None]:
    """Each line of the dead-branch source by the twin's line it is, `dead`
    for a line of the dead branch, None for a guard."""
    found: dict[int, int | str | None] = {}
    twin = 0
    for number, text in enumerate(TEMPLATE.splitlines(), 1):
        if text.endswith("# guard"):
            found[number] = None
        elif text.endswith("# dead"):
            found[number] = _DEAD
        else:
            twin += 1
            found[number] = twin
    return found


@dataclass(frozen=True)
class _Results:
    verdicts: dict[str, MIRBodyVerdict]
    facts: dict[str, MIRLineFacts | None]
    warnings: set[tuple[int, str]]
    # The `--dump-mir` text, through the call the CLI makes.
    dump: str


def _results(source: str) -> _Results:
    compiler, modules = _compile(source)
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    with compiler.mir_analysis([(entry, ctx)]) as mir:
        verdicts = {v.name: v for v in enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name, mir.definitions,
                                                         compiler.thir_reject_by_node, mir.workspace)}
        with activate_compiler(compiler):
            facts = {name: line_facts(v) for name, v in verdicts.items()}
    warnings = {(d.loc.line, d.message) for _, d in compiler.report_mir_warnings([(entry, ctx)], strict=True)}
    return _Results(verdicts, facts, warnings, dump_compiled_mir(compiler, entry, ctx))


@pytest.fixture(scope="module")
def twin() -> _Results:
    return _results("\n".join(line for line in TEMPLATE.splitlines()
                              if not line.endswith(("# guard", "# dead"))) + "\n")


@pytest.fixture(scope="module")
def dead() -> _Results:
    return _results(TEMPLATE)


def _summary(verdict: MIRBodyVerdict) -> object:
    """The summary's state and every published fact but the callee, whose
    identity carries its declaration's source position."""
    summary = verdict.summary
    if summary is None:
        return None
    published = summary.summary
    return (summary.state, summary.reason, None if published is None else
            {f.name: getattr(published, f.name) for f in fields(published) if f.name != "callee"})


def _relined(facts: MIRLineFacts, lines: dict[int, int | str | None]) -> dict[str, object]:
    """The line facts keyed by the twin's lines (a dead line keeps its tag),
    the block each fact lies in dropped: the dead branch splits the body
    into more blocks. A guard line's facts are the guard's own and left out."""
    def keyed(found: Mapping[tuple[int, str], tuple[object, ...]]) -> dict[tuple[int | str, str], list[str]]:
        out: dict[tuple[int | str, str], list[str]] = {}
        for (line, name), values in found.items():
            if lines[line] is not None:
                out[(lines[line], name)] = sorted(repr(_unblocked(v)) for v in values)
        return out
    return {
        "lines": sorted(str(lines[line]) for line in facts.lines if lines[line] is not None),
        "writes": keyed(facts.writes),
        "events": keyed(facts.events),
        "borrows": keyed(facts.borrows),
        "holders": sorted(facts.holders),
        "names": {name: dict(selectors) for name, selectors in facts.names.items()},
        "gaps": (facts.borrows_gap, facts.events_gap),
    }


def _unblocked(value: object) -> object:
    if hasattr(value, "block") and hasattr(value, "__dataclass_fields__"):
        # A set's repr follows its insertion order: sorted, two equal sets print alike.
        return {f.name: sorted(map(repr, v)) if isinstance(v := getattr(value, f.name), frozenset) else v
                for f in fields(value) if f.name != "block"}
    return value


@pytest.mark.parametrize("name", BODIES)
def test_a_dead_branch_keeps_the_verdict(twin: _Results, dead: _Results, name: str) -> None:
    assert dead.verdicts[name].describe() == twin.verdicts[name].describe()


@pytest.mark.parametrize("name", BODIES)
def test_a_dead_branch_keeps_the_summary(twin: _Results, dead: _Results, name: str) -> None:
    summary = twin.verdicts[name].summary
    assert summary is not None
    if EXPECTED[name] is None:
        assert summary.state is MIRSummaryState.KNOWN, (name, summary.reason)
    else:
        assert (summary.state, summary.reason) == (MIRSummaryState.OPAQUE, EXPECTED[name])
    assert _summary(dead.verdicts[name]) == _summary(twin.verdicts[name])


@pytest.mark.parametrize("name", BODIES)
def test_a_dead_branch_keeps_the_line_facts_and_states_none(twin: _Results, dead: _Results, name: str) -> None:
    lines = _twin_lines()
    twin_lines = {line: line for line in range(1, len(TEMPLATE.splitlines()) + 1)}
    found, expected = dead.facts[name], twin.facts[name]
    assert (found is None) == (expected is None)
    if found is not None:
        assert _relined(found, lines) == _relined(expected, twin_lines)


def test_a_dead_branch_keeps_the_warnings(twin: _Results, dead: _Results) -> None:
    lines = _twin_lines()
    # The live store escape warns in both, so the sets compare something.
    (escape,) = [lines[n] for n, text in enumerate(TEMPLATE.splitlines(), 1) if text.endswith("# live escape")]
    assert any(line == escape and "'buf' is freed when 'escaping' returns" in message
               for line, message in twin.warnings), twin.warnings

    def relined(match: re.Match) -> str:
        return f"line {lines[int(match.group(1))]}"
    assert {(lines[line], re.sub(r"line (\d+)", relined, message)) for line, message in dead.warnings} == twin.warnings


def _summary_slots(results: _Results, name: str, lines: dict[int, int | str | None]) -> list[tuple[str, str, object]]:
    """A body's summary slots by kind, type and the twin's line of the
    expression the slot is: a dead branch may renumber the slots."""
    dependencies = results.verdicts[name].analyses.dependencies
    slots = {s.id: s for s in results.verdicts[name].function.slots}
    return sorted((slots[sid].kind.name, str(slots[sid].type), lines[slots[sid].span.line])
                  for sid in dependencies.summary_slots)


@pytest.mark.parametrize("name, slots", [("dead_alias", 0), ("summary_alias", 1)])
def test_a_dead_branch_keeps_the_summary_slots(twin: _Results, dead: _Results, name: str, slots: int) -> None:
    twin_lines = {line: line for line in range(1, len(TEMPLATE.splitlines()) + 1)}
    found = _summary_slots(dead, name, _twin_lines())
    assert len(found) == slots
    assert found == _summary_slots(twin, name, twin_lines)


def test_the_bodies_reach_what_the_dead_branches_hold(twin: _Results) -> None:
    # Each live twin lowers and is analyzed, so an equal result is a comparison, not two refusals.
    for name in BODIES:
        verdict = twin.verdicts[name]
        assert verdict.function is not None and verdict.analyses is not None, (name, verdict.describe())


def test_the_published_raise_follows_feasible_code(dead: _Results) -> None:
    # The verdict and the dump publish `MIRPresence.may_raise`; the body keeps the structural flag.
    raising, printing = dead.verdicts["raising"], dead.verdicts["printing"]
    assert raising.function.exceptional_exits is True and raising.exceptional_exits is False
    assert printing.exceptional_exits is True
    def header(name: str) -> list[str]:
        """The lines of the body's dump before its first slot line."""
        (section,) = [part for part in dead.dump.split("\nfn ") if re.match(rf"\S+::{name}@", part)]
        return list(itertools.takewhile(lambda line: not line.startswith("  %"), section.splitlines()))
    assert "exceptional exits" not in header("raising")
    assert "exceptional exits" in header("printing")
