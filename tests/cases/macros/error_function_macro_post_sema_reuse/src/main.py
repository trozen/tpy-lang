# A deferred sema macro that places an analyzed binding statement a second
# time binds the name again without binding facts for that position: refused.
from latemacro import late_reuse


@late_reuse
def run() -> None:
    x = 1  # tpyc: error(/deferred sema macro cannot bind 'x'/)
    x += 2
    print(x)


def main() -> None:
    run()


main()
