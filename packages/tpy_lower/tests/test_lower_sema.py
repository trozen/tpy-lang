"""Every declaration that is read says what the compiler answers about it, or it
is left out: for the whole library, and for every kind of parameter that a
program can declare. `asked` says what is compared, and `test_lower_compared`
that nothing else is recorded. A constructor that a class has without declaring
it is only looked for."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

import asked
import shapes
from compiled import CASES, compiled, program
from tpy_lower import declarations
from tpy_lower.declarations import func_ids
from tpy_lower.sema import all_classes, class_id, methods
from tpy_thir import ClassDecl, FuncId, Index, check


@dataclass(frozen=True)
class Compared:
    counts: Counter[str]
    different: dict[str, dict[str, tuple[object, object]]]
    left_out: Counter[str]


def compared(path: Path) -> Compared:
    with compiled(path) as modules:
        known = all_classes(modules)
        d = declarations(modules)
        p = program(d)
        index = Index(replace(p, classes=(*p.classes, ClassDecl(asked.OBJECT))))
        counts: Counter[str] = Counter()
        different: dict[str, dict[str, tuple[object, object]]] = {}
        assert check(p) == ()
        for f, fid in func_ids(modules):
            thir = index.functions.get(fid)
            if thir is None:
                counts["left out"] += 1
                continue
            found = asked.different(asked.asked(f), asked.told(thir, index))
            counts["different" if found else "equal"] += 1
            if found:
                different[str(thir.id)] = found
        for c in known:
            protocol = index.protocols.get(class_id(c))
            if protocol is not None:
                counts["protocol"] += 1
                found = asked.different(*asked.protocol_facts(c, protocol, index))
                if found:
                    different[str(protocol.id)] = found
            cls = index.classes.get(class_id(c))
            if cls is None:
                continue
            found = asked.different(*asked.class_facts(c, cls, index))
            made = FuncId(cls.id.module, cls.id.name, "__init__")
            if not any(m.info.name == "__init__" for m in methods(c)):
                has = made in index.functions
                if has != asked.has_default_constructor(c):
                    found["default constructor"] = not has, has
            counts["different class" if found else "equal class"] += 1
            if found:
                different[str(cls.id)] = found
        whys = Counter(str(e) for i, e in d.left_out.items() if i.module == "__main__")
        return Compared(counts, different, whys)


def test_the_library_says_what_the_compiler_answers() -> None:
    found = compared(CASES / "harness" / "stdlib_render" / "src" / "main.py")
    assert found.different == {}
    assert found.counts["equal"] > 2000 and found.counts["equal class"] > 60
    assert found.counts["protocol"] > 30


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Compared:
    path = tmp_path_factory.mktemp("shapes") / "main.py"
    path.write_text(shapes.source())
    return compared(path)


def test_every_kind_of_parameter_says_what_the_compiler_answers(generated: Compared) -> None:
    assert generated.different == {}


def test_what_has_no_words_is_left_out(generated: Compared) -> None:
    whys = {w.removesuffix(" is not supported yet"): n for w, n in generated.left_out.items()}
    assert whys == {
        "a readonly parameter that wants elements handed over": 59,
        "a parameter that is lent SpanIter[T], a value that is never copied": 49,
        "readonly over a value that is handed over": 57,
        "a protocol whose type argument is Own[T]": 48,
        "a class whose type argument is Own[T]": 38,
        "a protocol whose method has readonly[T]": 12}
