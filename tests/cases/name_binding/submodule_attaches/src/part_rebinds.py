# The package binds the name again after its submodule loaded, a function
# writes the package's own value, a submodule replaces the package's def, and
# one nothing loads never runs.
import over
import over.sub
import pair
import quiet
from pair import sub, bump, tag


def grow(t: pair.tag) -> None:
    t.n += 1


def main() -> None:
    # Bound, attached, bound again: the last one is the package's.
    sub.n += 1
    print("bound again", pair.sub.n, pair.held())
    # `pair.count` is written by a function after its submodule loaded.
    bump()
    print("written", pair.count, pair.submodule_answer())
    # `pair.tag` is a class another module gave after `pair.tag` loaded.
    t = tag(1)  # tpyc: type(Tag)
    grow(t)
    print("imported", t.n, isinstance(t, pair.tag))
    print("over a def", over.sub.who())  # tpyc: ok
    print("not loaded", quiet.value)
