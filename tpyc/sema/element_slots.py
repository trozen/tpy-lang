"""The element slot each element of a container literal or comprehension
fills: the one answer takings (what a place does with its value) and the
settled types (`settled`) read."""

from __future__ import annotations

from ..type_def_registry import is_array, is_dict, is_list, is_set, is_span
from ..typesys import ListRepeatType, OwnType, TpyType, unwrap_qualifiers

# The type argument of the container a literal's or comprehension's
# expression field fills.
ELEMENT_ARG = {"elements": 0, "element_expr": 0, "keys": 0, "key_expr": 0,
               "values": 1, "value_expr": 1}


def element_slot(built: TpyType | None, role: tuple) -> TpyType | None:
    """The element slot the place at `role` of a literal or comprehension
    building `built` fills (an owning one, but a view's element); None for
    any other place."""
    k = ELEMENT_ARG.get(role[0])
    if k is None or built is None:
        return None
    built = unwrap_qualifiers(built)
    if isinstance(built, ListRepeatType):
        return OwnType(built.element_type) if k == 0 else None
    if is_span(built) and built.type_args:
        # A view holds its elements where they live: it owns none.
        return built.type_args[0] if k == 0 else None
    if is_array(built):
        return OwnType(built.type_args[0])
    if not (is_list(built) or is_dict(built) or is_set(built)):
        return None
    return OwnType(built.type_args[k])
