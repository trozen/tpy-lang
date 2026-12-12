"""Resolver macro that reads a ResolverArg's TypeInfo, including its
type_args -- exercises TypeInfo.from_tpy_type over a generic whose `N: int`
param binds a plain int (the `TpyType | int` type-arg convention)."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import resolver_macro


@resolver_macro
def describe(ctx, arg):
    t = arg.type
    parts = [str(ta) if isinstance(ta, int) else ta.name for ta in t.type_args]
    return ctx.function("two_int32_8" if parts == ["int32", "8"] else "other")
