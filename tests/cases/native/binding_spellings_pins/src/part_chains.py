# The bound middle operand of a chained comparison over @native @dispatch
# dunders is pinned at each dunder's parameter form, so C++ binds the
# non-`bool` variant: each set pairs one parameter shape with `bool`.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, StrView, dispatch, readonly
from tpy.extern import native


# `str` variants: the parameter's own view form.
@native("ls::NS")
class NS:
    def __init__(self, name: StrView) -> None: ...

    @dispatch
    @readonly
    @native
    def __lt__(self, x: str) -> bool: ...
    @dispatch
    @readonly
    @native
    def __lt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: str) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: bool) -> bool: ...


# `Own[StrView]` variants: the view.
@native("ls::NO")
class NO:
    def __init__(self, name: StrView) -> None: ...

    @dispatch
    @readonly
    @native
    def __lt__(self, x: Own[StrView]) -> bool: ...
    @dispatch
    @readonly
    @native
    def __lt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: Own[StrView]) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: bool) -> bool: ...


# `Own[str]` variants: the owned string.
@native("ls::NOS")
class NOS:
    def __init__(self, name: StrView) -> None: ...

    @dispatch
    @readonly
    @native
    def __lt__(self, x: Own[str]) -> bool: ...
    @dispatch
    @readonly
    @native
    def __lt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: Own[str]) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: bool) -> bool: ...


# `StrView | None` variants: the Optional engaged.
@native("ls::NOV")
class NOV:
    def __init__(self, name: StrView) -> None: ...

    @dispatch
    @readonly
    @native
    def __lt__(self, x: StrView | None) -> bool: ...
    @dispatch
    @readonly
    @native
    def __lt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: StrView | None) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: bool) -> bool: ...


def str_param_chain() -> bool:
    return NS("a") < "m" < NS("p") < "z"  # subject: std::string_view(_cmp1)


def own_view_chain() -> bool:
    return NO("a") < "m" < NO("p") < "z"  # subject: std::string_view(_cmp1)


def own_str_chain() -> bool:
    return NOS("a") < "m" < NOS("p") < "z"  # subject: std::string(_cmp1)


def opt_view_chain() -> bool:
    return NOV("a") < "m" < NOV("p") < "z"  # subject: std::optional<std::string_view>(_cmp1)


def main() -> None:
    print("chains:", str_param_chain(), own_view_chain(), own_str_chain(), opt_view_chain())
