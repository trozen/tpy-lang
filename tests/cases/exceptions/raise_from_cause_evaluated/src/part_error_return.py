# An @error_return body: a return-tier raise holds its object across the
# cause; a fallible cause propagates its error; a finally runs after it.
from tpy import int32, error_return, ReturnException
from fixtures import note


class PErr(Exception, ReturnException):
    code: int32
    message: str

    def __init__(self, n: int32) -> None:
        super().__init__("perr")
        self.code = n
        print("  PErr built", n)


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def fallible(n: int32) -> int32:
    if n < 0:
        raise Bad
    print("  fallible runs", n)
    return n


@error_return(PErr)
def return_tier(n: int32) -> int32:
    try:
        if n < 0:
            raise PErr(n) from RuntimeError(note("return-tier cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    finally:
        print("  finally runs")
    return n


@error_return(Bad)
def fallible_cause(n: int32) -> int32:
    # A cause whose fallible call fails returns its error instead.
    if n < 5:
        raise ValueError("thrown") from RuntimeError(str(fallible(n)))  # tpyc: warning(/the cause is evaluated but not attached/)
    return n


@error_return(Bad)
def direct_cause(n: int32) -> int32:
    # A bare fallible call as the cause: its error returns after the finally.
    try:
        if n < 0:
            raise ValueError("thrown") from fallible(n)  # tpyc: warning(/the cause is evaluated but not attached/)
    finally:
        print("  direct finally runs")
    return n


def main() -> None:
    try:
        return_tier(-1)
    except PErr as e:
        print("return tier: caught", e.code)
    for n in [1, -1]:
        try:
            try:
                fallible_cause(n)
            except Bad:
                print("fallible cause: Bad")
        except ValueError as e:
            print("fallible cause: caught", e)
    try:
        direct_cause(-1)
    except Bad:
        print("direct fallible cause: Bad")
