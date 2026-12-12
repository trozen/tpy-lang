# A resolver answering the calling module's own address-taking function
# through a local that shadows its name is refused, even where the call
# selects no overload (the twin of error_resolver_macro_takes_address_local).
from tpy import Ptr, int32
from tpy.extern import cpp_template, value_ptr_coercion
from rq import q_bump


@value_ptr_coercion
@cpp_template("(*{0} += 1)")
def bump(p: Ptr[int32]) -> int32: ...


def main() -> None:
    bump = 0
    x: int32 = 5
    print(q_bump(x + 1), x, bump)  # tpyc: error(/resolver macro 'q_bump' answered 'bump', which takes an argument by address/)


main()
