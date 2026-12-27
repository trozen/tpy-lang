# Managed compiler facts

Generated from the `@fact` declarations on the owner classes and the
`@provides` marks on their providers by `uv run python -m tpyc.facts.doc`; do
not edit by hand. The model -- kinds, seals, the provider rule,
`FactNotFinal`, `--explain-fact` / `--dump-facts` -- is in
docs/ARCHITECTURE.md "Fact model".

A fact is published once, by its provider, and is final at its seal: the
analyzer phase point named here, per module (`types[main]`), per import
component (`bodies`), or once per compilation (`workspace`). Readers read the
attribute on the owner class; a read before publication raises
`FactNotFinal`.

| Fact | Owner.attribute | Type | Kind | Seal | Provider |
|---|---|---|---|---|---|
| `recursiveunion.anchor_key` | `RecursiveUnionInfo.anchor_key` | `tuple[str, str]` | derived | `types` | `sema.alias_step._register_wrapper` |
| `field.written_type` | `FieldInfo.written_type` | `TpyType` | derived | `signatures` | `sema.registration.publish_written_type` |
| `field.constant_value` | `FieldInfo.constant_value` | `object` | derived | `signatures` | `sema.registration.publish_constant_value` |
| `defaultdecl.judged` | `DefaultDecl.judged` | `JudgedDefault` | derived | `bodies` | `sema.default_judge.DefaultJudge.publish` |
| `record.nocopy` | `RecordInfo.is_nocopy` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.nocopy_params` | `RecordInfo.nocopy_params` | `frozenset[str]` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.send` | `RecordInfo.is_send` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.storage_movable` | `RecordInfo.is_storage_movable` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.sync` | `RecordInfo.is_sync` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.emitted_member_order` | `RecordInfo.emitted_member_order` | `list[FieldInfo]` | expanded | `expanded` | `sema.analyzer.SemanticAnalyzer._publish_member_order` |
| `function.returns_self_borrow` | `FunctionInfo.returns_self_borrow` | `bool` | expanded | `expanded` | `sema.analyzer.SemanticAnalyzer._publish_enter_self_borrow` |
| `function.may_interrupt` | `FunctionInfo.may_interrupt` | `bool` | body | `bodies` | `sema.may_interrupt.stamp_may_interrupt` |
| `function.frame_close_runs_user_code` | `FunctionInfo.frame_close_runs_user_code` | `bool` | fixpoint | `bodies` | `sema.frame_close.decide_frame_close` |
| `modulevar.final_value` | `ModuleVarInfo.final_value` | `object` | derived | `signatures` | `compiler._publish_final_value` |
| `typealias.type_statement` | `TypeAliasInfo.is_type_statement` | `bool` | derived | `types` | `sema.alias_step.publish_aliases` |
| `typealias.decl_module` | `TypeAliasInfo.decl_module` | `str` | derived | `types` | `sema.alias_step.publish_aliases` |
| `typealias.decl_name` | `TypeAliasInfo.decl_name` | `str` | derived | `types` | `sema.alias_step.publish_aliases` |
| `module.has_runtime_init` | `ModuleInfo.has_runtime_init` | `bool` | workspace | `workspace` | `compiler.Compiler._decide_init_work` |
| `module.init_calls` | `ModuleInfo.init_calls` | `tuple[tuple[TpyImport, tuple[str, ...]], ...]` | workspace | `workspace` | `compiler.Compiler._decide_init_work` |
| `tpyfunction.body_yields` | `TpyFunction.body_yields` | `bool` | expanded | `expanded` | `sema.registration.TypeRegistrar.decide_generator` |
| `tpymodule.takings` | `TpyModule.takings` | `IdentityMap[Any, dict[Any, Any]]` | body | `workspace` | `sema.takings.publish_takings` |
| `tpymodule.settled_types` | `TpyModule.settled_types` | `Any` | body | `phase2` | `sema.settled.publish_settled_types` |
| `constantdecl.folded_value` | `ConstantDecl.folded_value` | `object` | derived | `signatures` | `sema.registration.publish_constant_value` |

- **`recursiveunion.anchor_key`**: The declaration identity of the anchor this wrapper is, (defining module as sema names it, alias name): `Compiler.wrapper_of_key`'s key. Published for an anchor's wrapper when its alias group settles; a wrapper indexed only by its member tuple has none.
- **`field.written_type`**: A class constant's type as its declaration writes it, its `_` filled, where `type` is its storage (`Final[str]` writes `str` and stores a view). Published where the type is settled: a spelled one's at its class's registration, a filled one's by the constants step. Instance fields have none.
- **`field.constant_value`**: A compile-time class constant's folded value (int, float, bool, str, bytes or None), which a default narrowing it or constructing a number from it reads. Published by the constants step for a constant that folds to one; a mutable ClassVar's and instance fields have none.
- **`defaultdecl.judged`**: The default as the expression analyzer judged it once, where it is written: its type, its folded value and the constant it reads. Every declaration and call using the default reads it at its own slot. Published before the module's top-level statements; a signature registered during body analysis is judged at once.
- **`record.nocopy`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record can never be copied, whatever its type arguments: it is declared @nocopy, or it defines no `__copy__` and has a `__del__`, or a field or base that can never be copied. The declaration alone is `declared_nocopy`; `typesys.copy_cause` says why.
- **`record.nocopy_params`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The type parameters whose arguments must be copyable for an instantiation to be: the ones the record stores by value, or those its `__copy__` bounds by `Copyable`. Empty where `is_nocopy`.
- **`record.send`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record may move across threads: every field and base is Send (a field naming a type parameter counts as Send here and is checked per instantiation), unless @unsafe_send / @nosend decides.
- **`record.storage_movable`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): MOVE at the record's own root (`typesys.storage_move`): not `@nomove`, and `__move__` or every stored part (a field with an in-class default included, a base) movable; a part naming a type parameter counts as movable here and is asked per instantiation.
- **`record.sync`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record may be shared across threads: every field and base is Sync, unless @unsafe_sync / @nosync decides.
- **`record.emitted_member_order`**: The own fields in C++ member order (read through `emitted_fields`). A default-linkage class whose final `__init__` has a body takes the order that constructor initializes them in, decided over the expanded body; every other class keeps its declared field order. The declared view (`fields`) is unchanged.
- **`function.returns_self_borrow`** (a view reads its root's): `__enter__` only: can what this returns root at `self`? False means it lends storage that is NOT the receiver's, so a `with` target aliasing it does not force the manager to stay alive. Decided over the expanded body when its component closes; a bodyless `__enter__` publishes True.
- **`function.may_interrupt`** (a view reads its root's): Running the function's body may reach a Ctrl-C check point: false only for an inert body. Published for analyzed bodies only; a function with no body is answered from its declaration (`FunctionInfo.may_interrupt_answer`, the one accessor).
- **`function.frame_close_runs_user_code`** (a view reads its root's): Destroying a started frame of this generator / coroutine may run user code: the least fixed point over the import component's resumable bodies; true for a function whose body is never analyzed.
- **`modulevar.final_value`**: A compile-time Final's folded value (int, float, bool, str, bytes or None), which a default in an importing module narrowing it or constructing a number from it reads. Published with the module's exports for a Final that folds to one.
- **`typealias.type_statement`**: A `type X = ...` statement (a runtime TypeAliasType), not an assignment alias (`X = ...`, which binds the aliased object itself); published with the declaration.
- **`typealias.decl_module`**: The declaring module as sema names it (`__main__` for the entry point, else the compiled module's name, never the public name a private submodule folds into), published with the declaration before any body resolves.
- **`typealias.decl_name`**: The alias's name in its declaring module; with `decl_module`, the declaration's identity.
- **`module.has_runtime_init`**: Running the module's init does something: one of its own top-level statements runs code, or an import it runs does.
- **`module.init_calls`**: Each top-level import with the module inits it runs, in order; decided with has_runtime_init.
- **`tpyfunction.body_yields`**: The def's body holds a `yield`, decided by `body_contains_yield` on the body as the last macro left it: at the module's `expanded` seal, or where sema builds a def later (a generator expression's function, a synthetic carrier). A def copy (`fresh_def`) does not carry it: its provider decides the copy. A pre-seal reader asks `written_body_yields`.
- **`tpymodule.takings`**: What each place of the module that takes ownership does with the parts it is given, by the node holding the place and the place's role in it: new, moved, copied or shared (`sema/takings.py`). A closure holds a place per variable it captures.
- **`tpymodule.settled_types`**: The type each number literal of the module, and each tuple literal holding one, takes at each slot it enters, and the settled type of each expression typed by a literal or a pending type (`sema/settled.py`, read through `settled.final_type`).
- **`constantdecl.folded_value`**: A compile-time `Final`'s folded value, landed in its declared type (int, float, bool, str, bytes or None), which a default narrowing it or constructing a number from it reads through the binding its read resolves to. Published by the constants step for a constant that folds to one, also one computed at program start.
