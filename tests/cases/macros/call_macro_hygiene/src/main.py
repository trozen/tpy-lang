# Hygiene of a call macro's expansion: every binder it builds is renamed,
# so a caller name it pastes or keeps stays the caller's; a clone of a pasted
# argument is caller syntax; `first_param` refers to the innermost
# definition's parameter, even under a same-named module global.
from typing import Callable

from hm import count_len, doubled, m_keep, peek_tag, show_tag, twice_list
import part_builtin_global
import part_builtin_modvar
import part_emit
import part_scopes

t = 7


class Mod:
    def __init__(self, tag: str) -> None:
        self.tag = tag


m = Mod("global")


def run(m: Mod) -> str:
    # the parameter `m`, not the global
    return show_tag()  # tpyc: ok


def outer(m: Mod) -> str:
    def inner(m2: Mod) -> str:
        # the innermost definition's first parameter, `m2`
        return show_tag()  # tpyc: ok
    return inner(Mod("inner"))


def rows(m: Mod) -> str:
    # the lambda rebinds `m`, but the macro does not use it
    f: Callable[[int], str] = lambda m: peek_tag()  # tpyc: ok
    return f(1)


def main() -> None:
    i = 5
    # the comprehension's `i` is renamed: the pasted `i` stays the caller's
    print("binder", twice_list(i))  # tpyc: ok
    t = 5
    # the helper's local `t` is its own: neither the caller's local nor the
    # global `t` changes
    m_keep(3)  # tpyc: ok
    print("walrus", t)
    x = 4
    print("clone", doubled(x))  # tpyc: ok
    print("first_param", run(Mod("param")), outer(Mod("outer")))
    print("unused capture", rows(Mod("r")))
    xs = [1, 2, 3]
    print("builtin", count_len(xs))  # tpyc: ok
    len = 5
    # the builtin `len` under a caller local of that name
    print("builtin under local", count_len(xs), len)  # tpyc: ok
    part_builtin_global.main()
    part_builtin_modvar.main()
    part_emit.main()
    part_scopes.main()


main()
print("global walrus", t)
