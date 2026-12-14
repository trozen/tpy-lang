# A written `__next__` declaring its own error return keeps that type: it
# raises `Done`, not StopIteration (a `for` over it is refused:
# iterators/error_next_declared_error_return_for).
from tpy import int32, error_return, ReturnException
from nextmac import add_next_done


class Done(Exception, ReturnException):
    pass


class Steps:
    n: int32
    limit: int32

    def __init__(self, limit: int32) -> None:
        self.n = 0
        self.limit = limit

    # The warning is wrong: BUGS.md#next-declared-error-return-stop-warning
    @error_return(Done)
    def __next__(self) -> int32:  # tpyc: warning(/no 'raise StopIteration'/)
        if self.n >= self.limit:
            raise Done()  # tpyc: ok
        self.n += 1
        return self.n


# macro-built: the macro passes error_return="Done", not the default; the
# same wrong warning: BUGS.md#next-declared-error-return-stop-warning
@add_next_done
class MacroSteps:  # tpyc: warning(/no 'raise StopIteration'/)
    def __init__(self, n: int32, limit: int32) -> None:
        self.n = n
        self.limit = limit


def main() -> None:
    s = Steps(2)
    try:
        while True:
            v = s.__next__()  # tpyc: ok
            print("declared", v)
    except Done:
        print("declared done")
    m = MacroSteps(0, 1)
    try:
        while True:
            v = m.__next__()  # tpyc: ok
            print("macro declared", v)
    except Done:
        print("macro declared done")
