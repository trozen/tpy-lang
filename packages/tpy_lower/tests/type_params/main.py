from typing import Iterable, Iterator, Protocol, Sequence
from tpy import (
    Equatable, Own, ReferenceType, Span, SpanIter, ValueType, int32, nocopy, pure, readonly,
)
from tpy.extern import native

class AnyValue(ValueType, Protocol):
    def area(self) -> int32: ...

class AnyObject(ReferenceType, Protocol):
    def area(self) -> int32: ...

class Gives[T](Protocol):
    @readonly
    def __iter__(self) -> Iterator[T]: ...
    @readonly
    def __len__(self) -> int32: ...

class Uses[T](Protocol):
    def use(self, x: T) -> int32: ...

class Box[T]:
    v: list[T]
    def __init__(self) -> None:
        self.v = []

class Object:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    @readonly
    def area(self) -> int32:
        return self.n
    @readonly
    def __eq__(self, o: "Object") -> bool:
        return self.n == o.n

class Number(ValueType):
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    @readonly
    def area(self) -> int32:
        return self.n
    @readonly
    def __eq__(self, o: "Number") -> bool:
        return self.n == o.n

class User:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    def use(self, x: Own[Object]) -> int32:
        self.n = x.n
        return x.n

def as_value[V: ValueType](x: V) -> None:
    pass

def as_object[V: ReferenceType](x: V) -> None:
    pass

def subject_free[T](x: T) -> T:
    pass
    return x

def subject_value[T: ValueType](x: T) -> T:
    pass
    return x

def subject_object[T: ReferenceType](x: T) -> T:
    as_object(x)
    return x

def subject_sub_value[T: AnyValue](x: T) -> T:
    pass
    return x

def subject_sub_object[T: AnyObject](x: T) -> T:
    as_object(x)
    return x

def subject_as_value[S: ValueType, T: S](x: T, s: S) -> T:
    pass
    return x

def subject_as_object[S: ReferenceType, T: S](x: T, s: S) -> T:
    as_object(x)
    return x

class C_own_value[S: ValueType]:
    def __init__(self) -> None:
        pass
    def subject_own_value[T: S](self, x: T, s: S) -> T:
        pass
        return x

class C_own_object[S: ReferenceType]:
    def __init__(self) -> None:
        pass
    def subject_own_object[T: S](self, x: T, s: S) -> T:
        as_object(x)
        return x

class C_own_sub_value[S: AnyValue]:
    def __init__(self) -> None:
        pass
    def subject_own_sub_value[T: S](self, x: T, s: S) -> T:
        pass
        return x

class C_again_value[T: ValueType]:
    def __init__(self) -> None:
        pass
    def subject_again_value[T: Equatable](self, x: T) -> T:
        pass
        return x

class C_again_object[T: ReferenceType]:
    def __init__(self) -> None:
        pass
    def subject_again_object[T: Equatable](self, x: T) -> T:
        pass
        return x

class C_again_free[T]:
    def __init__(self) -> None:
        pass
    def subject_again_free[T: ValueType](self, x: T) -> T:
        pass
        return x

class C_again_sub_value[T: AnyValue]:
    def __init__(self) -> None:
        pass
    def subject_again_sub_value[T: Equatable](self, x: T) -> T:
        pass
        return x

def give_free_Object(a: Object) -> None:
    r = subject_free(a)

def give_free_Number(a: Number) -> None:
    r = subject_free(a)

def give_value_Number(a: Number) -> None:
    r = subject_value(a)

def give_object_Object(a: Object) -> None:
    r = subject_object(a)

def give_sub_value_Object(a: Object) -> None:
    r = subject_sub_value(a)

def give_sub_value_Number(a: Number) -> None:
    r = subject_sub_value(a)

def give_sub_object_Object(a: Object) -> None:
    r = subject_sub_object(a)

def give_sub_object_Number(a: Number) -> None:
    r = subject_sub_object(a)

def give_as_value_Number(a: Number) -> None:
    r = subject_as_value(a, a)

def give_as_object_Object(a: Object) -> None:
    r = subject_as_object(a, a)

def give_own_value_Number(c: C_own_value[Number], a: Number) -> None:
    r = c.subject_own_value(a, a)

def give_own_object_Object(c: C_own_object[Object], a: Object) -> None:
    r = c.subject_own_object(a, a)

def give_own_sub_value_Object(c: C_own_sub_value[Object], a: Object) -> None:
    r = c.subject_own_sub_value(a, a)

def give_own_sub_value_Number(c: C_own_sub_value[Number], a: Number) -> None:
    r = c.subject_own_sub_value(a, a)

def give_again_value_Number(c: C_again_value[Number], a: Number) -> None:
    r = c.subject_again_value(a)

def give_again_object_Object(c: C_again_object[Object], a: Object) -> None:
    r = c.subject_again_object(a)

def give_again_free_Number(c: C_again_free[Number], a: Number) -> None:
    r = c.subject_again_free(a)

def give_again_sub_value_Object(c: C_again_sub_value[Object], a: Object) -> None:
    r = c.subject_again_sub_value(a)

def give_again_sub_value_Number(c: C_again_sub_value[Number], a: Number) -> None:
    r = c.subject_again_sub_value(a)
