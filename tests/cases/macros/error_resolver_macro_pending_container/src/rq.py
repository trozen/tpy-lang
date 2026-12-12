__tpy__ = {"mod": "macro"}
# `q_list(xs)`: `sum64(xs)` for a list of int64, `sum32(xs)` otherwise.
from tpyc.macro_api import resolver_macro


@resolver_macro
def q_list(ctx, x):
    if (x.type is not None and x.type.type_args
            and x.type.type_args[0].name == "int64"):
        return ctx.function("sum64")
    return ctx.function("sum32")
