# Each name a macro builds resolves where it stands, whatever the caller
# binds: a pasted parameter named like a macro_deps module, one built node
# used twice or in two scopes, a comprehension variable named like a
# builtin, edited clones.
from hm import (clone_len, clone_plus_one, dep_all, dep_scopes, dep_twice,
                len_shadowed_by_comp, pick_n)


class Box:
    def __init__(self, n: int) -> None:
        self.n = n


class Local:
    def ten(self) -> int:
        return 99


def pasted_param(hdep: Box) -> int:
    # the pasted `hdep` is the parameter
    return pick_n(hdep)  # tpyc: ok


def shared_node(hdep: Local) -> int:
    # the built `hdep` is the macro_deps module, at both places
    return dep_twice()  # tpyc: ok


def ident(x: list[int]) -> list[int]:
    return x


def edited_clone(x: list[int]) -> int:
    # the callee the macro put into the clone is the builtin `len`
    return clone_len(ident(x))  # tpyc: ok


def hidden_alias_name(__md_hdep: int) -> int:
    # the hidden module binding is no spelling a program can write
    return dep_all() + __md_hdep  # tpyc: ok


def main() -> None:
    print("pasted parameter", pasted_param(Box(11)))
    print("shared node", shared_node(Local()))
    print("two scopes", dep_scopes())  # tpyc: ok
    print("comprehension builtin name", len_shadowed_by_comp())  # tpyc: ok
    print("edited clone", edited_clone([0, 1]))
    x = 5
    print("cloned composition", clone_plus_one(x))  # tpyc: ok
    print("hidden alias name", hidden_alias_name(100))
