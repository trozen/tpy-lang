"""The one minter of compiler-introduced names in a compiled module.

A macro's generated names (`ast.fresh_tmp` handles), a call macro's
emitted helpers and a builder's temporaries are spelled when minted, under
the `__tpy_` prefix the compiler reserves (`__tpy_m_<hint>`, suffixed
`_2`, `_3`, ... among the module's other generated names). A user name
spelled under the prefix is the user's error, not checked. A name installed
from a handle is a `Tok`: only a `Tok` is ever accepted as a compiler-made
name, a plain string that reads the same being the program's own text.
"""
from __future__ import annotations

import re
from dataclasses import fields
from typing import Any, Callable, Iterable, Iterator, NoReturn

from ..diagnostics import SemanticError
from ..macro_api import Binder, Helper, MacroError
from ..macro_state import MACRO_RUNNING
from ..parse.nodes import lexical_fields

PREFIX = "__tpy_m_"


def _refuse(*_a: Any) -> Any:
    # The macro API's error, reported at the macro's call.
    raise MacroError(
        "a generated name (ast.fresh_tmp) used as text; put it in a name "
        "position (ast.name, a binder, names= of a quote)")


class Tok(str):
    """A compiler-made name: a `str` reading as its spelling, told from
    program text by its type only."""
    __slots__ = ("kind", "hint", "owner")

    def __new__(cls, text: str, kind: str, hint: str,
                owner: Any = None) -> "Tok":
        self = super().__new__(cls, text)
        self.kind = kind
        self.hint = hint
        self.owner = owner
        return self

    def __str__(self) -> str:
        if MACRO_RUNNING.get():
            _refuse()
        return str.__str__(self)

    def __format__(self, spec: str) -> str:
        if MACRO_RUNNING.get():
            _refuse()
        return str.__format__(self, spec)

    def __add__(self, other: Any) -> Any:
        if MACRO_RUNNING.get():
            _refuse()
        return str.__add__(self, other)

    def __radd__(self, other: Any) -> Any:
        if MACRO_RUNNING.get():
            _refuse()
        return other + str.__str__(self)

    def __mod__(self, other: Any) -> Any:
        if MACRO_RUNNING.get():
            _refuse()
        return str.__mod__(self, other)

    def __deepcopy__(self, memo: dict) -> "Tok":
        return self

    def __copy__(self) -> "Tok":
        return self

    def __reduce__(self) -> NoReturn:  # pragma: no cover - never pickled
        raise TypeError("Tok is not picklable")


def sanitize(hint: str) -> str:
    """An identifier part with no `__` anywhere and no leading or trailing
    `_` (C++ reserves `__`; a suffix `_2` must not make one)."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", hint)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "v"


class NameAllocator:
    def __init__(self) -> None:
        self._reserved: set[str] = set()
        # A handle's name in this module: one per handle, so a macro that
        # keeps a handle across runs (a class macro's deferred callback)
        # names the same binding.
        self._handles: dict[Binder, Tok] = {}
        # Whether a macro output reached this module (a token minted or a
        # handle installed): else nothing of it is left to check.
        self.touched = False

    def avoid(self, names: Iterable[str]) -> None:
        """Names no spelling may take (members a class inherits)."""
        self._reserved.update(names)

    def take(self, hint: str, candidates: Iterable[str] | None = None) -> str:
        """A spelling now, reserved: the first candidate no earlier mint
        or avoided name spells."""
        cands = candidates if candidates is not None else self._default(hint)
        for c in cands:
            if c not in self._reserved:
                self._reserved.add(c)
                return c
        raise AssertionError("candidate stream ended")

    def _default(self, hint: str) -> Iterator[str]:
        stem = PREFIX + sanitize(hint)
        yield stem
        k = 2
        while True:
            yield f"{stem}_{k}"
            k += 1

    def token(self, kind: str, hint: str) -> Tok:
        """A compiler-made name, spelled now."""
        self.touched = True
        return Tok(self.take(hint), kind, hint, self)

    def name_of(self, b: Binder) -> Tok | str:
        """This module's name for handle `b`: its class-macro spelling, or
        its token."""
        if b.final is not None and b.minter is self:
            return b.final
        got = self._handles.get(b)
        if got is None:
            got = self._handles[b] = self.token("b", b.hint)
        return got

    def install(self, root: Any, lexical: Callable[[Any], dict[str, str]]
                ) -> None:
        """Replace every handle in a declared lexical field under `root` by
        this module's name for it; a handle left anywhere else (a string, a
        member or other non-name field) is an error."""
        self.touched = True

        def fix(v: Any) -> Any:
            return self.name_of(v) if isinstance(v, Binder) else v
        rewrite_lexical(root, lexical, fix)
        left = find_left(root, (Binder, Helper))
        if left is not None:
            what = (left[0].hint if isinstance(left[0], Binder)
                    else left[0].name)
            raise MacroError(
                f"a generated name ({what!r}) used as text or in a "
                f"position that is not a name; put it in a name position "
                f"(ast.name, a binder, names= of a quote)")


def install_handles(alloc: NameAllocator, root: Any, loc: Any) -> None:
    """The handles a macro put under `root` named in the module, an error
    reported at the macro's application `loc`."""
    try:
        alloc.install(root, lexical_fields)
    except MacroError as e:
        raise SemanticError(str(e), e.loc or loc) from e


def rewrite_lexical(root: Any, lexical: Callable[[Any], dict[str, str]],
                    fix: Callable[[Any], Any]) -> None:
    """Write `fix(v)` for each value `v` held in a declared lexical field
    under `root` (inside its lists, a param pair's name, a label dict's
    keys); one walk, no other field touched."""
    stack = [root]
    seen: set[int] = set()

    def one(v: Any) -> Any:
        if isinstance(v, list):
            return [one(e) for e in v]
        if isinstance(v, tuple) and v and isinstance(v[0], (Tok, Binder)):
            return (fix(v[0]), *v[1:])
        if isinstance(v, dict):
            return {fix(k): e for k, e in v.items()}
        return fix(v)

    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple, set, frozenset)):
            stack.extend(x)
            continue
        if isinstance(x, dict):
            stack.extend(x.values())
            continue
        params = getattr(type(x), "__dataclass_params__", None)
        if params is None or id(x) in seen:
            continue
        seen.add(id(x))
        lex = lexical(x)
        for f in fields(x):
            v = getattr(x, f.name, None)
            if f.name in lex and not params.frozen:
                v = one(v)
                setattr(x, f.name, v)
            if not isinstance(v, str):
                stack.append(v)


def find_left(root: Any, kinds: tuple[type, ...], foreign: Any = None
              ) -> tuple[Any, Any] | None:
    """A value of one of `kinds` left anywhere under `root` (a macro wrote
    a generated name into text), or with `foreign` an allocator, a `Tok`
    outside a declared lexical field or one another allocator made; with
    the nearest located node holding it."""
    stack: list[tuple[Any, Any, bool]] = [(root, None, False)]
    seen: set[int] = set()
    while stack:
        x, owner, lex = stack.pop()
        if isinstance(x, kinds):
            return x, owner
        if foreign is not None and isinstance(x, Tok) \
                and (not lex or x.owner is not foreign):
            return x, owner
        if isinstance(x, (list, tuple, set, frozenset)):
            stack.extend((e, owner, lex) for e in x)
            continue
        if isinstance(x, dict):
            stack.extend((e, owner, lex) for e in x.keys())
            stack.extend((e, owner, lex) for e in x.values())
            continue
        if getattr(type(x), "__dataclass_fields__", None) is None \
                or id(x) in seen:
            continue
        seen.add(id(x))
        holder = x if getattr(x, "loc", None) is not None else owner
        names = lexical_fields(x)
        stack.extend((getattr(x, f.name, None), holder, f.name in names)
                     for f in fields(x))
    return None
