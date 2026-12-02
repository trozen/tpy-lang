# A @native class whose truth dunder is bound to a C++ operation of another
# name (`@native("size") def __len__`) tests by that operation at every truth
# position where its class is known, as its explicit `b.__len__()` does --
# never by the C++ type alone. Inside a generic and in all / any /
# filter(None), whose bodies are generic, the C++ type answers (part_erased;
# BUGS.md#native-truth-erased-in-generics).
from fixtures import Bag, Flag, full_bag
from part_wrappers import main as wrappers_main
from part_bindings import main as bindings_main
from part_std import main as std_main
from part_erased import main as erased_main
from part_handles import main as handles_main
from part_resolved import main as resolved_main
from part_explicit_spelling import main as spelling_main


def positions(b: Bag, g: Flag) -> None:
    # bool() and the condition positions
    print("bool:", bool(b), bool(g))  # tpyc: ok
    if b:  # tpyc: ok
        print("if: b")  # tpyc: ok
    else:
        print("if: not b")  # tpyc: ok
    print("not:", not b, not g)  # tpyc: ok
    print("ternary:", 1 if b else 0, 1 if g else 0)  # tpyc: ok
    n = 0
    while g and n < 3:
        n += 1
    print("while:", n)  # tpyc: ok
    assert b or not g
    match n:
        case 0 if not b:
            print("match guard: empty")  # tpyc: ok
        case _:
            print("match guard: other")  # tpyc: ok


def operators(b: Bag, g: Flag) -> None:
    # and / or return an operand; its truth is the operand's
    x = b and b
    y = b or full_bag()
    print("and:", bool(x), "or:", bool(y))  # tpyc: ok
    xs = [i for i in [1, 2, 3] if b]
    ys = [i for i in [1, 2, 3] if g or i > 2]
    print("comprehension filter:", len(xs), len(ys))  # tpyc: ok


def main() -> None:
    empty = Bag()
    off = Flag(False)
    positions(empty, off)
    positions(full_bag(), Flag(True))
    operators(empty, off)
    wrappers_main()
    bindings_main()
    std_main()
    erased_main()
    handles_main()
    resolved_main()
    spelling_main()


main()
