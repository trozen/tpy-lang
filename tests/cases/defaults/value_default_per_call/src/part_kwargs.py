# Keyword arguments built into an imported `**kw: Unpack[TD]` TypedDict
# whose name, here, is the builtin `ValueError`.
import kwargs_api


def main() -> None:
    # The call constructs `kwargs_api.ValueError`, not the builtin.
    print("kwargs", kwargs_api.run(a=7))  # tpyc: ok
