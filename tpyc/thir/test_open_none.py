"""Every None of a slot whose C++ type depends on a type parameter is built
by the one producer (`convert.trait_none`), and every None test on one is
`opt_has_value` (`THIRIsNone.trait_repr`, `THIRMatch.none_trait_repr`,
the chain match tiers' `open_none_test_pieces`): such a slot is an
optional at one instantiation and a pointer at another. A slot whose form varies with `T` takes
`none_of<Slot>()`, `Slot` the type the slot is declared with; a storage slot
(a field, an element, a yielded value) and an owned one are
`std::optional<storage_t<T>>` at every `T` and take `std::nullopt`, which
disengages them in place.

The fixture holds only generic code, so a null literal, an empty brace or a
`.has_value()` it emits anywhere but at the pinned storage sites is an open
slot's None or None test spelled around the producer. Each fixture
function's own renders are pinned inside its own definition, so a regression
in one is not hidden by a twin elsewhere."""

from __future__ import annotations

import collections
import contextlib
import re
from pathlib import Path
from unittest import mock

import pytest

import sys

from . import constants
from .lower import convert
from .nodes import THIRLiteral
from .testutil import _assert_byte_identical

_FIXTURE = '''
from typing import Iterator
from tpy import (int32, Own, ValueType, readonly, pure, auto_readonly,
                 error_return, ReturnException)


class Err(Exception, ReturnException):
    pass


def take[T](x: T | None = None) -> bool:
    return x is None


def ret_none[T](x: T) -> T | None:
    return None


def rebind[T](x: T) -> bool:
    y: T | None = None
    if y is None:
        y = x
    y = None
    return y is not None


def value_local[T: ValueType](x: T) -> bool:
    y: T | None = x
    y = None
    return y is None


def pass_none[T](x: T) -> bool:
    return take[T](None)  # arg


def pick[T](x: T, c: bool) -> T | None:
    return x if c else None


def elems[T](xs: list[T | None]) -> bool:
    xs.append(None)  # storage
    return xs[0] is None


def gen[T](x: T | None) -> Iterator[T | None]:
    if x is None:
        yield None  # storage


async def anone[T](x: T) -> T | None:
    return None


def vt_gen[T: ValueType](y: T, x: T | None = None) -> Iterator[bool]:
    yield x is None


async def vt_async[T: ValueType](y: T, x: T | None = None) -> bool:
    return x is None


def vt_ret[T: ValueType](x: T, c: bool) -> T | None:
    if c:
        return None
    return x


def vt_rebind[T: ValueType](y: T, x: T | None = None) -> bool:
    x = None
    return x is None


async def vt_pick[T: ValueType](x: T, c: bool) -> T | None:
    return x if c else None


def ro_fn[T](y: T, x: readonly[T | None] = None) -> bool:
    return x is None


def ro_kw[T](y: T, *, x: readonly[T] | None = None) -> bool:
    return x is None


@pure
def pure_fn[T](y: T, x: T | None = None) -> bool:
    return x is None


def ro_gen[T](y: T, x: readonly[T | None] = None) -> Iterator[bool]:
    yield x is None


def own_default[T](y: T, x: Own[T] | None = None) -> bool:  # storage
    return x is None


def own_rebind[T](x: Own[T] | None) -> bool:
    x = None  # storage
    return x is None


def own_match[T](y: T, x: Own[T] | None) -> int32:
    match x:
        case None:
            return 0
        case _:
            return 1


def own_pass[T](y: T) -> bool:
    return own_rebind[T](None)  # storage


@readonly
def ro_ret[T](x: T) -> T | None:
    return None


@readonly
def ro_ret_try[T](x: T) -> T | None:
    y: int32 = 0
    try:
        return None
    finally:
        y = 1


@error_return(Err)
def err_ret[T: ValueType](x: T) -> T | None:
    return None


def nested_ret[T](x: T) -> bool:
    def inner(c: bool) -> T | None:
        return None
    return inner(True) is None


def vt_yield_pick[T: ValueType](x: T, c: bool) -> Iterator[T | None]:
    yield x if c else None


@pure
def pure_gen[T](y: T, x: T | None) -> Iterator[bool]:
    yield x is None


@readonly
async def ro_coro[T](y: T, x: T | None) -> bool:
    return x is None


def pass_pure_gen[U](u: U) -> None:
    g = pure_gen(u, None)  # arg


async def pass_ro_coro[U](u: U) -> bool:
    return await ro_coro(u, None)  # arg


class VBox[T: ValueType]:
    def __init__(self) -> None:
        pass

    def vgen(self, x: T | None) -> Iterator[bool]:
        yield x is None

    async def vasync(self, x: T | None) -> bool:
        return x is None


def pass_vgen[U: ValueType](b: VBox[U]) -> None:
    g = b.vgen(None)  # arg


async def pass_vasync[U: ValueType](b: VBox[U]) -> bool:
    return await b.vasync(None)  # arg


class Holder[T]:
    v: T | None = None  # storage

    def __init__(self, w: T | None) -> None:
        self.w = w
        self.v = None  # storage

    def clear(self) -> None:
        self.v = None  # storage

    def empty(self, x: T | None = None) -> bool:
        return self.w is None and x is None

    def ro_empty(self, x: readonly[T | None] = None) -> bool:
        return x is None

    def kind(self) -> int32:
        match self.w:
            case None:
                return 0
            case _:
                return 1

    def pattern(self) -> bool:
        match self:
            case Holder(v=None):
                return True
            case _:
                return False

    def retest(self) -> bool:
        if self.v is not None:
            return self.v is None
        return True

    @auto_readonly
    def auto_get(self) -> T | None:
        return None

    @readonly
    def ro_take(self, x: T | None) -> Iterator[bool]:
        yield x is None


def pass_ro_take[U](h: Holder[U]) -> None:
    g = h.ro_take(None)  # arg


def pass_ro_arg[U](h: Holder[readonly[U]]) -> bool:
    return h.empty(None)  # arg


def pass_ro_fn[U](u: U) -> bool:
    return ro_fn(u, None)  # arg


def pass_ro_empty[U](h: Holder[U]) -> bool:
    return h.ro_empty(None)  # arg
'''

# A None or a None test spelled for one form only: the null literals, a
# brace-initialized empty optional or trait form at any type argument.
_RAW = re.compile(r"std::nullopt|nullptr|\.has_value\(\)|= \{\}"
                  r"|(?:std::optional|opt_val_or_c?ptr_t)<[^;]*?>\{\}")

_RUNTIME = Path(__file__).resolve().parents[2] / "runtime" / "cpp" / "include"

_TRAIT = "::tpy::opt_val_or_ptr_t<__tpy_tp_T>"
_STORE = "std::optional<::tpy::storage_t<__tpy_tp_T>>"

# Each fixture function's None and None-test renders, pinned inside the
# definitions whose head names it (a frame body's by its frame struct).
_PINS: dict[str, tuple[str, ...]] = {
    "take": ("return (!::tpy::opt_has_value(x));",),
    "ret_none": (f"return ::tpy::none_of<{_TRAIT}>();",),
    "rebind": (f"{_TRAIT} y = ::tpy::none_of<{_TRAIT}>();",
               "if ((!::tpy::opt_has_value(y))) {",
               f"y = ::tpy::none_of<{_TRAIT}>();",
               "return (::tpy::opt_has_value(y));"),
    "value_local": (f"y = ::tpy::none_of<{_TRAIT}>();",
                    "return (!::tpy::opt_has_value(y));"),
    "pass_none": (f"take<__tpy_tp_T>(::tpy::none_of<{_TRAIT}>())",),
    "pick": (f": (::tpy::none_of<{_TRAIT}>())",),
    # An element is storage: the literal.
    "elems": ("xs.push_back(std::nullopt);",
              "return (!::tpy::opt_has_value(::tpy::__getitem__(xs, 0)));"),
    # A yielded value is storage: the literal.
    "__gen_gen": ("if ((!::tpy::opt_has_value(x))) {",
                  "return std::nullopt;"),
    "__coro_anone": (f"{_TRAIT} __tpy_async_ret = ::tpy::none_of<{_TRAIT}>();",),
    "__gen_vt_gen": ("return (!::tpy::opt_has_value(x));",),
    "__coro_vt_async": (
        "bool __tpy_async_ret = (!::tpy::opt_has_value(x));",),
    # A value bound's sync result and rebound parameter are declared in the
    # trait form; its coroutine result in the storage form, a `?:` operand.
    "vt_ret": (f"return ::tpy::none_of<{_TRAIT}>();",),
    "vt_rebind": (f"x = ::tpy::none_of<{_TRAIT}>();",
                  "return (!::tpy::opt_has_value(x));"),
    "__coro_vt_pick": (f"{_STORE} __tpy_async_ret = ((c) ? (x) : "
                       f"(::tpy::none_of<{_STORE}>()));",),
    "ro_fn": ("return (!::tpy::opt_has_value(x));",),
    "ro_kw": ("return (!::tpy::opt_has_value(x));",),
    "pure_fn": ("return (!::tpy::opt_has_value(x));",),
    "__gen_ro_gen": ("return (!::tpy::opt_has_value(x));",),
    "own_default": ("return (!::tpy::opt_has_value(x));",),
    # An owned slot is storage at every `T`: the literal.
    "own_rebind": ("x = std::nullopt;",
                   "return (!::tpy::opt_has_value(x));"),
    "own_match": ("if (!::tpy::opt_has_value(__match_subject_1)) {",),
    # An owned argument's slot is storage at every `T`: the literal.
    "own_pass": ("own_rebind<__tpy_tp_T>(std::nullopt)",),
    "Holder": ("v(std::nullopt) {}",),
    "clear": ("this->v = std::nullopt;",),
    "empty": ("return ((!::tpy::opt_has_value(this->w)) && "
              "(!::tpy::opt_has_value(x)));",),
    "ro_empty": ("return (!::tpy::opt_has_value(x));",),
    "kind": ("if (!::tpy::opt_has_value(__match_subject_1)) {",),
    "pattern": ("if (!::tpy::opt_has_value(__match_subject_1.v)) {",),
    "retest": ("if ((::tpy::opt_has_value(this->v))) {",
               "return (!::tpy::opt_has_value(this->v));"),
}

# The storage slots' literal Nones: the pinned ones above, and the defaults
# the declarations spell -- the class-body field's (`default_to_cpp`) and an
# owned parameter's, storage at every `T`.
_DECL_DEFAULTS = (f"{_STORE} v = std::nullopt;", f"{_STORE} x = std::nullopt)")

_CTRAIT = "::tpy::opt_val_or_cptr_t<__tpy_tp_T>"


def _form(f: str) -> str:
    return f"::tpy::{f}<{{}}>"


# Every None built at a return, a yield or a rebind, checked
# against the declaration it lands in: (definition holding the None, the
# declaration's text, the None's text, the slot's form, the form's argument
# at the declaration, at the None; a None text that is a whole statement
# matches only a whole line, so a rebind is not found inside a declaration).
# Both texts spell the slot through the
# one form, so a None at another type than the declaration's -- another
# trait, the const twin, the storage form -- leaves one of them missing.
_STORE_F = "std::optional<::tpy::storage_t<{}>>"
_DECLARED: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("ret_none", "{} ret_none(", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("rebind", "{} y = ", "y = ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("value_local", "{} y = ::tpy::to_val_or_ptr", "y = ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("pick", "{} pick(", ": (::tpy::none_of<{}>())",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("__coro_anone", "Poll<{}> __coro_anone<__tpy_tp_T>::__poll__(",
     "{0} __tpy_async_ret = ::tpy::none_of<{0}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("vt_ret", "{} vt_ret(", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("vt_rebind", "vt_rebind(::tpy::param_val_or_ref_t<__tpy_tp_T> y, {} x",
     "x = ::tpy::none_of<{}>();", _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("__coro_vt_pick", "Poll<{}> __coro_vt_pick<__tpy_tp_T>::__poll__(",
     ": (::tpy::none_of<{}>())", _STORE_F, "__tpy_tp_T", "__tpy_tp_T"),
    # A `@readonly` free function's result is the const trait form.
    ("ro_ret", "{} ro_ret(", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_cptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("ro_ret_try", "{} ro_ret_try(",
     "{0} __tpy_ret_0 = ::tpy::none_of<{0}>();",
     _form("opt_val_or_cptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    # An `@error_return` result is built at its success payload.
    ("err_ret", "std::expected<{}, Err> err_ret(",
     "return ::tpy::none_of<{}>();", _STORE_F, "__tpy_tp_T", "__tpy_tp_T"),
    ("nested_ret", "-> {} {{", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    # A select arm yielded is built at the element slot.
    ("__gen_vt_yield_pick",
     "std::expected<{}, ::tpy::StopIteration> __gen_vt_yield_pick<__tpy_tp_T>::__next__()",
     ": (::tpy::none_of<{}>())", _STORE_F, "__tpy_tp_T", "__tpy_tp_T"),
    # The mutable and the const twin of an `@auto_readonly` getter, each
    # checked in its own definition (`_OVERLOADS`).
    ("auto_get", "{} auto_get();", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_ptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
    ("auto_get", "{} auto_get() const;", "return ::tpy::none_of<{}>();",
     _form("opt_val_or_cptr_t"), "__tpy_tp_T", "__tpy_tp_T"),
)

# A definition of an overloaded name each `_DECLARED` site of it must sit
# in alone, by the declaration text: the head of its own definition.
_OVERLOADS: dict[str, str] = {
    "{} auto_get();": "auto_get() {",
    "{} auto_get() const;": "auto_get() const {",
}

# Every None a call passes, at the callee's trait spelled at the template
# argument the call emits for the callee's `T`
# (BUGS.md#none-arg-instantiated-trait-param): (definition holding the call,
# where the definition spells that argument, the None's site, the argument,
# the trait -- the const one at a readonly parameter). A free callee's
# argument is the call's explicit one; a method's, the receiver's class
# argument without its readonly.
_PTR = "opt_val_or_ptr_t"
_CPTR = "opt_val_or_cptr_t"
_ARGS: tuple[tuple[str, str, str, str, str], ...] = (
    ("pass_none", "take<{}>(", "take<{}>(::tpy::none_of<{}>())", "__tpy_tp_T", _PTR),
    ("pass_pure_gen", "pure_gen<{}>(", "u, ::tpy::none_of<{}>()",
     "::tpy::unowned_t<__tpy_tp_U>", _PTR),
    ("__coro_pass_ro_coro", "std::optional<__coro_ro_coro<{}>> __sub_0;",
     "__sub_0.emplace(u, ::tpy::none_of<{}>());", "::tpy::unowned_t<__tpy_tp_U>",
     _PTR),
    ("pass_vgen", "pass_vgen(VBox<{}>& b)", "b.vgen(::tpy::none_of<{}>())",
     "__tpy_tp_U", _PTR),
    ("__coro_pass_vasync", "__coro_pass_vasync(VBox<{}>& b)",
     "__sub_0.emplace(b, ::tpy::none_of<{}>());", "__tpy_tp_U", _PTR),
    ("pass_ro_take", "pass_ro_take(Holder<{}>& h)",
     "h.ro_take(::tpy::none_of<{}>())", "__tpy_tp_U", _PTR),
    ("pass_ro_arg", "pass_ro_arg(Holder<::tpy::readonly_arg_t<{}>>& h)",
     "h.empty(::tpy::none_of<{}>())", "__tpy_tp_U", _PTR),
    # A readonly parameter's trait is the const one.
    ("pass_ro_fn", "ro_fn<{}>(", "ro_fn<{}>(u, ::tpy::none_of<{}>())",
     "::tpy::unowned_t<__tpy_tp_U>", _CPTR),
    ("pass_ro_empty", "pass_ro_empty(Holder<{}>& h)",
     "h.ro_empty(::tpy::none_of<{}>())", "__tpy_tp_U", _CPTR),
)


def _arg_site(site: str, targ: str, form: str) -> str:
    """An `_ARGS` site's text: the argument, then the None at the trait."""
    return site.format(*([targ] if site.count("{}") == 2 else [])
                       + [_form(form).format(targ)])


def _holders(fn) -> list:
    """The compiler modules holding `fn` under the producer's name."""
    return [m for m in list(sys.modules.values())
            if getattr(m, "__name__", "").startswith("tpyc.")
            and getattr(m, "trait_none", None) is fn]


@pytest.fixture(scope="module")
def compiled() -> tuple[str, set[int], set[int]]:
    """The fixture's emitted C++, and the source lines of the Nones the
    producer built (`convert.trait_none`): its storage literals, and the
    Nones it built at a slot's type (`none_of<Slot>()`)."""
    storage: set[int] = set()
    typed: set[int] = set()
    producer = convert.trait_none

    def observed(*args, **kwargs):
        none = producer(*args, **kwargs)
        if none is not None and none.loc is not None:
            (storage if isinstance(none, THIRLiteral)
             else typed).add(none.loc.line)
        return none

    # Patched in every module holding the producer, so a caller that
    # imported it by name is observed too; the ones compiling imports lazily
    # are imported first, or they would keep the observer after teardown.
    assert constants.trait_none is producer
    holders = _holders(producer)
    assert convert in holders
    with contextlib.ExitStack() as stack:
        for m in holders:
            stack.enter_context(mock.patch.object(m, "trait_none", observed))
        hpp, cpp = _assert_byte_identical(_FIXTURE, comments=False)
    late = _holders(observed)
    for m in late:
        m.trait_none = producer
    assert not late, f"imported during the compile: {late}"
    return hpp + cpp, storage, typed


@pytest.fixture(scope="module")
def emitted(compiled) -> str:
    return compiled[0]


def _balanced(text: str, start: int, open_: str, close: str) -> int:
    """The index just past the bracket closing the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_:
            depth += 1
        elif text[i] == close:
            depth -= 1
            if depth == 0:
                return i + 1
    raise AssertionError(f"unbalanced {open_} at {start}")


def _none_slots(text: str) -> list[tuple[str, str, int]]:
    """Every `<declared type> <name> = ::tpy::none_of<Slot>()` declaration
    -- a parameter default, a local's initializer: (declared type, Slot,
    offset of the None). A rebind (`x = ...`) declares no type."""
    out = []
    for m in re.finditer(r" = ::tpy::none_of<", text):
        lt = m.end() - 1
        slot = text[lt + 1:_balanced(text, lt, "<", ">") - 1]
        # The declaration runs back to the `(` or `,` opening it.
        depth, i = 0, m.start() - 1
        while i >= 0:
            c = text[i]
            if c == ">" and text[i - 1] == "-":
                pass  # `->`, a member access
            elif c in ")>":
                depth += 1
            elif c in "(<":
                if depth == 0:
                    break
                depth -= 1
            elif c in ",\n" and depth == 0:
                break
            i -= 1
        decl = text[i + 1:m.start()].strip()
        if " " in decl:
            out.append((decl.rsplit(" ", 1)[0], slot, m.start() + 3))
    return out


def _definition_spans(text: str, name: str) -> list[tuple[int, int]]:
    """The spans of every definition whose head names `name` (a function, a
    method, a constructor with its member-init list, a frame struct and its
    out-of-line members), body included."""
    return [(m.start(), _balanced(text, m.end() - 1, "{", "}"))
            for m in re.finditer(r"(?m)^[^;{}\n]*\b" + re.escape(name)
                                 + r"\b[^;{}]*\{", text)]


def _definitions(text: str, name: str) -> str:
    """Every definition of `name` (`_definition_spans`), joined."""
    return "\n".join(text[a:b] for a, b in _definition_spans(text, name))


def _site_spans(text: str, name: str, decl: str | None = None
                ) -> list[tuple[int, int]]:
    """The definitions of `name` a `_DECLARED` / `_ARGS` site must sit in:
    an overload's own (`_OVERLOADS`), else all of them."""
    spans = _definition_spans(text, name)
    head = _OVERLOADS.get(decl) if decl is not None else None
    if head is None:
        return spans
    return [(a, b) for a, b in spans
            if head in text[a:text.index("{", a) + 1]]


def _sites_in(text: str, spans: list[tuple[int, int]], site: str
              ) -> list[int]:
    """The offsets of `site` inside the definitions `spans`: a whole
    statement (`...;`, `... {`) only as a whole line."""
    pat = re.escape(site)
    if site.endswith((";", "{", "{}")):
        pat = r"(?m)^[ \t]*" + pat + r"$"
    out = []
    for a, b in spans:
        for m in re.finditer(pat, text[a:b]):
            out.append(a + m.end() - len(site))
    return out


def test_open_slot_none_goes_through_the_producer(emitted):
    pinned = [p for pins in _PINS.values() for p in pins if _RAW.search(p)]
    pinned.extend(_DECL_DEFAULTS)
    raw = sum(len(_RAW.findall(ln)) for ln in emitted.splitlines())
    assert raw == sum(len(_RAW.findall(p)) for p in pinned), (
        "an open slot's None spelled for one form outside the storage "
        "slots:\n" + "\n".join(ln.strip() for ln in emitted.splitlines()
                                if _RAW.search(ln)))
    assert all(d in emitted for d in _DECL_DEFAULTS)


def test_a_storage_none_is_built_by_the_producer(compiled):
    # Each storage site's literal comes out of `trait_none`: a write that
    # builds its `std::nullopt` around the producer renders the same text,
    # so only the producer's own record tells it apart.
    marked = {i for i, ln in enumerate(_FIXTURE.split("\n"), 1)
              if ln.endswith("# storage")}
    assert len(marked) == 8, marked
    assert marked <= compiled[1], sorted(marked - compiled[1])


def test_the_observer_does_not_survive_teardown(compiled):
    # Every holder has the producer back, so a second compile in the same
    # process observes the producer again.
    assert all(getattr(m, "trait_none", None) is convert.trait_none
               for m in sys.modules.values()
               if getattr(m, "__name__", "").startswith("tpyc.")
               and hasattr(m, "trait_none"))
    assert convert.trait_none.__module__ == convert.__name__
    again = sys.modules[__name__].compiled.__wrapped__()
    assert again[1] == compiled[1] and again[2] == compiled[2]


@pytest.mark.parametrize("name", sorted(_PINS))
def test_each_site_renders_inside_its_own_definition(emitted, name):
    body = _definitions(emitted, name)
    assert body, f"no definition of {name}"
    spans = _definition_spans(emitted, name)
    missing = [p for p in _PINS[name] if not _sites_in(emitted, spans, p)]
    assert not missing, f"{name}:\n" + "\n".join(missing)


# Every declaration a None initializes, by (the function its line declares,
# else "", the slot's name): the parameter defaults (plain, readonly,
# @pure, kw-only, the generator / coroutine factories and frame
# constructors) and the locals.
_DEFAULT_SITES = collections.Counter({
    ("take", "x"): 1, ("vt_gen", "x"): 1, ("vt_async", "x"): 1,
    ("vt_rebind", "x"): 1, ("ro_fn", "x"): 1, ("ro_kw", "x"): 1,
    ("pure_fn", "x"): 1, ("ro_gen", "x"): 1, ("empty", "x"): 1,
    ("ro_empty", "x"): 1, ("__coro_vt_async", "x_"): 1,
    ("__gen_vt_gen", "x_"): 1, ("__gen_ro_gen", "x_"): 1,
    ("", "__tpy_async_ret"): 1, ("", "y"): 1, ("", "__tpy_ret_0"): 1,
})


def test_a_default_none_is_built_at_its_declared_type(emitted):
    slots = _none_slots(emitted)
    sites = collections.Counter()
    for _decl, _slot, at in slots:
        line = emitted[emitted.rfind("\n", 0, at) + 1:at]
        fn = re.search(r"(\w+)\(", line)
        sites[(fn.group(1) if fn else "", line.rstrip(" =").split()[-1])] += 1
    assert sites == _DEFAULT_SITES, sites
    wrong = [f"{decl} = none_of<{slot}>" for decl, slot, _at in slots
             if decl != slot]
    assert not wrong, "a default's None at another type:\n" + "\n".join(wrong)
    decls = {decl for decl, _slot, _at in slots}
    # The const form and a value bound's frame storage each take their own
    # declared type.
    assert "::tpy::opt_val_or_cptr_t<__tpy_tp_T>" in decls
    assert "std::optional<::tpy::storage_t<__tpy_tp_T>>" in decls


@pytest.mark.parametrize("entry", _DECLARED,
                         ids=[f"{e[0]}:{e[1]}" for e in _DECLARED])
def test_a_none_is_built_at_its_declared_type(emitted, entry):
    name, decl, site, form, decl_arg, site_arg = entry
    assert decl.format(form.format(decl_arg)) in emitted, (
        f"no declaration {decl.format(form.format(decl_arg))}")
    spans = _site_spans(emitted, name, decl)
    assert spans, f"no definition of {name} for {decl}"
    text = site.format(form.format(site_arg))
    assert _sites_in(emitted, spans, text), f"{name}: no {text}"


@pytest.mark.parametrize("entry", _ARGS, ids=[e[0] for e in _ARGS])
def test_an_argument_none_is_built_at_the_emitted_trait_argument(emitted,
                                                                 entry):
    name, at, site, targ, form = entry
    spans = _site_spans(emitted, name)
    body = "\n".join(emitted[a:b] for a, b in spans)
    assert at.format(targ) in body, f"{name}: no {at.format(targ)}"
    text = _arg_site(site, targ, form)
    assert _sites_in(emitted, spans, text), f"{name}: no {text}"


def test_an_argument_none_is_built_by_the_producer(compiled):
    # A call argument's None renders the same text however it is built, so
    # only the producer's own record shows it came out of `trait_none`.
    marked = {i for i, ln in enumerate(_FIXTURE.split("\n"), 1)
              if ln.endswith("# arg")}
    assert len(marked) == len(_ARGS), marked
    assert marked <= compiled[2], sorted(marked - compiled[2])


def test_every_none_of_is_checked(emitted):
    # Each `none_of` the fixture emits is a declaration's own (a default, an
    # initialized local) or a site of `_DECLARED` / `_ARGS`: a new site must
    # state the declaration or the call argument it lands in.
    every = {m.start() for m in re.finditer(r"::tpy::none_of<", emitted)}
    checked = {at for _decl, _slot, at in _none_slots(emitted)}
    sites = [(name, decl, site.format(form.format(site_arg)))
             for name, decl, site, form, _da, site_arg in _DECLARED]
    sites += [(name, None, _arg_site(site, targ, form))
              for name, _at, site, targ, form in _ARGS]
    # Each site counts only inside its own definition.
    for name, decl, text in sites:
        for at in _sites_in(emitted, _site_spans(emitted, name, decl), text):
            checked |= {at + n.start() for n in
                        re.finditer(r"::tpy::none_of<", text)}
    unchecked = sorted(every - checked)
    assert not unchecked, "\n".join(
        emitted[max(0, i - 60):i + 60].replace("\n", " ") for i in unchecked)


def test_runtime_generic_none_goes_through_none_of():
    # Each `dict_get` miss (the mutable and the const map) returns the open
    # slot's None, never a spelling of one form.
    text = (_RUNTIME / "tpy" / "dict_ops.hpp").read_text()
    for slot in ("opt_val_or_ptr_t<V>", "opt_val_or_cptr_t<V>"):
        head = text.index(f"{slot} dict_get(")
        body = text[head:_balanced(text, text.index("{", head), "{", "}")]
        miss = [ln.strip() for ln in body.splitlines()
                if "items_end()" in ln]
        assert miss == [f"if (it == m.items_end()) return none_of<{slot}>();"], \
            miss
    raw = re.compile(r"opt_val_or_c?ptr_t<[^;]*?>\{\}")
    found = [f"{p.name}: {ln.strip()}"
             for p in sorted(_RUNTIME.rglob("*.hpp"))
             for ln in p.read_text().splitlines() if raw.search(ln)]
    assert not found, "\n".join(found)
