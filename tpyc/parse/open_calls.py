"""Calls by a bare name whose form or origin depends on what the name means,
settled once the module's outer names are complete."""
from __future__ import annotations

import ast
import symtable
import warnings
from dataclasses import dataclass

from ..identity_map import IdentitySet
from ..outer_names import OuterNames
from ..type_def_registry import find_factory_in_module
from ..typesys import TypeParamKind
from .genexpr_walrus import FreshNames, mangle
from .module_settings import respelled_symtable
from .nodes import (
    IntSlotRefusal, ParseError, ResolverInputNode, TpyCall, TpyExpr, TpyMethodCall, TpyName,
)


def brackets_on_own_names(tree: ast.Module, source: str) -> IdentitySet[ast.Subscript]:
    """The brackets of `name[...](...)` and `name[...].m(...)` whose `name` is
    a variable of a function or class body around them, by Python's own
    scoping. `tree` is what `ast.parse` made of `source`."""
    out: IdentitySet[ast.Subscript] = IdentitySet()
    called = _called_brackets(tree)
    if not called:
        return out
    # Parsed again, since copying the tree recurses deeper than the parser
    # does; Python has given its warnings about the text already.
    with warnings.catch_warnings(action="ignore"):
        copied = ast.parse(source)
    # A marker beside the name finds the table of the scope that reads it.
    fresh = FreshNames(source)
    markers: dict[str, ast.Subscript] = {}
    for brackets, twin in zip(called, _called_brackets(copied)):
        marker = fresh.take()
        markers[marker] = brackets
        twin.value = ast.Tuple([ast.Name(marker, ast.Load()), twin.value], ast.Load())
    try:
        stack = [(respelled_symtable(copied, source),)]
    except ParseError:
        # Python refuses the module, whether it has such a call or not: not
        # this pass's to report.
        return out
    while stack:
        tables = stack.pop()
        for marker in markers.keys() & set(tables[-1].get_identifiers()):
            brackets = markers[marker]
            if _own_variable(brackets.value.id, tables):  # type: ignore[attr-defined]
                out.add(brackets)
        stack.extend((*tables, child) for child in tables[-1].get_children())
    return out


def _called_brackets(tree: ast.Module) -> list[ast.Subscript]:
    out: list[ast.Subscript] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = node.func.value if isinstance(node.func, ast.Attribute) else node.func
            if isinstance(callee, ast.Subscript) and isinstance(callee.value, ast.Name):
                out.append(callee)
    return out


def _own_variable(name: str, tables: tuple[symtable.SymbolTable, ...]) -> bool:
    """Whether `name`, read in the last of the nested `tables`, is bound by a
    function or class body and no `def` or `class` in it, which may take type
    arguments. A type parameter has a table of its own."""
    name = mangle(name, next((t.get_name() for t in reversed(tables)
                              if t.get_type() == "class"), None))
    for table in reversed(tables):
        # The compiler's own names (`__class__`) are in no table.
        if name not in table.get_identifiers():
            return False
        symbol = table.lookup(name)
        if not symbol.is_free():
            return (table.get_type() in ("function", "class")
                    and not (symbol.is_global() or symbol.is_namespace()))
    return False


@dataclass(eq=False)
class OpenCall:
    """`name(...)`: which import, if one, it calls."""
    name: str
    call: TpyCall

    def settle(self, chain: OuterNames) -> None:
        found = chain.called(self.name)
        self.call.resolved_import = found.pair if found is not None else None


@dataclass(eq=False)
class BracketCall:
    """`name[...](...)` or `name[...].m(...)`, its brackets kept in every form
    they can be read: `name` may be a generic class, a function given its type
    arguments, or a value that is indexed. `own`: a function or class body
    around the call binds it, so it means nothing outer."""
    name: str
    call: TpyCall | TpyMethodCall
    own: bool
    type_args: 'tuple[ResolverInputNode | None, ...]' = ()
    error: str | None = None
    # The index of an argument of no shape the parser knows as a type.
    no_type: int | None = None
    as_type: ResolverInputNode | None = None
    indexed: TpyExpr | None = None
    index_error: ParseError | None = None
    # Once settled: whether the name is a class.
    names_type: bool = False

    def settle(self, chain: OuterNames) -> None:
        call, error = self.call, self.error
        if self.own:
            self._index()
            return
        found = chain.lookup(self.name)
        target = found.target if found is not None else None
        pair = target.pair if target is not None else None
        # What is not known to be a value may be a type, which sema decides.
        self.names_type = chain.names_own_type(self.name) or (
            pair is not None and not target.state.names_value)
        if isinstance(call, TpyMethodCall):
            if not self.names_type:
                self._index()
                return
            call.obj, call.receiver_type = TpyName(self.name, loc=call.loc), self.as_type
        else:
            factory = find_factory_in_module(pair[1], pair[0]) if pair is not None else None
            call.call_type = self.as_type if self.names_type else None
            # Readers of a call take an indexed callee for a user's name.
            call.subscript_callee = self.indexed if factory is None else None
            if (factory is not None and self.no_type is not None
                    and factory.param_kinds[self.no_type:][:1] == (TypeParamKind.INT,)):
                error = IntSlotRefusal(self.name, self.no_type).message
        call.type_args, call.type_args_parse_error = self.type_args, error

    def _index(self) -> None:
        if self.indexed is None:
            raise self.index_error
        if isinstance(self.call, TpyCall):
            self.call.func, self.call.subscript_callee = self.indexed, None
