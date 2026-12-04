# A deferred sema macro that edits an analyzed statement to bind another
# name binds it without binding facts, as one it adds would: refused.
from latemacro import late_rename


@late_rename
def run() -> None:
    b = [1]
    alias = b
    tmp = [4, 5]  # tpyc: error(/deferred sema macro cannot bind 'b'/)
    alias.append(9)
    print(b, alias, tmp)


def main() -> None:
    run()


main()
