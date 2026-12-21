# More bodies of a nested def inside an `@error_return` function: what it
# captures, hands back and handles.
from tpy import int32, error_return, ReturnException
from fixtures import P
from part_errors import Bad, inner


class Worse(Exception, ReturnException):
    pass


@error_return(Bad)
def check(x: int32) -> None:
    if x < 0:
        raise Bad


@error_return(Bad)
def label(x: int32) -> str:
    if x < 0:
        raise Bad
    return f"ok {x}"


@error_return(Bad)
def pick(p: P, fail: bool) -> P:
    if fail:
        raise Bad
    return p


def describe(e: Bad) -> str:
    return f"[{e}]"


class Counter:
    seen: int32

    def __init__(self) -> None:
        self.seen = 0

    @error_return(Bad)
    def run(self, x: int32) -> int32:
        # The closure captures the receiver.
        def call(y: int32) -> int32:
            self.seen += 1
            try:
                return inner(y) + self.seen
            except Bad:
                self.seen += 10
                return self.seen

        if x == 5:
            raise Bad
        return call(x)


@error_return(Bad)
def passed(x: int32) -> int32:
    # The enclosing function still hands on a call's error.
    def call(y: int32) -> int32:
        try:
            return inner(y)
        except Bad:
            return 7

    handled = call(x)
    print("error passed", handled)
    return inner(x)


@error_return(Bad)
def void_outer(x: int32, seen: list[int32]) -> None:
    def call(y: int32) -> None:
        try:
            check(y)
            seen.append(y)
            check(y - 3)
            return
        except Bad:
            seen.append(0)

    call(x)
    check(x)


@error_return(Bad)
def bound(x: int32) -> str:
    # The handler reads the error.
    def call(y: int32) -> str:
        try:
            return f"{inner(y)}"
        except Bad as e:
            return f"caught {describe(e)}"

    if x == 5:
        raise Bad
    return call(x)


@error_return(Worse)
def other_error(x: int32) -> int32:
    # The closure handles an error the enclosing function does not declare.
    def call(y: int32) -> int32:
        try:
            return inner(y)
        except Bad:
            return 7

    if x == 5:
        raise Worse
    return call(x)


@error_return(Bad)
def text(x: int32) -> str:
    # A `str` result, owned by the call it is returned from.
    def call(y: int32) -> str:
        try:
            return label(y)
        except Bad:
            return "low"

    if x == 5:
        raise Bad
    return call(x)


@error_return(Bad)
def record(p: P, spare: P, fail: bool) -> int32:
    # A record bound from the call and lent on is the caller's own.
    def call(q: P, other: P) -> P:
        try:
            r = pick(q, fail)
            r.n += 1
            return r
        except Bad:
            return other

    call(p, spare).n += 100
    check(p.n)
    return p.n


def main() -> None:
    c = Counter()
    seen: list[int32] = []
    p = P(1)
    spare = P(3)
    try:
        print("error method", c.run(1), c.run(-1), c.seen)
        void_outer(3, seen)
        print("error bound", bound(1), bound(-1))
        print("error text", text(1), text(-1))
        print("error record", record(p, spare, False), record(p, spare, True), p.n, spare.n)
        n = passed(1)
        print("error passed on", n)
        passed(-1)
    except Bad:
        print("error passed out")
    try:
        void_outer(-1, seen)
    except Bad:
        print("error void", seen)
    try:
        print("error other", other_error(1), other_error(-1))
        other_error(5)
    except Worse:
        print("error other out")
