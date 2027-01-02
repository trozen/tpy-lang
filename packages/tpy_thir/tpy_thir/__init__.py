"""THIR as data: what a lowered program says, how to check it, and its text form."""

from .check import RULES, Problem, check
from .model.decls import (
    SELF, AnyPath, Argument, Binding, BindingKind, BuiltinDecl, Change, ClassDecl, Effects, Element,
    Failure, FieldDecl, FunctionDecl, FunctionKind, GlobalDecl, LocalDecl, LocalKind, Module,
    NativeClass, NativeFunction, ParamDecl, ParamKind, Path, Program, ProtocolDecl, Result,
    TypeParam,
)
from .queries.index import (
    Index, expensive_to_copy, gives_constant, gives_new, globals_in, is_start_value,
    never_modified, view_can_change,
)
from .text.names import fail_text, index_of, quote
from .model.nodes import (
    Block, Borrow, Break, Call, Check, Choose, Clear, Construct, Continue, Convert, Copy, Count,
    Elements, ExprStmt, Field, Fixed, ForEach, FuncId, Global, If, Literal, Local, Logic, LogicOp,
    Move, Node, Op, Operation, Place, Pointee, Read, Return, Stmt, Store, Use, Value, Walk, While,
    is_part, walk,
)
from .queries.numbering import number
from .model.types import (
    INTEGERS, NUMBERS, BigInt, Bool, Borrowed, Bytes, Char, ClassId, ClassType, FixedInt, Float,
    Ref, Str, Type, TypeVar, Unit, lent_by, substitute, takes, target_of,
)
from .queries.operations import (
    always_fits, checks_of, in_new_object, known_step, new_object, operands, values_in,
)
from .queries.order import needed_first
from .queries.typing import Typing
from .text.write import to_text

__all__ = [
    "INTEGERS", "NUMBERS", "RULES", "SELF", "AnyPath", "Argument", "BigInt", "Binding",
    "BindingKind", "Block", "Bool", "Borrow", "Borrowed", "Break", "BuiltinDecl", "Bytes", "Call",
    "Change", "Char", "Check", "Choose", "ClassDecl", "ClassId", "ClassType", "Clear",
    "Construct", "Continue", "Convert", "Copy", "Count", "Effects", "Element", "Elements",
    "ExprStmt", "Failure", "Field", "FieldDecl", "Fixed", "FixedInt", "Float", "ForEach",
    "FuncId", "FunctionDecl", "FunctionKind", "Global", "GlobalDecl", "If", "Index",
    "Literal", "Local", "LocalDecl", "LocalKind", "Logic", "LogicOp", "Module", "Move",
    "NativeClass", "NativeFunction", "Node", "Op", "Operation", "ParamDecl", "ParamKind",
    "Path", "Place", "Pointee", "Problem", "Program", "ProtocolDecl", "Read", "Ref",
    "Result", "Return", "Stmt", "Store", "Str", "Type", "TypeParam", "TypeVar", "Typing",
    "Unit", "Use", "Value", "Walk", "While", "always_fits", "check", "checks_of",
    "expensive_to_copy", "fail_text", "gives_constant", "gives_new", "globals_in",
    "in_new_object", "index_of", "is_part", "is_start_value",
    "known_step", "lent_by", "needed_first", "never_modified", "new_object", "number", "operands",
    "quote", "substitute", "takes", "target_of", "to_text", "values_in", "view_can_change", "walk",
]
