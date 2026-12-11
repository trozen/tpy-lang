# A cycle peer's `X | None` over a None-holding alias recursive through a
# class answers the same in either module order (twin: _a).
import z
import b


def main() -> None:
    print(b.run())


main()
