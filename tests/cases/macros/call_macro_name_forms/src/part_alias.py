# ctx.builtin in call position names the builtin even where the module
# binds its name by a `type` alias, as the macro's CPython fallback does.
from nmb import call_str

type str = bytes


def main() -> None:
    # `str(...)` built by the macro under a module alias `str`
    print("builtins alias call", call_str(5))  # tpyc: ok
