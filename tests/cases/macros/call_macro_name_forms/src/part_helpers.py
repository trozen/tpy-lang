# Emitted helpers: parameters and locals are generated names, caller values
# arrive as arguments, keywords are labelled by a parameter's handle;
# except / raise forms in helper bodies.
from typing import Callable

from tpy import Own, int32
from nm import inc_lambda
from nmb import helper_print, read_b, walrus_header
from nmh import (cached_read, checked, do_raise, exc_built, exc_builtin,
                 exc_dep_name, exc_dep_path, h_roll,
                 inc_fn, kw_call, kw_collision, kw_quote, lend, multi_assign,
                 nested_read, outer_five, read_a, safe_div, sum_pairs)


def apply(f: Callable[[int32], int32], v: int32) -> int32:
    return f(v)


def under_local_print() -> int32:
    print = 42
    # a caller local `print`: the helper's body is module-level code
    return helper_print(3) + print  # tpyc: ok


# a helper call is a resolved call to an ordinary function: MIR covers the
# caller and judges the borrow it returns as it judges a written call's
def lent(xs: list[int32]) -> list[int32]:  # tpyc: mir(covered)
    return lend(xs)


def dangling(x: Own[list[int32]]) -> list[int32]:  # tpyc: warning(/never consumed/)
    return lend(x)  # tpyc: warning(/'x' is created inside 'dangling' and freed when it returns/)


def main() -> None:
    # one body built once, emitted by two calls
    print("helpers cached body", cached_read(), cached_read())  # tpyc: ok
    print("helpers nested def", nested_read())  # tpyc: ok
    # two macro modules each emit a helper named `read`
    print("helpers same name", read_a(), read_b())  # tpyc: ok
    # the helper read as a value
    print("helpers as value", apply(inc_fn(), 41))  # tpyc: ok
    # a lambda built with ast.lambda_, typed by the parameter it lands in
    print("helpers built lambda", apply(inc_lambda(), 41))  # tpyc: ok
    # a refused emission leaves no definition behind
    print("helpers rollback", h_roll())  # tpyc: ok
    flag = False
    if flag:
        print(h_roll())
    # a keyword labelled by the parameter's handle, built and quoted
    print("helpers keyword", kw_call(9), kw_call(10), kw_quote(8))  # tpyc: ok
    print("helpers keyword local", kw_collision())  # tpyc: ok
    print("helpers multi assign", multi_assign())  # tpyc: ok
    print("helpers walrus header", walrus_header(5))  # tpyc: ok
    r = under_local_print()
    print("helpers caller local", r)
    xs: list[tuple[int32, int32]] = [(1, 2), (3, 4)]
    print("helpers unpack loop", sum_pairs(xs))  # tpyc: ok
    print("helpers through a macro", outer_five())  # tpyc: ok
    ys = [1, 2]
    zs = lent(ys)
    zs.append(3)
    print("helpers lend", ys)
    # except / raise forms
    print("helpers except", exc_builtin(), exc_dep_name(), exc_dep_path(),  # tpyc: ok
          exc_built())
    print("helpers raise", checked(3), safe_div(10, 0))  # tpyc: ok
    try:
        do_raise()  # tpyc: ok
    except ValueError:
        print("helpers raise caught")
