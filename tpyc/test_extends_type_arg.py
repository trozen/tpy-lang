"""A builtin's declared protocol base (`dict_items[K, V]` is
`Iterable[tuple[K, V]]`) read at its receiver's arguments: a tuple element
is a value position, so a `readonly[...]` over a value type settles to the
type it copies, while one over a reference type stays (it protects the
object the element refers to)."""

from .modules.type_resolution import _resolve_extends_type_arg
from .typesys import INT32, ReadonlyType, TupleType, make_list


def test_value_elements_settle() -> None:
    got = _resolve_extends_type_arg(
        "tuple[K, V]", {"K": ReadonlyType(INT32), "V": ReadonlyType(INT32)})
    assert got == TupleType((INT32, INT32))


def test_reference_element_keeps_readonly() -> None:
    ref = make_list(INT32)
    got = _resolve_extends_type_arg(
        "tuple[K, V]", {"K": ReadonlyType(INT32), "V": ReadonlyType(ref)})
    assert got == TupleType((INT32, ReadonlyType(ref)))


def test_plain_arguments_unchanged() -> None:
    got = _resolve_extends_type_arg("tuple[K, V]", {"K": INT32, "V": INT32})
    assert got == TupleType((INT32, INT32))
