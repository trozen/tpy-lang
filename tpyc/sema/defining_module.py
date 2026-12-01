"""Where a function is defined, as a refusal names it: the source of the
module of its definition, and whether that is library code the user does
not edit."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..compilation_context import get_current_compiler
from ..typesys import FunctionInfo

if TYPE_CHECKING:
    from .context import SemanticContext


def _definition(ctx: 'SemanticContext',
                fi: FunctionInfo) -> 'tuple[Path, bool] | None':
    """The source path of the compiled module that defines `fi` (a method by
    its class's defining module; sema names the entry point `__main__`) and
    whether it is a user module, or None."""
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
        compiled = next((c for c in compiler.modules.values()
                         if c.is_entry_point), None)
    else:
        compiled = compiler.modules.get(module)
    if compiled is None:
        return None
    return compiled.path, compiler.is_user_module(compiled)


def defined_in_library(ctx: 'SemanticContext', fi: FunctionInfo) -> bool:
    """Whether `fi` is defined in a library module the user does not edit."""
    found = _definition(ctx, fi)
    return found is not None and not found[1]


def defining_module_path(ctx: 'SemanticContext', fi: FunctionInfo) -> Path | None:
    """The source path of the module that defines `fi`, or None."""
    found = _definition(ctx, fi)
    return found[0] if found is not None else None
