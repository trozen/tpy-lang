# A deferred sema macro that edits an analyzed expression into a walrus
# binds a name without binding facts, as a binding statement it adds
# would: refused.
from latemacro import late_walrus


@late_walrus
def run() -> None:
    x = 1
    # The deferred callback turns this argument into `(y := 3)`.
    print(x)  # tpyc: error(/deferred sema macro cannot bind 'y'/)


def main() -> None:
    run()


main()
