"""A piece of the compiler's own data as a tree for tpy-inspect to show, made
from the fields of its dataclasses, so that a new kind of node is shown at once."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Set
from dataclasses import MISSING, Field, fields, is_dataclass
from enum import Enum
from typing import Any

# A text, a flag, a list of values, or a node: {"kind", "number", "line", "text", "fields"}. Of
# these a node has only what applies to it. A field is [name, value], and
# [name, value, True] where it says nothing: it is empty, or what it is by default.
Tree = object

# Nodes inside each other. Writing the recording and drawing the page recurse, too, and
# have a stack that ends before that of the compiler does.
DEEPEST = 200
TOO_DEEP = "... (nested too deep to be shown here)"


def tree_of(item: object, numbered: tuple[type, ...], lines: Mapping[int, int],
            leaf: Callable[[object, object], str | None],
            text: Callable[[object], str | None]) -> Tree:
    """The tree of `item`, down to `DEEPEST`.

      `numbered`: the classes whose `number` is that of the node, not a field.
      `lines`: the source line of a node by its number. It is no field of `item`.
      `leaf`: how a value of the node given first is written, where that says all of it.
      `text`: a short form of a node, beside its fields.
    """
    depth = 0

    def node(x: Any) -> Tree:
        nonlocal depth
        if depth == DEEPEST:
            return TOO_DEEP
        out: dict[str, Tree] = {"kind": type(x).__name__}
        own = isinstance(x, numbered)
        if own and x.number is not None:
            out["number"] = x.number
            if x.number in lines:
                out["line"] = lines[x.number]
        short = text(x)
        if short is not None:
            out["text"] = short
        depth += 1
        out["fields"] = [field(x, f) for f in fields(x)
                         if not (own and f.name == "number") and getattr(x, f.name) is not lines]
        depth -= 1
        return out

    def field(owner: object, f: Field[Any]) -> list[Tree]:
        value = getattr(owner, f.name)
        shown = leaf(owner, value)
        if shown is not None:
            return [f.name, shown]
        return [f.name, tree(owner, value), *([True] if _says_nothing(f, value) else [])]

    def tree(owner: object, x: object) -> Tree:
        shown = leaf(owner, x)
        if shown is not None:
            return shown
        if isinstance(x, bool):
            return x
        if isinstance(x, Enum):
            return str(x.value)
        if isinstance(x, Mapping):
            return [[tree(owner, k), tree(owner, v)] for k, v in x.items()]
        if isinstance(x, Set):
            # It has no order of its own, and two compiles should give the same.
            return sorted((tree(owner, e) for e in x), key=repr)
        if isinstance(x, (tuple, list)):
            return [tree(owner, e) for e in x]
        return node(x) if is_dataclass(x) else str(x)

    return tree(None, item)


def _says_nothing(f: Field[Any], value: object) -> bool:
    if value is None or value is False or (
            isinstance(value, (tuple, list, Set, Mapping)) and not value):
        return True
    if f.default is not MISSING:
        return value == f.default
    return f.default_factory is not MISSING and value == f.default_factory()
