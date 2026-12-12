# A resolver answering a function of the calling module itself that takes
# an argument by address is refused as an imported one is (the twin of
# error_resolver_macro_takes_address).
from tpy import Ptr, int32
from tpy.extern import cpp_template, value_ptr_coercion
from rq import q_bump


@value_ptr_coercion
@cpp_template("(*{0} += 1)")
def bump(p: Ptr[int32]) -> int32: ...


def main() -> None:
    x: int32 = 5
    print(q_bump(x), x)  # tpyc: error(/resolver macro 'q_bump' answered 'bump', which takes an argument by address/)


main()
