# A later import rebinding the name a relative from-list bound to a
# submodule is refused (BUGS.md#import-rebinds-module-name-refused).
import p.user


def main() -> None:
    p.user.main()


main()
