# A caller's copy for an owned parameter inside a short-circuit operand is made
# where that operand runs: behind the guard, once per `while` test, moved at a
# last use; for bindings and TPy callees alike.
from tpy import Own, int32
from part_positions import main as positions_main


class K:
    got: list[list[int32]]

    def __init__(self) -> None:
        self.got = []

    def put(self, xs: Own[list[int32]]) -> int32:
        n = len(xs)
        self.got.append(xs)
        return n


class Node:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class NodeBag:
    def __init__(self) -> None:
        pass

    # Owns the needle only to read it, so the never-consumed warning names a
    # property this method has; the caller's copy into it is the subject.
    def __contains__(self, n: Own[Node]) -> bool:
        return n.v > 0


def take(s: Own[str]) -> int32:
    return len(s)


def mk() -> str:
    return "hello"


def binding_if_and(flag: bool) -> None:
    d: dict[str, str] = {}
    s = mk()
    # The copy of `s` is made inside the right operand.
    if flag and len(d.setdefault("b", s)) > 0:  # tpyc: ok
        print("if_and:", "hit", d["b"])
    print("if_and:", s, len(d))


def binding_list_value(flag: bool) -> None:
    dl: dict[str, list[int32]] = {}
    xs = [1, 2]
    # A reference-type owned value: the warned copy of `xs` is made inside
    # the right operand (the dict holds the copy, not `xs`).
    if flag and len(dl.setdefault("b", xs)) > 0:  # tpyc: warning(/copies list\[int32\]/)
        print("list_value:", "hit", dl["b"])
    print("list_value:", len(dl), xs)


def binding_while_and() -> None:
    d: dict[str, str] = {}
    s = mk()
    c = 0
    # One copy per test that reaches the right operand: none once `c < 2` fails.
    while c < 2 and len(d.setdefault(str(c), s)) > 0:  # tpyc: ok
        c += 1
    print("while_and:", c, len(d), s)


def binding_or_skips(c: int32) -> None:
    d: dict[str, str] = {}
    s = mk()
    # The left operand decides: the right one, and its copy, never run.
    if c == 0 or len(d.setdefault("b", s)) > 0:  # tpyc: ok
        print("or_skips:", len(d), s)
    print("or_skips:", "after", len(d))


def function_lhs() -> None:
    s = mk()
    c = 0
    # A left operand always runs: its copy is held for the statement.
    if take(s) > 0 and c < 1:  # tpyc: ok
        c += 1
    print("lhs:", c, s)


def function_last_use() -> int32:
    s = mk()
    c = 0
    # The last use of `s` moves it in: no copy.
    if c < 1 and take(s) > 0:  # tpyc: ok
        c += 1
    return c


def method_nested(xs: list[int32]) -> None:
    k = K()
    c = 0
    # Nested short circuit: the copy of `xs` sits in the innermost operand.
    if c < 1 and (c > 5 or k.put(xs) > 0):  # tpyc: warning(/copies list\[int32\]/)
        c += 1
    print("nested:", c, len(xs), len(k.got))


def membership_while() -> None:
    b = NodeBag()
    n = Node(3)
    i = 0
    # `n in b` is `b.__contains__(n)`, re-tested each pass.
    while i < 3 and n in b:  # tpyc: warning(/copies Node/)
        i += 1
    print("membership:", i, n.v)


def main() -> None:
    binding_if_and(True)
    binding_if_and(False)
    binding_list_value(True)
    binding_list_value(False)
    binding_while_and()
    binding_or_skips(0)
    binding_or_skips(1)
    function_lhs()
    print("last_use:", function_last_use())
    method_nested([1, 2])
    membership_while()
    positions_main()


main()
