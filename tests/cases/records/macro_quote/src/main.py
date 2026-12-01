# Test quote/add_method_from_source macro APIs.
from tpy import int32
from builder import builder

# A recursive generic alias in the module the macro's added bodies land in.
type Tree[T] = T | list[Tree[T]]

@builder
class Point:
    x: int32
    y: int32

@builder
class Person:
    name: str
    age: int32

def test_basic() -> None:
    p = Point(1, 2)
    print(p.x)
    print(p.y)

def test_setter() -> None:
    p = Point(0, 0)
    p.set_x(10)
    p.set_y(20)
    print(p.x)
    print(p.y)

def test_eq() -> None:
    a = Point(1, 2)
    b = Point(1, 2)
    c = Point(3, 4)
    print(a == b)
    print(a == c)

def test_describe() -> None:
    p = Point(5, 10)
    print(p.describe())
    q = Person("Alice", 30)
    print(q.describe())

def test_reset() -> None:
    p = Point(5, 10)
    p.reset()
    print(p.x)
    print(p.y)

def test_static() -> None:
    print(Point.field_count())
    print(Person.field_count())
    p = Point(1, 2)
    print(p.field_count())

def test_quote_expr() -> None:
    p = Point(5, 10)
    print(p.default_first())
    q = Person("Alice", 30)
    print(q.default_first())

def test_shared_body() -> None:
    # The two methods share one body in the macro's output.
    p = Point(1, 2)
    print("shared:", p.show_int(42))
    print("shared:", p.show_str("hello"))

test_basic()
test_setter()
test_eq()
test_describe()
test_reset()
test_static()
test_quote_expr()
test_shared_body()
print("annotated local:", Point(1, 2).twice_count())  # tpyc: ok
