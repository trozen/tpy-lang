from __future__ import annotations  # tpyc: warning(/'raise' in '__del__' cannot propagate/) warning(/exception chaining/)
from tpy import Own, auto_readonly  # tpyc: warning(/'raise' in '__del__' cannot propagate/)
from cleanmac import add_del, add_raising_del, drop_first, replace_body  # tpyc: warning(/'except KeyboardInterrupt' in '__del__' never runs/)
# The cleanup-method checks and the `raise ... from` warnings read the
# bodies as the macros left them. Macro output is located at its fragment
# line number (BUGS.md#macro-fragment-diag-local-line).


class AddsRaise:
    # The macro adds a raise to `__del__`: warned as a written one is.
    @replace_body(source="raise ValueError('late')")
    def __del__(self) -> None:
        pass


class RemovesRaise:
    def __del__(self) -> None:
        pass

    # The macro drops the raise from `__move__`: no refusal.
    @drop_first
    def __move__(self, other: Own[RemovesRaise]) -> None:  # tpyc: ok
        raise ValueError("removed")
        pass


class RemovesHandler:
    # The macro drops the dead Ctrl-C handler: no warning.
    @replace_body(source="print('del handler removed')")
    def __del__(self) -> None:  # tpyc: ok
        try:
            print("unused")
        except KeyboardInterrupt:
            pass


class AddsHandler:
    # The macro adds a Ctrl-C handler to `__del__`: warned as a written one is.
    @replace_body(source="try:\n    print('del handler added')\nexcept KeyboardInterrupt:\n    print('never')")
    def __del__(self) -> None:
        pass


@add_raising_del
class ClassMacroDel:
    pass


# A written `__move__` paired with a class-macro `__del__`.
@add_del
class Paired:
    def __move__(self, other: Own[Paired]) -> None:  # tpyc: ok
        pass


# The macro removes `from None`: no warning.
@replace_body(source="raise KeyError('k')")
def no_chain() -> None:  # tpyc: ok
    raise KeyError("k") from None


# The macro adds a chained cause: warned.
@replace_body(source="raise KeyError('k') from ValueError('v')")
def chained() -> None:
    raise KeyError("k")


class Reader:
    n: int

    def __init__(self) -> None:
        self.n = 0

    # An @auto_readonly method's clones share one warning.
    @auto_readonly
    def get(self) -> int:
        if self.n < 0:
            raise ValueError("neg") from None  # tpyc: warning(/context suppression/)
        return self.n


def main() -> None:
    RemovesRaise()
    RemovesHandler()
    AddsHandler()
    Paired()
    try:
        no_chain()
    except KeyError:
        print("no_chain KeyError")
    try:
        chained()
    except KeyError:
        print("chained KeyError")
    print("auto_readonly", Reader().get())


# A def in a block of module statements: one warning.
if Reader().n == 0:
    def module_fn() -> None:
        raise ValueError("module") from None  # tpyc: warning(/context suppression/)

    try:
        module_fn()
    except ValueError:
        print("module ValueError")
main()
