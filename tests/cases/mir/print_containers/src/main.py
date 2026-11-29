# MIR analyzes a body that prints a builtin container of plain values: print
# reads the container whole, so the body's loops and calls are checked.
from tpy import int32, int64
from fixtures import grow, sink, tick
import part_positions
import part_borrowed
import part_refused
import part_order
import part_kinds


# free: a list, a nested list, a dict and a list of tuples printed; nothing
# mutates them, so the analyzed body is silent
def free(xs: list[int32], rows: list[list[int32]], d: dict[str, int64], ps: list[tuple[int32, str]]) -> None:  # tpyc: mir(covered)
    print("free:", xs, rows, d, ps)  # tpyc: ok


# comprehension: the printed comprehension grows its own source behind a
# guard (false here, so the hazard never runs); MIR warns at it
def comprehension(xs: list[int32], big: bool) -> None:  # tpyc: mir(conflict /replacement/)
    print("comprehension:", [v for v in xs if big and grow(xs)])  # tpyc: warning(/Passing borrowed container 'xs'/) warning(/may move the elements/)


# after_loop: the print follows the loop that grows the list: silent
def after_loop(xs: list[int32]) -> None:  # tpyc: mir(covered)
    for x in range(2):
        xs.append(x)
    print("after_loop:", xs)  # tpyc: ok


# label_order: a str literal label beside a comprehension that writes: the
# literal reads no storage, so operand order does not matter
def label_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    ys = [3, 4]
    print("label_order:", [v for v in ys if tick(xs) > 0])  # tpyc: ok


# sink_order: the non-print twin, a str literal beside a writing argument
def sink_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sink("abc", tick(xs))  # tpyc: ok


def main() -> None:
    xs = [1, 2]
    free(xs, [[1], [2, 3]], {"a": 1}, [(1, "a")])
    comprehension(xs, False)
    after_loop(xs)
    label_order(xs)
    sink_order(xs)
    print("main:", xs)
    part_positions.main()
    part_borrowed.main()
    part_refused.main()
    part_order.main()
    part_kinds.main()


main()
