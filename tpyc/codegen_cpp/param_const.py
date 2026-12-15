"""The one const verdict of a parameter, for its signature and every
call site and binding that reads it.

C++ `const` on a parameter follows its declaration only
(`declared_param_consts`): a `readonly[...]` parameter (at the level the
type mapping renders its own const -- the top, an Optional's payload, under
a `Send` / `Sync` bound), or a whole-callable promise (`@readonly`,
`@pure`), which makes every parameter readonly. It is never read from the
body: the write record answers sema's effect questions, not the C++
spelling.

The verdict moves the param and its inner pointers / refs / tuple slots
together for every type (T& -> const T&; T* -> const T*; tuple<T*, ...> ->
tuple<const T*, ...>). Call sites read it through
`param_contract.param_const`.
"""

from __future__ import annotations

from ..typesys import TpyType
from ..type_def_registry import ParamPassing


def signature_passings(types: tuple[TpyType, ...], consts: tuple[bool, ...]) -> tuple[ParamPassing, ...]:
    """How each parameter is passed at its const verdict -- the fact a
    definition's `THIRParam.passing` publishes, asked of the same types."""
    return tuple(t.param_passing(const) for t, const in zip(types, consts, strict=True))
