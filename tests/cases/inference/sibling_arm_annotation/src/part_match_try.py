# sibling_arm_annotation: match cases (one binding in a guard walrus) and a
# try's handlers / else, including names they first-bind that are read
# after the statement or rebound in its finally.
from tpy import int32


def match_case(k: int32) -> None:
    # match case: one case stores, the other declares the float.
    match k:
        case 1:
            x = 3  # tpyc: type(float)
        case _:
            x: float = 0.5
    print("match", x / 2)


def match_guard_walrus(c: bool, k: int32) -> None:
    # A guard walrus stores into the float a sibling `if` arm declares.
    if c:
        y: float = 0.5
    else:
        match k:
            case 1 if (y := 7) > 5:  # tpyc: ok
                pass
            case _:
                y = 1
    print("guard", y / 2)


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def try_handler_else(c: bool) -> None:
    # A handler declares the float, the `else` stores into it; read after.
    try:
        risky(c)
    except ValueError:
        z: float = 0.5
    else:
        z = 3  # tpyc: type(float)
    print("try", z / 2)


def try_else_only(d: int32) -> None:
    # The `else` first-binds a name every surviving path binds (the
    # handler returns), so it is readable after the try.
    try:
        q = 100 // d
    except ZeroDivisionError:
        return
    else:
        y = q + 1
    print("try_else", y)


def try_handlers_plain(c: bool) -> None:
    # No annotation: the handler and the `else` both bind the name.
    try:
        risky(c)
    except ValueError:
        w = 1
    else:
        w = 2
    print("try_plain", w)


def try_finally_rebind(c: bool) -> int32:
    # A finally that rebinds the handler / else first binding, with no
    # `del`: the name is bound after the try on the normal path.
    try:
        risky(c)
    except ValueError:
        r = 1
    else:
        r = 2
    finally:
        r = 3
    return r


def try_finally_rebind_arm(c: bool) -> int32:
    # The same rebind in one arm of the finally: the handler / else binding
    # still holds after the try where the arm does not run.
    try:
        risky(c)
    except ValueError:
        r = 1
    else:
        r = 2
    finally:
        if c:
            r = 4
    return r


def main() -> None:
    match_case(1)
    match_case(2)
    match_guard_walrus(True, 1)
    match_guard_walrus(False, 1)
    match_guard_walrus(False, 2)
    try_handler_else(True)
    try_handler_else(False)
    try_else_only(5)
    try_else_only(0)
    try_handlers_plain(True)
    try_handlers_plain(False)
    for c in [True, False]:
        print("try_finally_rebind", try_finally_rebind(c),
              try_finally_rebind_arm(c))
