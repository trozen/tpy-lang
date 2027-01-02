"""What the compiler decided about a program, one small function per fact. The
only part that knows the compiler's classes: the others get THIR types and
plain values, and pass a `Func` or a `Cls` back in without looking inside.

Nothing is worked out here but the value of a constant (`constant`): a fact is
the answer of the function that decides it for real code. One the compiler does
not have is a `MissingFact`. Where THIR has no exact words for the answer, the
declaration is left out by `NotSupported`, never written down as something near
it.

  what a parameter is declared as     FunctionInfo.declared_param,
  and whether it is readonly          requirement_declared_params (a protocol's)
  whether the receiver is readonly    declared_readonly, requirement_whole_readonly
  wants the elements handed over      owning_element_slot
  the kind of a type parameter        a value: TypeParamRef.is_value_type, which the
                                      form of a parameter follows, too; an object:
                                      ProtocolChecker.satisfies_bound
  a value type                        is_value_type
  can be copied                       RecordInfo.is_nocopy; nocopy_params for the type
                                      parameters that have to be copyable for it
  has a constructor by default        type_conforms_to_protocol(.., Default)
  what a result refers to             return_borrows_from, element_borrows_from
  what a result may take over         adopted_params

Of a body:
  the type of an expression           settled.expr_type; operand_types for the literals
                                      that a comparison has on its sides
  the type of a variable              declared_bound_type; settled_decl_type where a
                                      statement gives it one
  what an operator, a comparison      resolved_binop, resolved_unaryop; the record
  runs                                of the comparison in ctx.operations
  a conversion of a number            TpyCoerce; TpyAugAssign.stored_value for `x += v`
  whether a divisor can be 0          TpyBinOp.divisor_non_zero
  what a call gives each parameter    TpyCall.binding, resolved_function_info
  whether a call converts a number    the `__init__` it resolved to, and its type
  whether a loop counts numbers       SemanticContext.calls_builtin; TpyForEach.elem_type
  how the truth of an object is       TpyExpr.truth_test
  found out
  what `a[k]` runs                    TpySubscript.dunders
  what an import runs                 ModuleInfo.init_calls
  whether an object is new, moved,    TpyModule.takings, by the place that gets it
  copied or shared
  the default of a parameter or a     judged_of
  field
  what a class or a constant starts   FieldInfo.default_expr, TpyVarDecl.init
  with
  which constant a name means         TpyName.default_referent, symbol_binding.lookup_imported and
                                      resolve_definer; class_constant_owner, module_var_access

The tree itself is the parser's (`syntax`): the bodies are matched against it.
"""

from __future__ import annotations

from tpyc.typesys import FunctionInfo, TpyType

from . import syntax
from .bodies import (
    Answer, Call, Code, File, Picked, arguments, body, by_definition, callee, classes_of,
    compared, constant, constants_of, converted, counted, default_of, entry, expression_type,
    for_readonly, functions_of, global_of, imported_names, imported_variables, is_call, is_named,
    is_variable, judged, methods_of, module_code, module_name, never_zero, truth, element,
    body_type, operands, picked, picked_unary, refuse_declarations, refuse_owner,
    refuse_signature, refuse_unmovable, result_type, runs_modules, says_type, step_type,
    stored_as, taken, type_name, usable_classes, variable_type,
)
from .registered import (
    Cls, Func, Modules, all_classes, all_enums, all_functions, class_id, is_protocol, methods,
    line, name, refuse_kind,
)
from .types import extends, self_type, text_of, type_params
from .functions import (
    adopts, binding, is_element_access, is_generated, is_native, is_noalloc, is_pure, is_same,
    may_interrupt, module, moves_none, params, promises, receiver, refuse_form, result, result_from,
    result_from_elements, stores_its_arguments, unchecked,
)
from .classes import (
    Verdicts, carries_ref, class_binding, class_variables, copyable, field_lines, fields,
    has_fields, home, is_default_constructible, is_fixed_array, is_value, like, start_values,
)

__all__ = [
    "Answer", "Call", "Cls", "Code", "File", "Func", "FunctionInfo", "Modules", "Picked",
    "TpyType", "Verdicts", "adopts", "all_classes", "all_enums", "all_functions", "arguments",
    "binding", "body", "by_definition", "callee", "carries_ref", "class_binding", "class_id",
    "class_variables", "classes_of", "compared", "constant", "constants_of", "converted",
    "copyable", "counted", "default_of", "entry", "expression_type", "extends", "field_lines",
    "fields", "for_readonly", "functions_of", "global_of", "has_fields", "home", "imported_names",
    "imported_variables", "is_call", "is_default_constructible", "is_element_access",
    "is_fixed_array", "is_generated", "is_named", "is_native", "is_noalloc", "is_protocol",
    "is_pure", "is_same", "is_value", "is_variable", "judged", "like", "line", "may_interrupt",
    "methods", "methods_of", "module", "module_code", "module_name", "moves_none", "name", "never_zero",
    "body_type", "operands", "params", "picked", "picked_unary", "promises", "receiver",
    "refuse_declarations", "refuse_form", "refuse_kind", "refuse_owner", "refuse_signature",
    "refuse_unmovable", "result", "result_from", "result_from_elements", "result_type",
    "runs_modules", "says_type", "self_type", "step_type", "stored_as", "start_values",
    "stores_its_arguments", "syntax", "taken", "text_of", "type_name", "type_params", "unchecked",
    "usable_classes", "variable_type", "element", "truth",
]
