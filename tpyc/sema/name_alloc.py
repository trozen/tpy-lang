"""The one minter of compiler-introduced names in a compiled module.

A macro's generated names (`ast.fresh_tmp` handles), a call macro's
emitted helpers and a builder's temporaries are spelled when minted, under
the `__tpy_` prefix the compiler reserves (`__tpy_m_<hint>`, suffixed
`_2`, `_3`, ... among the module's other generated names). A generated
name steps around one the source spells under `__tpy_m_` (`avoid_written`);
the rest of the prefix is not checked. A name installed
from a handle is a `Tok`: only a `Tok` is ever accepted as a compiler-made
name, a plain string that reads the same being the program's own text.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, fields, replace
from typing import Any, Callable, Iterable, Iterator, NoReturn

from ..identity_map import Shared
from ..macro_api import Binder, Helper, MacroError
from ..macro_state import MACRO_RUNNING
from ..parse.nodes import SourceLocation, lexical_fields

PREFIX = "__tpy_m_"


def _refuse(*_a: Any) -> Any:
    # The macro API's error, reported at the macro's call.
    raise MacroError(
        "a generated name (ast.fresh_tmp) used as text; put it in a name "
        "position (ast.name, a binder, names= of a quote)")


class Tok(Shared, str):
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


@dataclass(frozen=True)
class _Held:
    """Of a variable that holds an argument: whether at the type the macro
    asks of the parameter."""
    checked: bool


class NameAllocator:
    def __init__(self) -> None:
        self._reserved: set[str] = set()
        self._tried: dict[str, int] = {}
        # A handle's name in this module: one per handle, so a macro that
        # keeps a handle across runs (a class macro's deferred callback)
        # names the same binding.
        self._handles: dict[Binder, Tok] = {}
        # Per token made, what a diagnostic says of it: its hint, the call
        # macros whose expansion it is a name of, and what is known of the
        # argument it holds, which the program wrote without a name.
        self._made: dict[str, tuple[str, tuple[str, ...], _Held | None]] = {}
        # Whether a macro output reached this module (a token minted or a
        # handle installed): else nothing of it is left to check.
        self.touched = False

    def avoid(self, names: Iterable[str]) -> None:
        """Names no spelling may take (members a class inherits)."""
        self._reserved.update(names)

    def avoid_written(self, lines: Iterable[str]) -> None:
        """Names of the source `lines` spelled as a generated one, which a
        generated name would otherwise meet in one scope."""
        for line in lines:
            if not line.isascii():
                # As Python reads an identifier.
                line = unicodedata.normalize("NFKC", line)
            if PREFIX in line:
                self.avoid(re.findall(PREFIX + r"\w*", line))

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
        # No name is given back, so the search goes on where it ended.
        while True:
            k = self._tried[stem] = self._tried.get(stem, 0) + 1
            yield stem if k == 1 else f"{stem}_{k}"

    def token(self, kind: str, hint: str,
              macros: tuple[str, ...] = ()) -> Tok:
        """A compiler-made name, spelled now, in the expansion of the call
        macros `macros`."""
        self.touched = True
        text = self.take(hint)
        self._made[text] = (hint, macros, None)
        return Tok(text, kind, hint, self)

    def mark_argument(self, text: str, checked: bool) -> None:
        """Token `text` is the variable a call macro's argument is held in;
        `checked`: at the type the macro asks of its parameter."""
        hint, macros, _ = self._made[text]
        self._made[text] = (hint, macros, _Held(checked))

    def _held(self, name: str | None) -> '_Held | None':
        made = self._made.get(name) if name is not None else None
        return made[2] if made is not None else None

    def holds_unchecked(self, name: str) -> bool:
        held = self._held(name)
        return held is not None and not held.checked

    def parameter_text(self, name: str) -> str | None:
        """The argument variable `name` holds, by the name its parameter has
        in the program's call; None where it has none there (one
        of a `*args`)."""
        held = self._held(name)
        return (f"argument '{self._made[name][0]}'"
                if held is not None and held.checked else None)

    def source_name(self, name: str | None) -> str | None:
        """The name a diagnostic may give the variable `name`: None where it
        holds a macro's argument, which the program wrote without one."""
        return None if self._held(name) is not None else name

    def shown(self, message: str, loc: SourceLocation | None
              ) -> tuple[str, SourceLocation | None]:
        """A diagnostic with each name the program does not have shown as
        the macro calls it, at a location that says which macro that is."""
        def hint(m: re.Match[str]) -> str:
            nonlocal loc
            text, macros, _ = self._made.get(m[0], (m[0], (), None))
            if macros and loc is not None and not loc.macros:
                loc = replace(loc, macros=macros)
            return text
        return re.sub(rf"\b{PREFIX}\w*", hint, message), loc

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
        raise e.compile_error(loc) from e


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
