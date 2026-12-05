# A `for` head over a name a try / suppressing `with` region bound writes the
# one variable declared for it (a read after such a loop: error_ cases).
from typing import Iterator
from tpy import error_return, int32, ReturnException


class Quiet:
    def __enter__(self) -> int:
        return 0

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> bool:
        return True


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def finally_loop(c: bool) -> None:
    # The body and the handler bind x; the finally's head rebinds it.
    try:
        risky(c)
        x = 1
    except ValueError:
        x = 2
    finally:
        for x in [10, 20]:
            pass
    print("finally_loop", x)  # tpyc: ok


def finally_loop_one_arm(c: bool) -> None:
    # Only the body binds x, declared in front of the try: the finally's
    # head writes that variable.
    try:
        risky(c)
        x = 1
    except ValueError:
        pass
    finally:
        for x in [10, 20]:
            print("finally_loop_one_arm", x)  # tpyc: ok


def handler_loop(c: bool) -> None:
    # The body binds x, declared in front of the try (it has a finally); the
    # handler's head rebinds it.
    try:
        x = 1
        risky(c)
    except ValueError:
        for x in [10, 20]:
            print("handler_loop", x)  # tpyc: ok
    finally:
        print("handler_loop finally")


def finally_loop_inner() -> None:
    # A name bound in a loop inside the try has no slot in front of it: the
    # finally's head binds a loop variable of its own.
    try:
        for z in [1, 2]:
            pass
    finally:
        for z in [7, 8]:
            print("finally_loop_inner", z)


def suppressed_loop(c: bool) -> None:
    # The suppressing with's body binds x; the head after it rebinds it.
    with Quiet():
        risky(c)
        x = 1
    for x in [10, 20]:
        print("suppressed_loop", x)  # tpyc: ok


def suppressed_arm_loop(c: bool) -> None:
    # Bound in one `if` arm inside the with: declared in front of the with.
    with Quiet():
        if c:
            x = 1
    for x in [10, 20]:
        print("suppressed_arm_loop", x)  # tpyc: ok


def deleted_loop() -> None:
    # A deleted local's declaration is still in scope for the head.
    x = 1
    del x
    for x in [10, 20]:
        print("deleted_loop", x)  # tpyc: ok


def outer_slot() -> None:
    # Declared before the suppressing with, deleted and rebound in it.
    x = 0
    with Quiet():
        del x
        x = 1
    for x in [10, 20]:
        print("outer_slot", x)  # tpyc: ok


def else_capture(c: bool) -> None:
    # A handler in the loop's `else` ends before the else's own binding: the
    # loop's exit does not count it as the body's delete.
    x = "before"
    for i in [1]:
        if c:
            break
    else:
        try:
            raise ValueError("boom")
        except ValueError as x:
            print("else_capture caught", x)
        x = "after"
    print("else_capture", x)  # tpyc: ok


class Tag:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Normal:
    n: int32

    def __init__(self, tag: Tag) -> None:
        self.n = tag.n

    def __enter__(self) -> int32:
        return self.n

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


def with_target_loop() -> None:
    # A `with` target is declared at its statement: a head after the block
    # writes it, a suppressing manager before it or not.
    with Quiet(), Normal(Tag(2)) as y:
        pass
    for y in [10, 20]:
        print("with_target_loop", y)  # tpyc: ok
    with Normal(Tag(3)) as z:
        pass
    for z in [30, 40]:
        print("with_target_loop scoped", z)  # tpyc: ok
    with Normal(Tag(4)) as w:
        pass
    w = 50
    print("with_target_loop assigned", w)  # tpyc: ok
    # A walrus and a match capture after the block write the target too.
    with Normal(Tag(5)) as v:
        pass
    print("with_target_loop walrus", v := 60)  # tpyc: ok
    with Normal(Tag(6)) as u:
        pass
    match int32(70):
        case u:  # tpyc: ok
            print("with_target_loop match", u)


def param_loop(c: bool, y: int32) -> int:
    # A parameter is declared at the function's entry: the finally's head
    # writes it after the path that deleted it.
    try:
        if c:
            del y
            return 0
    finally:
        for y in [10, 20]:
            print("param_loop", y)  # tpyc: ok
    return 1


def try_else_loop(c: bool) -> None:
    # The try's `else` rebinds the body's name, declared in front of the try.
    try:
        risky(c)
        x = 1
    except ValueError:
        x = 2
    else:
        for x in [10, 20]:
            pass
    print("try_else_loop", x)  # tpyc: ok


def gen_loop(c: bool) -> Iterator[int]:
    # generator: the finally's head rebinds the frame's x.
    try:
        risky(c)
        x = 1
    except ValueError:
        x = 2
    finally:
        for x in [10, 20]:
            pass
    yield x  # tpyc: ok
    yield x + 1


class Runner:
    def run(self, c: bool) -> int:
        # method: a head after a suppressing with.
        with Quiet():
            risky(c)
            x = 1
        total = 0
        for x in [10, 20]:
            total += x  # tpyc: ok
        return total


class Oops(Exception, ReturnException):
    pass


@error_return(Oops)
def error_return_loop(c: bool) -> int:
    # @error_return body: the finally's head rebinds the arms' x.
    try:
        risky(c)
        x = 1
    except ValueError:
        x = 2
    finally:
        for x in [10, 20]:
            pass
    return x  # tpyc: ok


def main() -> None:
    finally_loop(False)
    finally_loop(True)
    finally_loop_one_arm(False)
    finally_loop_one_arm(True)
    handler_loop(False)
    handler_loop(True)
    finally_loop_inner()
    suppressed_loop(False)
    suppressed_loop(True)
    suppressed_arm_loop(False)
    suppressed_arm_loop(True)
    deleted_loop()
    outer_slot()
    try_else_loop(False)
    try_else_loop(True)
    else_capture(True)
    else_capture(False)
    with_target_loop()
    p0 = param_loop(False, 1)
    p1 = param_loop(True, 1)
    print("param_loop", p0, p1)
    print("gen_loop", list(gen_loop(False)), list(gen_loop(True)))
    print("method_loop", Runner().run(False), Runner().run(True))
    try:
        print("error_return_loop", error_return_loop(False),
              error_return_loop(True))
    except Oops:
        print("error_return_loop oops")
