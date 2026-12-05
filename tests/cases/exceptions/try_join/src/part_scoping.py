# A handler, a finally and the code after a suppressing `with` see names bound
# before the region; an `except ... as` name shadows a local for its handler.


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def as_shadow(c: bool) -> None:
    # The handler's `as e` shadows the local `e`; past the try a path that
    # ran the handler has no `e`, so the read rebinds it first.
    e = "before"
    try:
        risky(c)
    except ValueError as e:
        print("as handler", e)
    e = "rebound"
    print("as after", e)


def as_twice(c: bool) -> None:
    # Two sequential trys capture the same name, then a loop rebinds it.
    try:
        risky(c)
    except ValueError as err:
        print("as first", err)
    try:
        risky(not c)
    except ValueError as err:
        print("as second", err)
    for err in ["x", "y"]:
        print("as loop", err)


def before_region(c: bool) -> None:
    # Bound before the try: the handler and the finally may read it.
    n = 1
    try:
        n = 2
        risky(c)
        n = 3
    except ValueError:
        print("pre handler", n)  # tpyc: ok
    finally:
        print("pre fin", n)  # tpyc: ok
    print("pre after", n)


def finally_assigns(c: bool) -> None:
    # The finally binds the name first; the code after the try reads it.
    try:
        risky(c)
    except ValueError:
        print("fa handler")
    finally:
        tag = "done"
    print("fa after", tag)  # tpyc: ok


def finally_deletes(c: bool) -> None:
    # The finally deletes a name bound before the try; the code after binds
    # it again before reading.
    k = 5
    try:
        risky(c)
    except ValueError:
        k = 6
    finally:
        print("fd fin", k)
        del k
    k = 7
    print("fd after", k)


def loop_credit_finally() -> None:
    # A loop target, and a local a loop body binds, read in the try body are
    # still assigned in the finally.
    for x in [1, 2]:
        y = x * 10
    try:
        print("loop_credit_finally body", x, y)
    finally:
        print("loop_credit_finally fin", x, y)  # tpyc: ok


def loop_credit_rebound(c: bool) -> None:
    # A loop target the try body binds again: the finally reads either value.
    for x in [1, 2]:
        pass
    try:
        if c:
            raise ValueError("e")
        x = 10
    except ValueError:
        pass
    finally:
        print("loop_credit_rebound fin", x)  # tpyc: ok


def nonlocal_after_loop(c: bool) -> None:
    # A closure may write, then read, a `nonlocal` local a finally's loop
    # rebinds after a path that deleted it: the binding exists, though not
    # on every path.
    y = 3
    try:
        if c:
            del y
            return
    finally:
        for y in [10]:
            pass

        def setter() -> None:
            nonlocal y  # tpyc: ok
            y = 12
            print("nonlocal_after_loop", y)
        setter()


def nonlocal_loop_head(c: bool) -> None:
    # The closure's own `for` head over its `nonlocal` name assigns the
    # enclosing variable.
    y = 3
    try:
        if c:
            del y
            return
    finally:
        for y in [10]:
            pass

        def setter() -> None:
            nonlocal y
            for y in [12]:  # tpyc: ok
                print("nonlocal_loop_head", y)
        setter()


def nonlocal_genexpr_writer(c: bool) -> None:
    # A generator expression in the closure that only writes the `nonlocal`
    # name (a walrus) reads no value of it.
    y = 3
    try:
        if c:
            del y
            return
    finally:
        for y in [10]:
            pass

        def setter() -> None:
            nonlocal y
            print("nonlocal_genexpr_writer", sum((y := i) for i in range(3)))  # tpyc: ok
            y = 71
            print("nonlocal_genexpr_writer", y)
        setter()


def nonlocal_declared_not_assigned(c: bool) -> None:
    # A name declared where the def is written, though not assigned on every
    # path -- a bare annotation, a `del` -- may be written through `nonlocal`.
    n: int
    if c:
        n = 5
    k = 1
    del k

    def setter() -> None:
        nonlocal n, k  # tpyc: ok
        n = 7
        k = 8
        print("nonlocal_declared", n, k)
    setter()


class Quiet:
    def __enter__(self) -> None:
        pass

    def __exit__(self, a, b, c) -> bool:
        return True


def suppressed(c: bool) -> None:
    # Bound before the suppressing `with`: read after it on both paths.
    s = "pre"
    with Quiet():
        risky(c)
        s = "body"
    print("with", s)  # tpyc: ok


def loop_credit_with() -> None:
    # A loop target read in a suppressing `with` is still assigned after it.
    for x in [1, 2]:
        pass
    with Quiet():
        print("loop_credit_with body", x)
    print("loop_credit_with after", x)  # tpyc: ok


def dead_region_try(c: bool) -> int:
    # A try after a return is unreachable: it does not revive its `if` arm,
    # so the `else` arm's binding is what reaches the read.
    if c:
        return 42
        try:
            print("dead_region_try unreachable")
        except ValueError:
            pass
    else:
        x = 7
    return x  # tpyc: ok


def dead_region_loop(c: bool) -> int:
    # Nor does a loop's `break` inside an unreachable finally / suppressing
    # with.
    if c:
        return 42
        try:
            for i in [1]:
                break
        finally:
            print("dead_region_loop unreachable")
        with Quiet():
            for n in [4]:
                break
    else:
        x = 7
    return x  # tpyc: ok


def main() -> None:
    as_shadow(True)
    as_shadow(False)
    as_twice(True)
    before_region(True)
    before_region(False)
    finally_assigns(True)
    finally_assigns(False)
    finally_deletes(True)
    finally_deletes(False)
    suppressed(True)
    suppressed(False)
    loop_credit_finally()
    loop_credit_rebound(False)
    loop_credit_rebound(True)
    loop_credit_with()
    nonlocal_after_loop(False)
    nonlocal_after_loop(True)
    nonlocal_loop_head(False)
    nonlocal_genexpr_writer(False)
    nonlocal_declared_not_assigned(False)
    nonlocal_declared_not_assigned(True)
    print("dead_region_try", dead_region_try(False), dead_region_try(True))
    print("dead_region_loop", dead_region_loop(False), dead_region_loop(True))
