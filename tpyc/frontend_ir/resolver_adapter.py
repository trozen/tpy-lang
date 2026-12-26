"""Parser-shaped adapter so the real `TypeResolver` works on
plugin-lowered modules unchanged.

`TypeResolver` reads a handful of attributes off its owning `Parser`
(see the TypeResolver docstring for the contract): `registry`,
`_imports`, `_type_param_scope`, `_nested_type_scope`. Plus `_warn_at_loc`.

`_PluginParserAdapter` implements that contract for plugin modules
without instantiating a real `Parser`. Plugin lowering populates it
from the IR (imports, module name, directives); the rest of the
parser-internal bookkeeping is empty-but-correct frozensets/dicts.
"""

from __future__ import annotations

from typing import Iterable

from ..parse import SourceLocation
from ..parse.imports import ImportProcessor
from ..parse.nodes import ImportRecord
from ..parse.type_resolver import TypeResolver
from ..typesys import TypeRegistry
from ..module_names import public_module_name


class _PluginParserAdapter:
    """Parser-shaped object consumed by `TypeResolver`.

    Constructed once per plugin-lowered module. Lowering fills the
    import-related attributes from the IR; the parser-only bookkeeping
    fields stay at safe defaults (empty frozensets, empty dicts) because
    plugin modules have no parse-time class scan, no Python `ast` to
    consult, and no `__tpy__` settings reading.
    """

    def __init__(
        self,
        module_name: str,
        is_entry_point: bool,
        shared_modules: 'dict | None' = None,
    ) -> None:
        self.registry = TypeRegistry(shared_modules=shared_modules)
        self._imports = ImportProcessor(self._warn, module_name=module_name)
        self._module_name = module_name
        self._is_entry_point = is_entry_point

        # Parser-only bookkeeping. Plugin lowering produces no `ast` to
        # walk, so all of these stay empty -- TypeResolver still consults
        # them but they correctly answer "nothing here" in every case.
        self._nested_type_scope: dict[str, str] = {}
        self._type_param_scope: dict[str, object] | None = None

        # Parser-side warnings collected by `_warn_at_loc`. Plugin
        # lowering does not currently surface these back, but holding
        # them avoids reaching into a `None`.
        self._warnings: list[tuple[str, SourceLocation | None]] = []

    # ------------------------------------------------------------------
    # What TypeResolver calls on the parser

    def _public_module(self) -> str:
        # The parser's rule: a plugin module has no `__tpy__` namespace.
        if self._is_entry_point:
            return "__main__"
        return public_module_name(self._module_name, None) or "__main__"

    def _warn_at_loc(self, message: str, loc: SourceLocation | None) -> None:
        self._warnings.append((message, loc))

    # Helper used as ImportProcessor's `warn_fn`.
    def _warn(self, message: str, node: object | None = None,
              *, loc: SourceLocation | None = None) -> None:
        self._warnings.append((message, loc))


def make_plugin_resolver(
    module_name: str,
    is_entry_point: bool = False,
    shared_modules: 'dict | None' = None,
    *,
    records: 'Iterable[ImportRecord]' = (),
) -> TypeResolver:
    """Build a `TypeResolver` for a plugin-lowered module.

    `records` are the module's import statements, which fill its outer-name
    chain.
    """
    adapter = _PluginParserAdapter(
        module_name=module_name,
        is_entry_point=is_entry_point,
        shared_modules=shared_modules,
    )
    for record in records:
        adapter._imports.add_record(record)
    return TypeResolver(adapter)
