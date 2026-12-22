# Call macros see and edit copies; a resolver reads its operands after their
# macros expand, also when another macro or a builder relays the call.
from dataclasses import dataclass
from typing import Callable

from tpy import int32
from kmac import (Emit, Plan, add, argument, bumped, classify, field_default,
                  keep_handle, one_item, pack, recall, retext, returned, same,
                  shape, sum_1_2, tagged, twice_tagged, unit, unroll, wrap)
from nmac import Send


@dataclass
class Row:
    x: int32 = 17


def doubled(x: int32) -> int32:
    return x * 2


def tripled(x: int32) -> int32:
    return x * 3


def as_literal(x: int32, n: int32) -> str:
    return f"as_literal {x} {n}"


def as_call(x: int32, n: int32) -> str:
    return f"as_call {x} {n}"


def argument_6(x: int32) -> str:
    return f"argument_6 {x}"


def argument_7(x: int32) -> str:
    return f"argument_7 {x}"


def add_one(x: int32) -> str:
    return f"add_one {x}"


def add_all(xs: list[int32]) -> str:
    return f"add_all {len(xs)}"


def big() -> int:
    return 5


def tag_a(x: int) -> str:
    return f"tag_a {x}"


def tag_seven(x: int32) -> str:
    return f"tag_seven {x}"


def tag_other(x: int32) -> str:
    return f"tag_other {x}"


def called(f: Callable[[], str]) -> str:
    return f()


# A macro call as the operand: in a module statement, a constructor, a lambda.
AT_TOP = classify(unit(), 2)


class Resolved:
    made: str

    def __init__(self) -> None:
        self.made = classify(unit(), 3)


def shape_call_lit(a: int32, b: int32) -> str:
    return f"shape_call_lit {a} {b}"


def shape_lit_call(a: int32, b: int32) -> str:
    return f"shape_lit_call {a} {b}"


def shape_lit_lit(a: int32, b: int32) -> str:
    return f"shape_lit_lit {a} {b}"


def shape_lit_lit_lit(a: int32, b: int32, c: int32) -> str:
    return f"shape_lit_lit_lit {a} {b} {c}"


def calls() -> None:
    print("call kept result", returned(1), returned(2))
    # The macro edits its own copy of the default, at every call.
    print("call field default", field_default(), Row().x, field_default())
    print("call f-string", retext(f"v{7}"))
    print("call lambda", unroll(lambda i: i * 10, 4))
    print("call callee replaced", recall(doubled(1)))


def resolved() -> None:
    flag = unit() > 1
    print("resolver relayed", wrap(unit()), wrap(6))
    print("resolver same", same(classify(unit(), 2)), classify(same(unit()), 2))
    print("resolver conditional", classify(unit(), 2) if flag else classify(1, 2))
    print("resolver nested operand", classify(doubled(unit()), 2))
    # The resolver reads what the macro answers: its argument, edited.
    print("resolver call argument", argument(unit()), argument(bumped(6)))
    # An operand without a type yet: only its expansion tells the choice.
    print("resolver untyped literal", add([6]), add(one_item()), add(unit()))
    # `n` settles as an int after the call: the resolver is run again.
    n = 1
    print("resolver run twice", tagged("a", n))
    n = big()
    print("resolver positions", AT_TOP, Resolved().made,
          called(lambda: classify(unit(), 4)))
    # Two metadata arguments under one name.
    print("resolver metadata", twice_tagged("a", "b", 7))
    # A site in a loop body and a comprehension.
    print("resolver comprehension", [classify(unit(), i) for i in range(2)])


# A builder that relays a resolver call: the resolver reads the operands the
# builder left: an expansion it did not touch, or its own edit of one.
def relayed() -> None:
    p1 = Plan()
    r1 = p1.finish(classify(unit(), 2), "forward")
    print("builder forward", r1)
    p2 = Plan()
    r2 = p2.finish(classify(unit(), 2), "edit")
    print("builder edit", r2)
    # The expansion itself edited: the resolver picks by the new value.
    p6 = Plan()
    r6 = p6.finish(argument(unit()), "edit operand")
    print("builder edit operand", r6)
    p3 = Plan()
    r3 = p3.finish(shape(unit(), 2), "extend")
    print("builder extend", r3)
    p4 = Plan()
    r4 = p4.finish(shape(doubled(unit()), 2), "reorder")
    print("builder reorder", r4)
    p5 = Plan()
    r5 = p5.finish(shape(doubled(unit()), 2), "clone")
    print("builder clone", r5)


def marked() -> None:
    q1 = Plan()
    s1 = q1.finish(wrap(unit()), "forward")
    print("builder wrapped", s1)
    q2 = Plan()
    s2 = q2.finish(same(classify(unit(), 2)), "forward")
    print("builder same", s2)
    q3 = Plan()
    s3 = q3.finish(classify(unit(), 2) if unit() > 1 else "none", "forward")
    print("builder conditional", s3)
    q6 = Plan()
    s6 = q6.finish(argument(bumped(6)), "forward")
    print("builder call argument", s6)
    # `pack` answers `shape(<operand>, 5)`: its operand, an expansion inside
    # an expansion, taken out; then the literal beside it edited.
    q4 = Plan()
    s4 = q4.finish(pack(unit()), "extract")
    print("builder extract", s4)
    q5 = Plan()
    s5 = q5.finish(pack(unit()), "edit")
    print("builder sibling edit", s5)


def replaced() -> None:
    # The builder writes the resolver call, or a call-macro call, itself.
    c1 = Plan()
    t1 = c1.finish(unit(), "classify")
    print("builder replace resolver", t1)
    c2 = Plan()
    t2 = c2.finish(classify(unit(), 2), "same")
    print("builder replace macro", t2)


@keep_handle
def donor() -> None:
    pass


def emitted() -> None:
    # Kept statements with a generated name, emitted twice.
    m = Emit()
    n = m.finish()
    print("builder emits handles", n)


def as_text(x: str) -> str:
    return x


def scaled(x: int32, by: int32) -> int32:
    return x * by


def applied(f: Callable[[int32], int32]) -> int32:
    return f(40)


def both(f: Callable[[str], str], g: Callable[[int32], int32]) -> int32:
    return g(len(f("abc")))


def sent() -> None:
    a = Send()
    ra = a.finish(classify(sum_1_2(), 2), "deep")
    print("builder edit in expansion", ra)
    # The second call's handler edits the argument the first one sent.
    b = Send()
    rb = b.finish(5, "keyword")
    c = Send()
    rc = c.finish(6, "keyword")
    print("builder keywords", rb, rc)
    d = Send()
    rd = d.finish(2, "name")
    print("builder generated name", rd)
    e = Send()
    re = e.finish(lambda x: x, "both")
    print("builder one argument twice", re)
    f = Send()
    rf = f.finish([(1, 2), (3, 4)], "loop")
    print("builder cached loop", rf)


def main() -> None:
    calls()
    resolved()
    relayed()
    marked()
    replaced()
    emitted()
    sent()
