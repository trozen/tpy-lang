# A module form is only the root of a member access or a method call.
from bm import module_value


def main() -> None:
    print(module_value())  # tpyc: error(/call macro 'module_value' uses module 'bm' as a value; a module form is only the root of a member access or a method call/)


main()
