# A function macro writing a name's rebinding as an assignment node
# (`ast.assign(ast.name(n), v)`) binds it as the written `n = v` does: same
# value forms accepted, same aliasing as CPython. Each `r_*` rebinding below
# is the macro-built node; other files cover positions and macro forms.
from bindmacros import to_assign
from fixtures import Rec, opt, opt_str
import part_flow
import part_positions
import part_scopes
import part_twins
from tpy import int32


@to_assign
def none_slots() -> None:
    # None at each optional slot form.
    r_i = opt(1)
    r_i = None  # tpyc: ok
    r_s = opt_str("a")
    r_s = None  # tpyc: ok
    r_r: Rec | None = Rec(2)
    r_r = None  # tpyc: ok
    r_u: int32 | str | None = 3
    r_u = None  # tpyc: ok
    print("none_slots:", r_i, r_s, r_r is None, r_u)


@to_assign
def list_alias() -> None:
    # Rebinding a list leaves its old alias on the old list.
    r_l: list[int32] = [1]
    l2 = r_l
    r_l = [4, 5]  # tpyc: ok
    l2.append(9)
    print("list_alias:", r_l, l2)


@to_assign
def rec_opt() -> None:
    # An optional record rebound to a fresh record.
    r_o: Rec | None = None
    r_o = Rec(5)  # tpyc: ok
    if r_o is not None:
        print("rec_opt:", r_o.v)


@to_assign
def name_to_name() -> None:
    # Name-to-name rebinds of reference types alias; a mutation after shows.
    r_xs: list[int32] = [1]
    ys = [2, 3]
    r_xs = ys  # tpyc: ok
    ys.append(4)
    print("name_to_name:", r_xs, ys)
    r_r: Rec | None = None
    q = Rec(5)
    r_r = q  # tpyc: ok
    q.v = 6
    if r_r is not None:
        print("name_to_name:", r_r.v, q.v)
    r_s = Rec(1)
    t = Rec(2)
    r_s = t  # tpyc: ok
    t.v = 9
    print("name_to_name:", r_s.v, t.v)


@to_assign
def tuple_lit(n: int32) -> None:
    # A tuple literal value.
    r_t: tuple[int32, str] = (0, "")
    b = "x"
    r_t = (n, b)  # tpyc: ok
    print("tuple_lit:", r_t)


@to_assign
def fresh_values() -> None:
    # A record, a dict and a set rebound to fresh values: the old alias
    # keeps the old object.
    r_c = Rec(1)
    a = r_c
    r_c = Rec(2)  # tpyc: ok
    a.v = 7
    print("fresh_values:", r_c.v, a.v)
    r_d: dict[int32, int32] = {1: 1}
    d2 = r_d
    r_d = {2: 2}  # tpyc: ok
    d2[5] = 5
    print("fresh_values:", r_d, d2)
    r_st: set[int32] = {1}
    s2 = r_st
    r_st = {2}  # tpyc: ok
    s2.add(9)
    print("fresh_values:", r_st, s2)


def main() -> None:
    none_slots()
    list_alias()
    rec_opt()
    name_to_name()
    tuple_lit(3)
    fresh_values()
    part_flow.main()
    part_positions.main()
    part_scopes.main()
    part_twins.main()


main()
