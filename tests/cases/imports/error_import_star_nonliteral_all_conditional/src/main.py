# A star import of a module whose `__all__` is no literal at the copy, copying
# a name its source binds in an `if`, is refused over an earlier binding
# (BUGS.md#import-rebind-conditional-binding-refused).
import a
import b
import seed


def main() -> None:
    print(b.result(), seed.X)


main()
