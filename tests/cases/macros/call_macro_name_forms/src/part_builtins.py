# ctx.builtin names the builtin whatever the caller binds: a local, a
# parameter, a method or a module function of the builtin's name.
from tpy import int32
from nm import lengths
from nmb import (call_bool, call_enum, call_min, call_range, call_str,
                 count, firstof, is_list, make_dict, make_list, say)


def len(x: list[int32]) -> int32:
    return 17


def shadow_scalars() -> None:
    bool = 99
    str = 98
    min = 97
    # free function: locals named `bool`, `str`, `min`
    print("builtins scalars", call_bool(1), call_str(123), call_min(3, 5),  # tpyc: ok
          bool, str, min)


def shadow_containers() -> None:
    list = 99
    dict = 98
    d: dict[str, int32] = make_dict()  # tpyc: ok
    # locals named `list` and `dict`
    print("builtins containers", make_list([1, 2]), d, list)  # tpyc: ok


def shadow_iteration() -> None:
    range = 99
    enumerate = 98
    # comprehensions over locals named `range` and `enumerate`
    print("builtins iteration", call_range(), call_enum([10, 20]), range,  # tpyc: ok
          enumerate)


def param_len(len: int32) -> None:
    ys = [1, 2]
    # a parameter `len`, the call inside a comprehension
    print("builtins param", [count(ys) + x for x in [0, 1]], len)  # tpyc: ok


class Doc:
    def print(self, x: int32) -> None:
        pass

    def len(self) -> int32:
        return 99

    def run(self) -> None:
        ys = [1, 2]
        # method: the class binds `print` and `len`
        say("builtins method")  # tpyc: ok
        print("builtins method len", count(ys))  # tpyc: ok


def local_elsewhere() -> int32:
    print: int32 = 1
    return print


def ident(x: list[int32]) -> list[int32]:
    return x


def main() -> None:
    shadow_scalars()
    shadow_containers()
    shadow_iteration()
    param_len(7)
    Doc().run()
    local_elsewhere()
    xs = [1, 2]
    # the module defines `len`; a clone's callee replaced by the builtin
    print("builtins module len", count(xs), is_list(xs), lengths(ident(xs)),  # tpyc: ok
          len(xs))
    x: int32 = 21
    print("builtins builders", firstof(x * 2))  # tpyc: ok
