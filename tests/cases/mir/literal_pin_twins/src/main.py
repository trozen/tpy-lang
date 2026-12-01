# A literal pinned at a binding's overload slot is the literal at that slot's
# type, so MIR reads it as it reads the unpinned twin; a twin whose verdict
# differs says why (a filed gap).
from tpy import char, float32, int16, int32

import part_deduced
import part_positions


def plain_key(d: dict[str, int32], k: str, z: int32) -> int32:
    return d.get(k, z)


def plain_get(d: dict[str, str], k: str, z: str) -> str:
    return d.get(k, z)


def plain_char(s: str) -> char:
    return char(s)


def plain_f32(s: str) -> float32:
    return float32(s)


def plain_pop(d: dict[str, int32], k: str) -> int32:
    return d.pop(k)


def plain32(k: int32, x: int32) -> int32:
    return x


def plain16(k: int32, x: int16) -> int16:
    return x


def plainf32(k: int32, x: float32) -> float32:
    return x


def take_u(x: int32 | bool) -> int32:
    return 1 if isinstance(x, bool) else 2


def str_key(d: dict[str, int32]) -> int32:  # tpyc: mir(covered)
    return d.get("k", 0)  # subject: str literal at a binding's str slot


def str_key_twin(d: dict[str, int32]) -> int32:  # tpyc: mir(covered)
    return plain_key(d, "k", 0)


def two_str(d: dict[str, str]) -> str:  # tpyc: mir(covered)
    return d.get("k", "hi")  # subject: both str arguments pinned


def two_str_twin(d: dict[str, str]) -> str:  # tpyc: mir(covered)
    return plain_get(d, "k", "hi")


def binding_ctors(d: dict[str, int32]) -> float32:  # tpyc: mir(covered)
    c = char("?")  # subject: pinned str at char's binding constructor
    f = float32("2.5")  # subject: and at float32's
    n = d.pop("k")  # subject: and at dict.pop
    return f + n


def binding_ctors_twin(d: dict[str, int32]) -> float32:  # tpyc: mir(covered)
    c = plain_char("?")
    f = plain_f32("2.5")
    n = plain_pop(d, "k")
    return f + n


def f32_lit(d: dict[int32, float32]) -> float32:  # tpyc: mir(covered)
    return d.get(1, 0.1)  # subject: float literal at a float32 slot


def f32_inf(d: dict[int32, float32]) -> float32:  # tpyc: mir(covered)
    return d.get(1, 1e999)  # subject: an infinite literal at a float32 slot


def f32_inf_twin() -> float32:  # tpyc: mir(covered)
    return plainf32(1, 1e999)


def f32_lit_twin() -> float32:  # tpyc: mir(covered)
    return plainf32(1, 0.1)


def i16_cond(d: dict[int32, int16], c: bool) -> int16:  # tpyc: mir(covered)
    return d.get(1, 3 if c else 3)  # subject: evaluated literal-typed value cast


def i16_cond_twin(c: bool) -> int16:  # tpyc: mir(covered)
    return plain16(1, 3 if c else 3)


def f32_cond(d: dict[int32, float32], c: bool) -> float32:  # tpyc: mir(covered)
    return d.get(1, 0.5 if c else 0.5)  # subject: evaluated float at float32


# The unpinned twin is refused where the pinned form is covered
# (BUGS.md#mir-float32-conditional-arg-mismatch). Both use 0.5: at a value
# that rounds at float32, such as 0.1, the twin's implicit double -> float
# conversion fails the build (-Werror=float-conversion).
def f32_cond_twin(c: bool) -> float32:  # tpyc: mir(uncovered /call scalar argument mismatch/)
    return plainf32(1, 0.5 if c else 0.5)


def walrus(d: dict[int32, int32]) -> int32:  # tpyc: mir(uncovered /cpp_type/)
    r = d.get(1, n := 3)  # subject: walrus pinned; refused as its twin is
    return r + n


def walrus_twin() -> int32:  # tpyc: mir(uncovered /cpp_type/)
    r = plain32(1, n := 3)
    return r + n


def union_cond(c: bool) -> int32:  # tpyc: mir(covered)
    return take_u(3 if c else 3)  # subject: union built around the evaluated cast


def union_cond_twin(c: bool) -> int32:  # tpyc: mir(covered)
    return take_u(3 if c else 4)


def main() -> None:
    d = {"k": 5}
    print("free:", str_key(d), str_key_twin(d), two_str({"k": "v"}), two_str_twin({"k": "v"}))
    print("ctors:", binding_ctors({"k": 2}), binding_ctors_twin({"k": 2}))
    # float32 prints differ from CPython's stub; the values are compared.
    print("f32:", f32_lit({}) == f32_lit_twin(), f32_cond({}, True) == f32_cond_twin(True))
    print("f32 inf:", f32_inf({}), f32_inf_twin())
    print("i16:", i16_cond({}, True), i16_cond_twin(False))
    print("walrus:", walrus({}), walrus_twin())
    print("union:", union_cond(True), union_cond_twin(False))
    part_positions.main()
    part_deduced.main()


main()
