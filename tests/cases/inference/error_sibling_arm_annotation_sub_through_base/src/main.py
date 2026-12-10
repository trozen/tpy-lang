# Refuses valid Python by the rule "One declared type per local"
# (docs/LANGUAGE_FEATURES.md): the sibling arm's `Base | None` annotation
# types `p` in every arm, so the Sub stored in the other arm is read
# through Base, which has no `extra` (BUGS.md#sub-read-through-declared-base).
from tpy import int32


class Base:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Sub(Base):
    extra: int32

    def __init__(self, n: int32, extra: int32) -> None:
        super().__init__(n)
        self.extra = extra


def f(c: bool) -> int32:
    if c:
        p = Sub(5, 10)  # tpyc: warning(/upcast narrows 'Sub' to 'Base'/)
        return p.extra  # tpyc: error(/Record 'Base' has no field 'extra'/)
    else:
        p: Base | None = None
    return -1


print(f(True), f(False))
