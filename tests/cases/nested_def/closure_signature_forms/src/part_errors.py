# A nested def inside an `@error_return` function declares no error of its
# own: it hands its plain result to the enclosing function.
from tpy import int32, error_return, ReturnException


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def inner(x: int32) -> int32:
    if x < 0:
        raise Bad
    return x + 1


@error_return(Bad)
def plain_result(x: int32) -> int32:
    # The handler inside the closure takes the error of `inner`.
    def call(y: int32) -> int32:
        try:
            return inner(y)
        except Bad:
            return 7

    if x == 5:
        raise Bad
    return call(x)


@error_return(Bad)
def optional_result(x: int32) -> int32:
    # As above, `inner`'s result converted to the closure's own.
    def call(y: int32) -> int32 | None:
        try:
            return inner(y)
        except Bad:
            return None

    if x == 5:
        raise Bad
    r = call(x)
    return r if r is not None else 70


@error_return(Bad)
def generic_inner[T](x: T, fail: bool) -> int32:
    if fail:
        raise Bad
    return 1


@error_return(Bad)
def generic[T](x: T, fail: bool) -> int32:
    # A closure in a template, printed in the header.
    def call() -> int32:
        try:
            return generic_inner(x, fail)
        except Bad:
            return 7

    return call()


@error_return(Bad)
def bare_return(x: int32, fail: bool) -> int32:
    # A bare `return` of a closure with no result takes nothing from the
    # enclosing function's error.
    seen: list[int32] = []

    def note(y: int32) -> None:
        if y < 0:
            return
        seen.append(y)

    note(x)
    note(-1)
    if fail:
        raise Bad
    return len(seen)


@error_return(Bad)
def inside_try(x: int32) -> int32:
    # A closure defined in a `try` leaves the handler around it live.
    try:
        def call(y: int32) -> int32 | None:
            try:
                return inner(y - 2)
            except Bad:
                return None

        a = call(x)
        print("error inside try", 17 if a is None else a)
        return inner(x) + 10
    except Bad:
        return 81


def main() -> None:
    try:
        print("error plain", plain_result(1), plain_result(-1))
        print("error optional", optional_result(1), optional_result(-1))
        print("error generic", generic("a", False), generic("a", True))
        print("error bare", bare_return(1, False))
        a = inside_try(5)
        b = inside_try(1)
        c = inside_try(-2)
        print("error after closure", a, b, c)
        print(plain_result(5))
    except Bad:
        print("error outer")
