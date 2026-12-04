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
| `field.written_type` | `FieldInfo.written_type` | `TpyType` | derived | `signatures` | `sema.registration.publish_written_type` |
| `record.nocopy` | `RecordInfo.is_nocopy` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.nocopy_cause` | `RecordInfo.nocopy_cause` | `str \| None` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.send` | `RecordInfo.is_send` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `record.sync` | `RecordInfo.is_sync` | `bool` | derived | `types` | `sema.record_traits.derive_record_traits` |
| `function.may_interrupt` | `FunctionInfo.may_interrupt` | `bool` | body | `bodies` | `sema.may_interrupt.stamp_may_interrupt` |
| `function.frame_close_runs_user_code` | `FunctionInfo.frame_close_runs_user_code` | `bool` | fixpoint | `bodies` | `sema.frame_close.decide_frame_close` |
| `module.has_runtime_init` | `ModuleInfo.has_runtime_init` | `bool` | workspace | `workspace` | `compiler.Compiler._decide_init_work` |
| `module.init_calls` | `ModuleInfo.init_calls` | `tuple[tuple[TpyImport, tuple[str, ...]], ...]` | workspace | `workspace` | `compiler.Compiler._decide_init_work` |

- **`field.written_type`**: A class constant's type as its declaration writes it, its `_` filled, where `type` is its storage (`Final[str]` writes `str` and stores a view). Published where the type is settled: a spelled one's at its class's registration, a filled one's by the constants step. Instance fields have none.
- **`record.nocopy`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record cannot be copied: it is declared @nocopy, or a field, a base or a type argument is non-copyable and it defines no __copy__. The declaration alone is `declared_nocopy`.
- **`record.nocopy_cause`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): Why the record is nocopy, for the generated C++ comment: the first non-copyable field's name, or None (declared, a base, or copyable).
- **`record.send`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record may move across threads: every field and base is Send (a field naming a type parameter counts as Send here and is checked per instantiation), unless @unsafe_send / @nosend decides.
- **`record.sync`** (on an import-cycle peer before its seal, a read answers a default: BUGS.md#import-cycle-peer-record-traits): The record may be shared across threads: every field and base is Sync, unless @unsafe_sync / @nosync decides.
- **`function.may_interrupt`** (a view reads its root's): Running the function's body may reach a Ctrl-C check point: false only for an inert body. Published for analyzed bodies only; a function with no body is answered from its declaration (`FunctionInfo.may_interrupt_answer`, the one accessor).
- **`function.frame_close_runs_user_code`** (a view reads its root's): Destroying a started frame of this generator / coroutine may run user code: the least fixed point over the import component's resumable bodies; true for a function whose body is never analyzed.
- **`module.has_runtime_init`**: Running the module's init does something: one of its own top-level statements runs code, or an import it runs does.
- **`module.init_calls`**: Each top-level import with the module inits it runs, in order; decided with has_runtime_init.
