# A `for` over an iterator class a frontend plugin lowers from its IR: the
# IR `__next__` declares no error return, carries the implicit
# @error_return(StopIteration), and ends the loop with a bare
# `raise StopIteration` (counter.itp, built by ../itp_plugin.py; the entry
# main.itp calls main()).
from tpy import take_ptr
from item import Node
from counter import Counter


def main() -> None:
    node = Node(41)
    # The loop runs to exhaustion through the IR `__next__`.
    for p in Counter(take_ptr(node)):  # tpyc: ok
        if p is not None:
            p.n += 1
            print("step", p.n)
    # The steps aliased `node`: the cursor is a pointer, not a copy.
    print("node", node.n)

