"""Where a function is defined, as a refusal names it: the compiled
module of its definition, and whether that is library code the user does
not edit."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..compilation_context import get_current_compiler
from ..typesys import FunctionInfo

if TYPE_CHECKING:
    from ..compiler import CompiledModule
    from .context import SemanticContext


def defining_module_of(ctx: 'SemanticContext',
                       fi: FunctionInfo) -> 'CompiledModule | None':
    """The compiled module that defines `fi` (a method by its class's
    defining module; sema names the entry point `__main__`), or None."""
    compiler = get_current_compiler()
    root = fi.root
    module = root.originating_module or root.declaring_module
    if root.owning_type_qname:
        record = ctx.registry.find_record_by_qname(root.owning_type_qname)
        if record is not None:
            module = record.defining_module or record.module
    if compiler is None or not module:
        return None
    if module == "__main__":
        return next((c for c in compiler.modules.values()
                     if c.is_entry_point), None)
    return compiler.modules.get(module)


def defined_in_library(ctx: 'SemanticContext', fi: FunctionInfo) -> bool:
    """Whether `fi` is defined in a library module the user does not edit."""
    compiled = defining_module_of(ctx, fi)
    compiler = get_current_compiler()
    return (compiled is not None and compiler is not None
            and not compiler.is_user_module(compiled))
