# A finally a handler leaves through binds the function's own variable of the
# handler's `as` name: the capture has a C++ name of its own, so the finally
# copied into the catch at the handler's exit does not write the catch
# parameter.
from tpy import Fn, int32, error_return, ReturnException


class Oops(Exception, ReturnException):
    pass


@error_return(Oops)
def oops(c: bool) -> None:
    if c:
        raise Oops()


def apply(fn: Fn[[int32], int32]) -> int32:
    return fn(1)


def inner_capture() -> None:
    # The finally's own `except ... as x` declares its own catch variable.
    try:
        raise ValueError("one")
    except ValueError as x:
        print("inner_capture handler", x)
        return
    finally:
        try:
            raise ValueError("two")
        except ValueError as x:  # tpyc: ok
            print("inner_capture finally", x)


def loop_only() -> None:
    # A head nothing reads after its loop declares a loop variable of its own.
    try:
        raise ValueError("one")
    except ValueError as x:
        print("loop_only handler", x)
        return
    finally:
        for x in [7, 8]:  # tpyc: ok
            print("loop_only finally", x)


def throw_raise() -> None:
    # A throw-tier raise leaves the handler without running the finally in it.
    try:
        raise ValueError("boom")
    except ValueError as x:
        print("throw_raise handler", x)
        raise KeyError("k")
    finally:
        x = 33  # tpyc: ok
        print("throw_raise finally", x)


def returns_through(c: bool) -> None:
    # throw tier: the handler's return runs the finally inside the catch.
    try:
        if c:
            raise ValueError("boom")
    except ValueError as x:
        print("returns_through handler", x)
        return
    finally:
        x = 33  # tpyc: ok
        print("returns_through finally", x)
    print("returns_through after", x)


def rt_returns_through(c: bool) -> int32:
    # return tier: the handler's capture is the `__err_opt_N` alias.
    try:
        oops(c)
    except Oops as x:
        print("rt_returns_through handler")
        return 1
    finally:
        x = 33  # tpyc: ok
        print("rt_returns_through finally", x)
    return x


@error_return(Oops)
def rt_raise(c: bool) -> None:
    # A raise of the declared error leaves the handler as a return.
    try:
        if c:
            raise ValueError("e")
    except ValueError as x:
        print("rt_raise handler", x)
        raise Oops
    finally:
        x = 33  # tpyc: ok
    print("rt_raise after", x)


def loop_exits() -> None:
    # A continue and a break out of the handler run the finally in it.
    for i in [0, 1]:
        try:
            raise ValueError("v" + str(i))
        except ValueError as x:
            print("loop_exits handler", x)
            if i == 0:
                continue
            break
        finally:
            x = i + 5  # tpyc: ok
            print("loop_exits finally", x)


def head_and_tuple() -> None:
    # A hoisted `for` head and a tuple target in the finally bind the slot.
    try:
        raise ValueError("one")
    except ValueError as x:
        print("head_and_tuple handler", x)
        return
    finally:
        for x in [7, 8]:  # tpyc: ok
            pass
        print("head_and_tuple loop", x)
        x, y = 1, 2  # tpyc: ok
        print("head_and_tuple tuple", x, y)


def handler_reads() -> None:
    # The handler's own reads -- a closure, the finally of a try nested in
    # the handler, copied at the return too -- see the exception; the outer
    # finally sees the function's variable.
    try:
        raise ValueError("cap")
    except ValueError as x:
        n = apply(lambda v: v + len(str(x)))
        print("handler_reads lambda", n)
        try:
            print("handler_reads inner", x)
            return
        finally:
            print("handler_reads inner finally", x)  # tpyc: ok
    finally:
        x = 9
        print("handler_reads finally", x)


def main() -> None:
    inner_capture()
    loop_only()
    try:
        throw_raise()
    except KeyError:
        print("throw_raise caught")
    returns_through(True)
    returns_through(False)
    r1 = rt_returns_through(True)
    r2 = rt_returns_through(False)
    print("rt_returns_through", r1, r2)
    for c in [True, False]:
        try:
            rt_raise(c)
        except Oops:
            print("rt_raise caught")
    loop_exits()
    head_and_tuple()
    handler_reads()
