"""What the compiler decided about a program, one small function per fact. The
only part that knows the compiler's classes: the others get THIR types and
plain values, and pass a `Func` or a `Cls` back in without looking inside.

Nothing is worked out here: a fact is the answer of the function that decides
it for real code. One the compiler does not have is a `MissingFact`. Where THIR
has no exact words for the answer, the declaration is left out by `NotSupported`,
never written down as something near it.

  what a parameter is declared as     FunctionInfo.declared_param,
  and whether it is readonly          requirement_declared_params (a protocol's)
  whether the receiver is readonly    declared_readonly, requirement_whole_readonly
  wants the elements handed over      owning_element_slot
  the kind of a type parameter        a value: TypeParamRef.is_value_type, which the
                                      form of a parameter follows, too; an object:
                                      ProtocolChecker.satisfies_bound
  a value type                        is_value_type
  can be copied                       a value: RecordInfo.copy_deleted, as nothing
                                      else is asked where one is read; an object:
                                      SemanticContext.is_type_non_copyable
  has a constructor by default        type_conforms_to_protocol(.., Default)
  what a result refers to             return_borrows_from, element_borrows_from
"""

from __future__ import annotations

from .registered import (
    Cls, Func, Modules, all_classes, all_enums, all_functions, class_id, is_protocol, methods,
    name, refuse_kind,
)
from .types import extends, self_type, type_params
from .functions import (
    binding, is_element_access, is_native, is_noalloc, is_pure, is_same, module, moves_none, params,
    promises, receiver, refuse_form, result, result_from, result_from_elements,
    stores_its_arguments, unchecked,
)
from .classes import (
    carries_ref, class_binding, copyable, fields, has_fields, has_own_defaults, home,
    is_default_constructible, is_fixed_array, is_value, like,
)

__all__ = [
    "Cls", "Func", "Modules", "all_classes", "all_enums", "all_functions", "binding",
    "carries_ref", "class_binding", "class_id", "copyable", "extends", "fields", "has_fields",
    "has_own_defaults", "home", "is_default_constructible", "is_element_access",
    "is_fixed_array", "is_native", "is_noalloc", "is_protocol", "is_pure", "is_same",
    "is_value", "like", "methods", "module", "moves_none", "name", "params", "promises",
    "receiver", "refuse_form", "refuse_kind", "result", "result_from", "result_from_elements",
    "self_type", "stores_its_arguments", "type_params", "unchecked",
]
