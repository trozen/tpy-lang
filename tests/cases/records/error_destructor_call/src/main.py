# Tests error: __del__ called by hand. Beside it, what is no such call:
# super().__del__() at the end of a child's __del__, and a Callable field of
# that name.

from typing import Callable


class Resource:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        print("del", self.name)


class Child(Resource):
    def __del__(self) -> None:
        print("child")
        super().__del__()


class Hook:
    __del__: Callable[[], None]

    def __init__(self, f: Callable[[], None]) -> None:
        self.__del__ = f


class Holder:
    held: Child

    def __init__(self) -> None:
        self.held = Child("held")


def release(h: Holder | None) -> None:
    if h is not None:
        # The receiver is a field behind a narrowed Optional.
        h.held.__del__()  # tpyc: error(/'__del__' cannot be called directly/)


def called() -> None:
    print("called field")


def main() -> None:
    hook = Hook(called)
    hook.__del__()  # the field's value is called, no method
    release(Holder())


main()
