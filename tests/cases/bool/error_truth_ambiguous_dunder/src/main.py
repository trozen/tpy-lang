# A truth test runs the variant the explicit call `x.__bool__()` resolves
# to: where two variants take that call equally, the test is refused with
# that call's ambiguity error.
from tpy import dispatch, int32


class Two:
    @dispatch
    def __bool__(self, a: int32 = 2) -> bool:
        return False

    @dispatch
    def __bool__(self) -> bool:
        return True


def main() -> None:
    t = Two()
    # the subject: the truth test's call is ambiguous
    print(bool(t))  # tpyc: error(/Ambiguous overload for '__bool__'/)


main()
