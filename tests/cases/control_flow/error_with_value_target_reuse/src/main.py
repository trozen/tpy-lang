# The same `with ... as` target name reused for a VALUE (non-record) enter
# result: the already-declared arm has no render for that slot.
# The second `with Seven() as x:` rejects -- a current limitation,
# BUGS.md#with-existing-scalar-target-rejected.
class Seven:
    def __enter__(self) -> int:
        return 7

    def __exit__(self, t: None, v: None, tb: None) -> None:
        pass


def run() -> None:
    with Seven() as x:
        print(x)
    with Seven() as x:  # tpyc: error(/a `with` target that writes 'x', a variable another statement declares, is not yet supported/)
        print(x)


def main() -> None:
    run()


main()
