# A deferred sema macro runs after the body is analyzed, so a name binding
# it adds would have no binding facts: refused.
from latemacro import late_assign


@late_assign
def run() -> None:  # tpyc: error(/deferred sema macro cannot bind 'b'/)
    b = [1]
    c = [2, 3]
    c.append(4)
    print(b, c)


def main() -> None:
    run()


main()
