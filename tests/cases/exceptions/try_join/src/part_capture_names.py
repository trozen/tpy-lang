# A handler's `as` capture is declared under a C++ name of its own: every
# read and write of it in the handler spells that name, which no user name,
# no other capture and no inner binding of the same Python name shares.
from tpy import Fn, copy, int32, error_return, ReturnException


class Err(Exception, ReturnException):
    n: int32

    def __init__(self, n: int32) -> None:
        super().__init__()
        self.n = n


@error_return(Err)
def fail(n: int32) -> None:
    raise Err(n)


def apply(fn: Fn[[int32], int32]) -> int32:
    return fn(1)


def nested_def_read() -> None:
    # A nested def in the handler captures the exception.
    try:
        raise ValueError("caught")
    except ValueError as x:
        def text() -> str:
            return str(x)  # tpyc: ok
        print("nested_def_read", text())


def isinstance_read() -> None:
    # return tier: an isinstance test of the capture reads the alias.
    try:
        fail(3)
    except Err as x:
        if isinstance(x, Err):  # tpyc: ok
            print("isinstance_read", x.n)


def nested_same_name(c: bool) -> int:
    # An inner capture of the same name returns through the outer finally,
    # which writes the function's `x`, not either exception.
    x = 0
    try:
        raise ValueError("outer")
    except ValueError as x:
        try:
            raise ValueError("inner")
        except ValueError as x:
            print("nested_same_name inner", x)
            if c:
                return 1
        print("nested_same_name after inner")
        return 2
    finally:
        x = 5  # tpyc: ok
        print("nested_same_name finally", x)
    return 3


def suffix_names() -> None:
    # Captures named `x`, `x2` and again `x`, nested: three distinct names.
    try:
        raise ValueError("outer")
    except ValueError as x:
        try:
            raise ValueError("middle")
        except ValueError as x2:
            try:
                raise ValueError("inner")
            except ValueError as x:
                print("suffix_names", x2, x)  # tpyc: ok


def user_spelling(__exc_x: str) -> None:
    # A parameter, a local and a nested def's local spelled like a generated
    # name stay the user's.
    __exc_e = "local"
    try:
        raise ValueError("caught")
    except ValueError as x:
        print("user_spelling param", __exc_x, x)  # tpyc: ok
    try:
        raise ValueError("caught")
    except ValueError as e:
        print("user_spelling local", __exc_e, e)  # tpyc: ok
    try:
        raise ValueError("caught")
    except ValueError as y:
        def show() -> None:
            __exc_y = "nested"
            print("user_spelling nested", y, __exc_y)  # tpyc: ok
        show()


def inner_rebinds() -> None:
    # A lambda parameter, a comprehension variable and a nested def's
    # parameter of the capture's name are bindings of their own.
    try:
        raise ValueError("boom")
    except ValueError as e:
        print("inner_rebinds lambda", apply(lambda e: e + 1))
        print("inner_rebinds comp", [e * 2 for e in range(3)])

        def inner(e: int32) -> int32:
            return e + 10
        print("inner_rebinds def", inner(5), e)


def match_capture(x: Err, other: Err) -> None:
    # return tier: a match capture of the handler's name writes the alias,
    # not the same-named parameter.
    x.n = 11
    try:
        fail(3)
    except Err as x:
        match other:
            case x:  # tpyc: ok
                print("match_capture arm", x.n)
        print("match_capture after", x.n)


def walrus_write() -> None:
    # return tier: a walrus rebinding the capture writes the alias.
    try:
        fail(3)
    except Err as x:
        if (x := Err(7)).n == 7:  # tpyc: ok
            print("walrus_write", x.n)


def generic_fn[__exc_x](v: __exc_x) -> __exc_x:
    # The capture's C++ name avoids the function's type parameter.
    try:
        raise ValueError("boom")
    except ValueError as x:
        print("generic_fn", x)  # tpyc: ok
    return v


class GenericCls[__exc_x]:
    # ... and the class's.
    val: __exc_x

    def __init__(self, val: __exc_x) -> None:
        self.val = copy(val)

    def go(self) -> __exc_x:
        try:
            raise ValueError("boom")
        except ValueError as x:
            print("generic_cls", x)  # tpyc: ok
        return self.val


# A plain `x = ...`, a tuple target or a `for x` head rebinding the capture
# inside the handler does not compile yet: BUGS.md#except-capture-field-assign-const
# (the const catch parameter) and BUGS.md#for-head-rebind-of-reference-local-rejected.


def main() -> None:
    nested_def_read()
    isinstance_read()
    n1 = nested_same_name(True)
    n2 = nested_same_name(False)
    print("nested_same_name", n1, n2)
    suffix_names()
    user_spelling("param")
    inner_rebinds()
    before = Err(1)
    match_capture(before, Err(7))
    print("match_capture caller", before.n)
    walrus_write()
    g1 = generic_fn(13)
    g2 = GenericCls(14).go()
    print("generic results", g1, g2)
