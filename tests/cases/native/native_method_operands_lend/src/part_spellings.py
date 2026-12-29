# The undecorated and bare-`@native` spellings of a native
# method lend as the renamed one does: a temporary argument or receiver is
# warned, two results of a non-`@readonly` method held at once warn the
# receiver's mutation, and an operator dunder lends from its operands and
# returns what the stub declares.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, readonly
from tpy.extern import native
from fixtures import Node


@native
class Spell:
    def __init__(self) -> None: ...

    def pick(self, o: Node) -> Node: ...

    @native
    def pick_bare(self, o: Node) -> Node: ...

    def get(self) -> Node: ...

    @native
    def get_bare(self) -> Node: ...

    def __add__(self, o: Node) -> readonly[Node]: ...

    @native
    def __sub__(self, o: Node) -> readonly[Node]: ...

    def __mul__(self, o: Node) -> Own[Node]: ...

    def __or__(self, o: Node) -> readonly[Node]: ...

    def __xor__(self, o: Node) -> Node: ...


def main() -> None:
    s = Spell()
    s2 = Spell()
    # undecorated / bare @native: a temporary argument the result may point into
    a = s.pick(Node(1))  # tpyc: warning(/Result borrows from temporary argument 'o'/)
    b = s2.pick_bare(Node(1))  # tpyc: warning(/Result borrows from temporary argument 'o'/)
    # undecorated / bare @native: a temporary receiver the result may point into
    c = Spell().get()  # tpyc: warning(/Result borrows from temporary receiver/)
    d = Spell().get_bare()  # tpyc: warning(/Result borrows from temporary receiver/)
    print("spellings: bound")
    t = Spell()
    # undecorated / bare @native: a second non-@readonly call while the first result is held
    r1 = t.get()  # tpyc: ok
    r2 = t.get()  # tpyc: warning(/Mutation of 't' while borrowed/)
    u = Spell()
    q1 = u.get_bare()  # tpyc: ok
    q2 = u.get_bare()  # tpyc: warning(/Mutation of 'u' while borrowed/)
    print("spellings: held", r1.v + r2.v, q1.v + q2.v)
    # undecorated / bare @native operator dunders lend from their operands, as their signature says
    o1 = Spell()
    o2 = Spell()
    e = o1 + Node(2)  # tpyc: warning(/Result borrows from temporary argument 'o'/)
    f = o2 - Node(1)  # tpyc: warning(/Result borrows from temporary argument 'o'/)
    print("spellings: operators")
    # the operator's result is what the stub declares: a value owned here,
    # an operand lent readonly, a node of no operand written through
    n = Node(5)
    m = o1 * n  # tpyc: ok
    m.v += 1
    k = o1 | n  # tpyc: ok
    n.v = 6
    q = Node(1)
    g = o1 ^ q  # tpyc: ok
    g.v += 1
    print("spellings: declared", m.v, k.v, (o2 ^ Node(1)).v)
