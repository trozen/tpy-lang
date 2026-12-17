# sibling_arm_annotation: joins -- a readonly value into a sibling-declared
# Optional in both arm orders, a try whose handlers and else bind one name
# (one handler's `as` name too), a return-tier try with a finally, a test
# with a user `__eq__` (both arms live), and one-character string locals.
from tpy import int32, readonly, error_return, ReturnException
from fixtures import A


def ro_opt(c: bool, ro: readonly[A]) -> int32:
    # the readonly value reaches the Optional declared readonly; read after
    # the join.
    if c:
        p = ro  # tpyc: ok
    else:
        p: readonly[A] | None = None
    return -1 if p is None else p.n


def ro_opt_rev(c: bool, ro: readonly[A]) -> int32:
    # the same, the annotated arm first.
    if not c:
        p: readonly[A] | None = None
    else:
        p = ro  # tpyc: ok
    return -1 if p is None else p.n


def try_as_name(k: int32) -> int32:
    # one handler's `as` name is the local the other handler and the
    # `else` bind; that handler leaves, the others join after the try.
    try:
        if k == 1:
            raise ValueError("v")
        if k == 2:
            raise KeyError("k")
    except ValueError:
        x = 1
    except KeyError as x:
        return -1
    else:
        x = 2
    return x


def try_as_name_rev(k: int32) -> int32:
    # the same, the `as` handler first.
    try:
        if k == 1:
            raise ValueError("v")
        if k == 2:
            raise KeyError("k")
    except KeyError as x:
        return -1
    except ValueError:
        x = 1
    else:
        x = 2
    return x


class Missing(Exception, ReturnException):
    pass


@error_return(Missing)
def lookup(n: int32) -> int32:
    if n == 1:
        raise Missing
    return n


def return_tier(n: int32) -> None:
    # return-tier try: the handler and the `else` bind the name, the finally
    # does not read it, the code after the try does.
    try:
        v = lookup(n)
    except Missing:
        y = 0
    else:
        y = v * 10
    finally:
        print("return_tier finally")
    print("return_tier", y)


class Wild:
    def __eq__(self, other: int32) -> bool:
        return True


def user_eq(w: Wild) -> None:
    # `w == 1 and w == 2` holds under a user `__eq__`: neither arm is dead.
    if w == 1 and w == 2:
        x: float = 2.5
    else:
        x = 1  # tpyc: type(float)
    print("user_eq", x / 2)


def chars(c: bool) -> None:
    # one-character literals: a local reassigned, a local a sibling arm
    # annotates as str.
    k = 'a'
    k = 'b'  # tpyc: ok
    if c:
        y = 'q'  # tpyc: type(StrView)
    else:
        y: str = "z"
    print("chars", k, y)


def main() -> None:
    a = A(5)
    print("ro_opt", ro_opt(True, a), ro_opt(False, a),
          ro_opt_rev(True, a), ro_opt_rev(False, a))
    print("try_as_name", try_as_name(0), try_as_name(1), try_as_name(2),
          try_as_name_rev(0), try_as_name_rev(1), try_as_name_rev(2))
    return_tier(1)
    return_tier(2)
    user_eq(Wild())
    chars(True)
    chars(False)
