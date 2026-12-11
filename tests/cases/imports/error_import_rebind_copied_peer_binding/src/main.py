# A module that imported the class a cycle peer holds, and then imports the
# name from that peer, is refused: TPy reads the peer's later class
# (BUGS.md#import-rebinds-module-name-refused).
import a
import b


def main() -> None:
    print(b.get())


main()
