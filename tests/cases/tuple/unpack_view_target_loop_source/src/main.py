# A str unpack target views its element only where the scalar twin `k = t[0]`
# would (`name_lends_buffer`): a target that outlives a loop's temporary
# step, or reads a rebindable global, owns its string.
from typing import Final, Iterator

from tpy import Own
import part_bytes
import part_opt

G: tuple[str, int] = ("g" * 30, 1)
GF: Final = ("ffffffffffffffffffffffffffffff", 2)


def mkp() -> Own[list[tuple[str, int]]]:
    out: list[tuple[str, int]] = []
    for i in range(3):
        out.append((str(i) * 30, i))
    return out


def gen(ps: list[tuple[str, int]]) -> Iterator[tuple[str, int]]:
    for p in ps:
        yield (p[0] + "!", p[1])


def junk() -> int:
    j = [str(i) * 30 for i in range(5, 9)]
    return len(j)


def tmp_out_u() -> None:
    k = ""
    for t in mkp():
        k, n = t  # target outlives the loop's temporary list  # tpyc: ok
    print("tmp_out_u", k, junk())


def tmp_out_s() -> None:
    k = ""
    for t in mkp():
        k = t[0]
    print("tmp_out_s", k, junk())


def gen_out_u(ps: list[tuple[str, int]]) -> None:
    k = ""
    for t in gen(ps):
        k, n = t  # target outlives the generator's step  # tpyc: ok
    print("gen_out_u", k, junk())


def gen_out_s(ps: list[tuple[str, int]]) -> None:
    k = ""
    for t in gen(ps):
        k = t[0]
    print("gen_out_s", k, junk())


def items_out_u(d: dict[str, int]) -> None:
    k = ""
    for pair in d.items():
        k, v = pair  # target outlives the items() step  # tpyc: ok
    print("items_out_u", k, junk())


def items_out_s(d: dict[str, int]) -> None:
    k = ""
    for pair in d.items():
        k = pair[0]
    print("items_out_s", k, junk())


def param_out_u(ps: list[tuple[str, int]]) -> None:
    k = ""
    for t in ps:
        k, n = t  # owns, as `k = t[0]` does: a loop variable never lends  # tpyc: ok
    print("param_out_u", k, junk())


def param_out_s(ps: list[tuple[str, int]]) -> None:
    k = ""
    for t in ps:
        k = t[0]
    print("param_out_s", k, junk())


def tmp_in(ps: list[tuple[str, int]], d: dict[str, int]) -> None:
    for t in mkp():
        k, n = t  # owns like `k2 = t[0]`, though it dies with the step  # tpyc: ok
        k2 = t[0]
        print("tmp_in", k, k2, n)
    for pair in d.items():
        k3, v = pair  # tpyc: ok
        k4 = pair[0]
        print("items_in", k3, k4, v)
    for t in ps:
        k5, n = t  # tpyc: ok
        k6 = t[0]
        print("param_in", k5, k6, n)


def glob() -> None:
    k, n = G  # a non-Final global another call may rebind  # tpyc: ok
    k2 = G[0]
    k3, m = GF  # tpyc: ok
    print("glob", k, k2, k3, n, m)


def main() -> None:
    ps = [("p" * 30, 1)]
    tmp_out_u()
    tmp_out_s()
    gen_out_u(ps)
    gen_out_s(ps)
    items_out_u({"i" * 30: 1})
    items_out_s({"j" * 30: 1})
    param_out_u(ps)
    param_out_s(ps)
    tmp_in(ps, {"a" * 30: 1})
    glob()
    part_opt.main()
    part_bytes.main()


main()
