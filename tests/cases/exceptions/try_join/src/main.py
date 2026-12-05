# A try joins its arms (body then else, each handler) as an `if` does: a name
# is assigned after it iff every continuing arm bound it, one declaration.
import part_capture_names
import part_finally_capture
import part_loop_rebind
import part_positions
import part_resumable
import part_return
import part_scoping


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def else_bound(d: int) -> None:
    # throw tier: the handler leaves, so the else binding reaches the read.
    try:
        q = 100 // d
    except ZeroDivisionError:
        print("else_bound left")
        return
    else:
        y = q + 3
    print("else_bound read", y)  # tpyc: ok


def handlers_and_else(c: bool) -> None:
    # throw tier: the handler and the else together bind the name first.
    try:
        risky(c)
    except ValueError:
        y = 1
    else:
        y = 2
    print("handlers_and_else read", y)  # tpyc: ok


def body_and_handler(c: bool) -> None:
    # throw tier: the body and the handler bind the name first.
    try:
        risky(c)
        z = 10
    except ValueError:
        z = 20
    print("body_and_handler read", z)  # tpyc: ok


def finally_rebinds(c: bool) -> None:
    # The finally's own binding is what the code after the try reads.
    try:
        risky(c)
    except ValueError:
        x = 1
    else:
        x = 2
    finally:
        x = 3
        print("finally_rebinds fin", x)  # tpyc: ok
    print("finally_rebinds after", x)  # tpyc: ok


def loop_in_body(c: bool) -> None:
    # A loop in the try body binds the name, the handler binds it too.
    try:
        for x in [4, 5]:
            risky(c)
    except ValueError:
        x = 1
    print("loop_in_body read", x)  # tpyc: ok


def as_over_arm_name(k: int) -> int:
    # The `as` name is the handler's own; the else binds the function local.
    try:
        if k == 1:
            raise ValueError("v")
    except ValueError as x:
        print("as_over_arm_name caught", x)
        return -1
    else:
        x = 2
    return x  # tpyc: ok


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def reference_join(c: bool, a: Box, b: Box) -> None:
    # Both arms bind a reference to existing storage: the joined name still
    # aliases it, so a mutation after the try is seen through the argument.
    try:
        risky(c)
        r = a
    except ValueError:
        r = b
    r.n += 100  # tpyc: ok
    print("reference_join", a.n, b.n)


# Module level: the joined name is a module global.
try:
    risky(False)
    mod_x = 1
except ValueError:
    mod_x = 2
else:
    mod_y = 7
    print("module else", mod_y)  # tpyc: ok
print("module read", mod_x)  # tpyc: ok

# Module level: a head over a deleted global writes the global, which a
# function then reads.
mod_loop = 3
del mod_loop
for mod_loop in [7, 8]:
    pass


def show_mod_loop() -> None:
    print("module loop", mod_loop)  # tpyc: ok


def boom() -> None:
    raise ValueError("boom")


# Module level: a handler's `as` over a global, bound again after the
# handler, which a function then reads.
mod_e = ValueError("before")
try:
    boom()
except ValueError as mod_e:
    print("module capture in", mod_e)  # tpyc: ok
mod_e = ValueError("after")


def show_mod_e() -> None:
    print("module capture after", mod_e)  # tpyc: ok


def main() -> None:
    show_mod_loop()
    show_mod_e()
    else_bound(5)
    else_bound(0)
    handlers_and_else(True)
    handlers_and_else(False)
    body_and_handler(True)
    body_and_handler(False)
    finally_rebinds(True)
    finally_rebinds(False)
    loop_in_body(True)
    loop_in_body(False)
    r0 = as_over_arm_name(0)
    r1 = as_over_arm_name(1)
    print("as_over_arm_name", r0, r1)
    a = Box(1)
    b = Box(2)
    reference_join(True, a, b)
    reference_join(False, a, b)
    part_positions.main()
    part_return.main()
    part_scoping.main()
    part_resumable.main()
    part_loop_rebind.main()
    part_finally_capture.main()
    part_capture_names.main()


main()
