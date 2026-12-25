"""Things that differ in one place, to see that their texts do, too."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from random import Random
from struct import pack
from typing import Any

# The class and the field that hold a value: those of one field may stand for
# each other.
Holder = tuple[type, str]


@dataclass(frozen=True)
class Part:
    holder: Holder
    value: Any
    whole: Any
    put: Callable[[Any], Any]  # the whole, with another value here


def parts(whole: Any) -> Iterator[Part]:
    """Everything inside `whole`, however deep."""
    def inside(x: Any, put: Callable[[Any], Any], holder: Holder) -> Iterator[Part]:
        if is_dataclass(x) and not isinstance(x, type):
            for f in fields(x):
                here, v = (type(x), f.name), getattr(x, f.name)

                def with_field(new: Any, name: str = f.name) -> Any:
                    return put(replace(x, **{name: new}))

                yield Part(here, v, whole, with_field)
                yield from inside(v, with_field, here)
        elif isinstance(x, tuple):
            for k, e in enumerate(x):
                yield from inside(e, lambda new, k=k: put((*x[:k], new, *x[k + 1:])), holder)
        elif isinstance(x, frozenset):
            for e in sorted(x, key=written):
                yield from inside(e, lambda new, e=e: put(x - {e} | {new}), holder)
        elif isinstance(x, Mapping):
            for k, e in x.items():
                rest = {o: v for o, v in x.items() if o != k}
                yield Part((holder[0], f"a key of {holder[1]}"), k, whole,
                           lambda new, rest=rest, e=e: put({**rest, new: e}))
                yield Part((holder[0], f"an answer of {holder[1]}"), e, whole,
                           lambda new, k=k: put({**x, k: new}))
                yield from inside(e, lambda new, k=k: put({**x, k: new}), holder)

    yield from inside(whole, lambda new: new, (type(whole), ""))


def written(x: Any) -> str:
    """Every value in its own words, a set in the same order in every run."""
    if is_dataclass(x) and not isinstance(x, type):
        x = tuple(getattr(x, f.name) for f in fields(x))
    if isinstance(x, frozenset):
        return f"{{{sorted(map(written, x))}}}"
    if isinstance(x, tuple):
        return f"({', '.join(map(written, x))})"
    return hex(x) if isinstance(x, int) else str(x)


def same(a: Any, b: Any) -> bool:
    """Equal in what equality leaves out, too, as the number of a node."""
    if type(a) is not type(b):
        return False
    if is_dataclass(a):
        return a == b and all(same(getattr(a, f.name), getattr(b, f.name)) for f in fields(a))
    if isinstance(a, tuple):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, Mapping):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, float):
        return pack("<d", a) == pack("<d", b)
    return bool(a == b)


class Values:
    """What each field holds somewhere in `wholes`."""

    def __init__(self, wholes: Iterable[Any]) -> None:
        self.parts: dict[Holder, list[Part]] = {}
        for x in wholes:
            for p in parts(x):
                self.parts.setdefault(p.holder, []).append(p)

    def change(self, p: Part, r: Random) -> Any:
        """The whole of `p` with another value there; None: there is no other, or
        no such thing can be made."""
        others = self.parts.get(p.holder, [])
        for other in r.sample(others, min(8, len(others))):
            if not same(p.value, other.value):
                try:
                    changed = p.put(other.value)
                except ValueError:
                    continue
                if not same(p.whole, changed):
                    return changed
        return None


def same_text(some: Iterable[Part], values: Values, r: Random,
              text: Callable[[Any], str]) -> tuple[int, list[Part]]:
    """How many of the parts were changed, and those where the text did not
    change with them. One that cannot be written, a ValueError, does not count."""
    count, bad = 0, []
    for p in some:
        changed = values.change(p, r)
        if changed is None:
            continue
        try:
            after = text(changed)
        except ValueError:
            continue
        count += 1
        if after == text(p.whole):
            bad.append(p)
    return count, bad
