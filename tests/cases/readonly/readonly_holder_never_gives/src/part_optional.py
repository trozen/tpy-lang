# Readonly Optional holders: a declared `readonly[A] | None` local, present
# and absent, and an unannotated local of an `Own[readonly[A] | None]`
# result.
from tpy import readonly

from fixtures import A, mko, show, take


# declared Optional local: narrowed, it copies into the owning sink.
def declared_opt(present: bool) -> None:
    o: readonly[A] | None = None
    if present:
        o = A(20)
    if o is not None:
        print("opt take", take(o))  # tpyc: warning(/copies A into owned storage/)
        show("opt after", o)
    else:
        print("opt none")
    del o  # tpyc: ok


# an `Own[readonly[A] | None]` result, present and absent.
def result_opt(present: bool) -> None:
    q = mko(21, present)
    if q is not None:
        print("result take", take(q))  # tpyc: warning(/copies A into owned storage/)
        show("result after", q)
    else:
        print("result none")


def main() -> None:
    declared_opt(True)
    declared_opt(False)
    result_opt(True)
    result_opt(False)
