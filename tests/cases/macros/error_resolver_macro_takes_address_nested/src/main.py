# A resolver answering an address-taking function is refused even when its
# site is an operand another resolver probes (the probe's retry meets the
# site and its refusal again, never the bare answer).
from tpy import Ptr, int32
from tpy.extern import cpp_template, value_ptr_coercion
from rq import inner, outer


@value_ptr_coercion
@cpp_template("(*{0} += 1)")
def bump(p: Ptr[int32]) -> int32: ...


def take(x: int32) -> int32:
    return x


def run(flag: bool) -> None:
    x: int32 = 5
    print(outer(inner(x) if flag else 0))  # tpyc: error(/resolver macro 'inner' answered 'bump', which takes an argument by address/)
    print(x)


run(True)
