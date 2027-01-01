"""The source tree as sema leaves it: the classes the bodies are matched
against, and what sema wrote on a node of one."""

from __future__ import annotations

from dataclasses import MISSING, Field, fields

from tpyc.parse.nodes import (
    TpyArrayLiteral, TpyAssert, TpyAssign, TpyAugAssign, TpyAwait, TpyBinOp, TpyBlock,
    TpyBoolLiteral,
    TpyBreak, TpyBytesLiteral, TpyCall, TpyCallLike, TpyChainedCompare, TpyCoerce, TpyContinue,
    TpyDelAttr, TpyDelItem, TpyDelVar, TpyDictComprehension, TpyDictLiteral, TpyExpr, TpyExprStmt,
    TpyFieldAccess, TpyFloatLiteral, TpyForEach, TpyFString, TpyFunction, TpyGeneratorExpression,
    TpyGlobal, TpyIf, TpyIfExpr, TpyImport, TpyIntLiteral, TpyLambda, TpyListComprehension,
    TpyListRepeat, TpyMatch, TpyMethodCall, TpyName, TpyNamedExpr, TpyNestedDef, TpyNoneLiteral,
    TpyNonlocal, TpyPassStmt, TpyRaise, TpyReturn, TpySetComprehension, TpySetLiteral, TpySlice,
    TpyStarUnpack, TpyStmt, TpyStrLiteral, TpySubscript, TpyTruthRaise, TpyTruthResult, TpyTry,
    TpyTupleLiteral, TpyTupleUnpack, TpyTypeParamConstruct, TpyUnaryOp, TpyUnionTruth,
    TpyVarargPack, TpyVarDecl, TpyWhile, TpyWith, TpyYield,
)

from ..errors import NotSupported

__all__ = [
    "TpyAssign", "TpyAugAssign", "TpyBinOp", "TpyBlock", "TpyBoolLiteral", "TpyBreak",
    "TpyBytesLiteral", "TpyCall", "TpyChainedCompare", "TpyCoerce", "TpyContinue", "TpyExpr",
    "TpyExprStmt", "TpyFieldAccess", "TpyFloatLiteral", "TpyForEach", "TpyFunction", "TpyGlobal",
    "TpyIf", "TpyImport", "TpyIntLiteral", "TpyMethodCall", "TpyName", "TpyPassStmt", "TpyReturn",
    "TpyStmt", "TpyStrLiteral", "TpySubscript", "TpyTruthResult", "TpyUnaryOp", "TpyVarDecl",
    "TpyWhile", "bound_name", "is_constant", "is_none", "line_of", "only", "shown",
]

# What a node says about where it stands, how it was written or what comes after
# it, never about what it does.
_BESIDE = frozenset({
    "loc", "live_names_after", "cond_right", "default_decl", "written_annotation", "target_loc",
    "rebinds_existing", "chain", "stands_for", "select_use", "bool_group_cont",
    # How the truth of the value is found out, for whoever tests it (`sema.truth`).
    "truth_test",
})
# What each is for the user.
WORDS: dict[type, str] = {
    TpyFunction: "a function",
    TpyIntLiteral: "a whole number", TpyFloatLiteral: "a float", TpyStrLiteral: "a text",
    TpyBytesLiteral: "bytes", TpyFString: "an f-string", TpyBoolLiteral: "a bool",
    TpyNoneLiteral: "None as a value", TpyName: "a name", TpyBinOp: "an operator",
    TpyUnaryOp: "an operator", TpyChainedCompare: "a chained comparison",
    TpyTypeParamConstruct: "a new object of a type parameter",
    TpyVarargPack: "a call with any number of arguments", TpyStarUnpack: "a call with `*`",
    TpyCallLike: "a call", TpyCall: "a call", TpyMethodCall: "a method call",
    TpyFieldAccess: "an attribute", TpyArrayLiteral: "a list", TpyTupleLiteral: "a tuple",
    TpyListRepeat: "a list times a number", TpyListComprehension: "a list comprehension",
    TpyDictComprehension: "a dict comprehension", TpyDictLiteral: "a dict",
    TpySetComprehension: "a set comprehension", TpySetLiteral: "a set",
    TpyGeneratorExpression: "a generator expression", TpyLambda: "a `lambda`",
    TpyTruthRaise: "the truth of anything but a bool",
    TpyTruthResult: "the truth of anything but a bool",
    TpyUnionTruth: "the truth of anything but a bool", TpySlice: "a slice",
    TpySubscript: "an element", TpyCoerce: "a conversion from one type to another",
    TpyIfExpr: "`a if c else b`", TpyNamedExpr: "`:=`", TpyAwait: "an `await`",
    TpyVarDecl: "an assignment", TpyTupleUnpack: "unpacking",
    TpyAssign: "an assignment to an attribute or an element",
    TpyAugAssign: "an assignment with an operator", TpyDelItem: "a `del`", TpyDelVar: "a `del`",
    TpyDelAttr: "a `del`", TpyExprStmt: "an expression on a line of its own",
    TpyReturn: "a `return`", TpyYield: "a `yield`", TpyAssert: "an `assert`", TpyIf: "an `if`",
    TpyWhile: "a `while`", TpyForEach: "a `for` loop", TpyBreak: "a `break`",
    TpyContinue: "a `continue`", TpyPassStmt: "a `pass`", TpyGlobal: "a `global`",
    TpyNonlocal: "a `nonlocal`", TpyRaise: "a `raise`", TpyTry: "a `try`", TpyWith: "a `with`",
    TpyNestedDef: "a `def` inside another statement", TpyMatch: "a `match`",
    TpyImport: "an import", TpyBlock: "a call macro that gives statements",
}
# What makes one of these forms that are refused, by the field that says so.
FORMS: dict[tuple[type, str], str] = {
    (TpyWhile, "orelse"): "a `while` with `else`",
    (TpyForEach, "orelse"): "a `for` with `else`",
    (TpyVarDecl, "is_final"): "Final",
    (TpyVarDecl, "module_init_local"): "unpacking",
    (TpyVarDecl, "unpack_target"): "unpacking",
    (TpyVarDecl, "linkage"): "a variable of C++",
    (TpyVarDecl, "native_name"): "a variable of C++",
    (TpyReturn, "finally_deferred_capture"): "a `return` out of a `try` with `finally`",
    (TpyAugAssign, "resolved_inplace"): "an operator that changes an object",
    (TpyName, "is_function_ref"): "a function as a value",
    (TpyBinOp, "optional_safe_eq"): "a comparison with None",
    (TpyCall, "kwargs"): "a call with arguments by name",
    (TpyCall, "double_star_unpack"): "a call with `**`",
    (TpyCall, "call_type"): "a call with type arguments",
    (TpyCall, "type_args"): "a call with type arguments",
    (TpyCall, "inferred_type_args"): "a call of a generic function",
    (TpyCall, "subscript_callee"): "a call of an element",
    (TpyCall, "dunder_call"): "a call of an object",
    (TpyCall, "enum_from_value"): "an enum",
    (TpyCall, "isinstance_type"): "isinstance",
    (TpyCall, "cast_target_type"): "a cast",
    (TpyCall, "macro_expansion"): "a call that a macro replaces",
    (TpyMethodCall, "kwargs"): "a call with arguments by name",
    (TpyMethodCall, "double_star_unpack"): "a call with `**`",
    (TpyMethodCall, "type_args"): "a call with type arguments",
    (TpyMethodCall, "inferred_type_args"): "a call of a generic function",
    (TpyMethodCall, "resolved_import"): "a call by the name of a module",
    (TpyMethodCall, "user_module_call"): "a call by the name of a module",
    (TpyMethodCall, "builtin_module_call"): "a call by the name of a module",
    (TpyMethodCall, "macro_expansion"): "a call by the name of a module",
    (TpyMethodCall, "is_static_call"): "a call of a method without an object",
    (TpyMethodCall, "unbound_self_parent_type"): "a call of a method without an object",
    (TpyMethodCall, "super_parent_type"): "`super()`",
    (TpyFieldAccess, "module_var_access"): "a variable of an imported module",
    (TpyFieldAccess, "enum_member_of"): "an enum",
    (TpyFieldAccess, "resolved_property"): "a property",
    (TpyFunction, "overload_form"): "an overloaded function",
    (TpyFunction, "linkage"): "an exported function",
    (TpyFunction, "exposed_to_host"): "an exported function",
    (TpyFunction, "is_hotpath"): "@hotpath",
    (TpyFunction, "is_override"): "@override",
    (TpyFunction, "send_override"): "a function that says whether it is Send",
    (TpyFunction, "sync_override"): "a function that says whether it is Sync",
    (TpyFunction, "quoted_source"): "a method that a macro gives as source text",
}


def line_of(node: TpyExpr | TpyStmt | TpyFunction) -> int | None:
    if node.loc is not None:
        return node.loc.line
    if isinstance(node, TpyVarDecl) and node.init is not None:
        # The parser makes `a = b = v` two declarations, one without a place.
        return line_of(node.init)
    return None


def bound_name(s: TpyVarDecl | TpyForEach) -> str:
    """The variable that a declaration or a loop binds."""
    return s.var if isinstance(s, TpyForEach) else s.name


def shown(node: TpyExpr | TpyStmt) -> str:
    """What a node is, for the user."""
    return WORDS[type(node)]


def only(node: TpyExpr | TpyStmt | TpyFunction, *read: str) -> None:
    """Refuses a node on which sema or the parser wrote more than what is `read`
    of it: something the program does would be lost."""
    for f in fields(node):
        if f.name not in _BESIDE and f.name not in read and _is_set(f, getattr(node, f.name)):
            raise NotSupported(line_of(node), FORMS.get((type(node), f.name))
                               or f"this form of {WORDS[type(node)]}")


def _is_set(f: Field[object], value: object) -> bool:
    if f.default is not MISSING:
        return value is not f.default and value != f.default
    if f.default_factory is not MISSING:
        return bool(value != f.default_factory())
    return True


def is_constant(e: TpyExpr) -> bool:
    """A constant, as a docstring is: on a line of its own it does nothing."""
    return isinstance(e, (TpyStrLiteral, TpyBytesLiteral, TpyIntLiteral, TpyFloatLiteral,
                          TpyBoolLiteral, TpyNoneLiteral))


def is_none(e: TpyExpr | None) -> bool:
    return e is None or isinstance(e, TpyNoneLiteral)
