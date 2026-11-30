# Async/Await Design

## Milestone roadmap

Milestones are explicit and ordered. Items below their introducing milestone may be advanced if the implementation needs them; nothing here is set in stone, but the milestone shape is.

### v1 -- core async (the foundational milestone)

The minimum that lets you write meaningful async programs and validates the codegen + runtime contract.

| Item | Description |
|------|-------------|
| `async def`, `await` | Statement and expression positions. |
| Sema exclusions | Reject `async def` + `@error_return`, `async def` + `yield` (async generators), `async def` + `@noalloc`, and `__await__` on user types. Each rejection is "not yet supported", not "forbidden forever". |
| Resumable-frame abstraction | Compiler-internal abstraction for state-machine lowering with proper try/except/finally re-establishment (Codegen Transform section). |
| `async def` lowering | `Coroutine[T]` struct conforming to `Cancellable[T]` (which structurally extends `Awaitable[T]` with a `cancel()` precondition every coro frame auto-emits). |
| Coroutine value model | `Coroutine[T]` is a single-use, must-use value type. Sema enforces "consumed by `await` or by `Task` wrapping" -- can't await twice, can't drop unused, can't store after consumption. |
| `Task[T]` via purpose-built poll-box | Type-erased C++ runtime template (~50 LOC) holding a heap-allocated coroutine frame. Independent of TPy's `@dynamic` infrastructure. |
| Cancellation | `cancel_pending` flag on the frame; throw `CancelledError` at the resumed-await position; propagation via C++'s native exception mechanism (no manual unwind bitset). |
| Runtime in `tpy` | `Awaitable[T]`, `Coroutine[T]`, `Poll[T]`, `Waker`, `CancelledError`. |
| `asyncio` library | `run`, `create_task`, `sleep`, `Task`, `Future` (manual completion, single-awaiter), `CancelledError`. Internal `Executor` (not public). |
| Simple executor | Deque + timer min-heap. ~150-200 lines of TPy. |

### v1.1 -- asyncio runtime port to TPy (DONE; must precede v1.5)

The v1 asyncio runtime (Executor + run loop + spawn registration + sleep timer) shipped in C++ for v1 implementation speed. The design specified `~150-200 lines of TPy` for the executor; this milestone closed that gap. **Landed before v1.5** so `gather` / `wait_for` / `async with` / `async for` can be written as TPy on a TPy executor instead of more C++ template machinery on top of the C++ executor.

Phased; each phase shipped independently. Detailed plan + per-phase scope + compiler-gap list is in `docs/ASYNC_PROGRESS.md`.

| Phase | Item | Description |
|-------|------|-------------|
| 0 (DONE) | `SleepFuture` -> TPy | Validates the shape: TPy class with `__cancel_pending` field works as a `Task<std::monostate>::from_coro` `CoroT`. C++ keeps a single bridge helper `executor_register_timer_seconds`. (Originally `Task<void>` -- the void specialization was retained for handwritten C++; TPy-side `Task[None]` now lowers to `Task<std::monostate>` through the primary template since the position-aware-None fix.) |
| 1 (DONE) | Compiler bindings | `time.sleep_until_steady`, `current_executor` get/set/clear via `ExecutorHandle` POD, `AnyTaskBox` `@native` wrapper around `shared_ptr<AnyTask>` (deviates from the original draft's `unique_ptr` so the user `Task<T>` and the executor slot can share state), `task_poll_cancelled` test util as TPy generic function. No new compiler features required. |
| 2 (DONE) | `Executor` body to TPy | Slot table (`list[Slot]`), runnable deque, timer min-heap, all methods (`spawn`, `mark_runnable`, `poll_slot`, `drain_runnable`, `wait_for_event`, `run_until`, `drain_spawned_with_cancel`). Plus `ExecutorOps` dispatch table so `Waker::wake` / `make_user_task` / `executor_register_timer_seconds` route from C++ into the TPy executor. Timer-heap is `list[TimerEntry]` (TimerEntry has `__lt__` on deadline holding the slot id and generation); the original Phase-2 workaround of `list[tuple[float, uint64]]` + parallel `dict[uint64, Waker]` was consolidated in v1.2 step 3 once the `is_value_type` spec-emission bug allowing a user `ValueType` to be used as a `list` element type was fixed. |
| 3 (DONE) | `async_run` to TPy | Setup/teardown via a `_ExecutorScope` class with `__del__` (RAII for `current_executor` clear-on-exit; v1 doesn't nest so no save/restore needed). Run loop body is TPy. Main-coro spawn closure + result extraction initially stayed C++ (templated over `ResultT`, used `if constexpr` for the void return-type case); fully ported to TPy in v1.2 step 1 once `val_or_ref_t<void>` was specialized. |
| 4 (DONE) | Cleanup | Removed `tpy::Executor` struct + legacy dispatch fallbacks (`Waker::wake` cast, `make_user_task` spawn fallback, `executor_register_timer_seconds` TimePoint path) + unused TPy bindings. `tpy::async_run` was retained as a ~25-line shell, then removed in v1.2 step 1 below. The residual C++ surface (`Task<T>`, `TaskState<T>`, `AnyTaskBox`, `Poll<T>`, `current_executor` thread-local) is itemized in v1.2 below. |

### v1.2 -- compiler-driven shrinking of v1.1's residual C++ surface

Each item below is blocked on a specific compiler bug or missing feature. Orthogonal to v1.5 -- progress on either track is independent.

**Shipped (v1.2 step 1):**

- `val_or_ref_t<void>` specialization in `runtime/cpp/include/tpy/type_traits.hpp` -- unblocks generic `def f[T] -> T` for `T = None`.
- `asyncio.run` ported to pure TPy in `lib/tpy/asyncio/__init__.py`; `tpy::async_run` C++ template shell removed. The cancellable-API consumers (`run` / `create_task` / `wait_for`) take `coro: Own[Cancellable[T]]` -- async-def call results conform automatically via the registration-time wrap (see `make_cancellable` in `tpyc/typesys.py`); user-defined awaitables with bare `__poll__` (no `cancel`) only fit Awaitable-typed consumers like `poll_once`.

**Shipped (v1.2 step 2):**

- `@cpp_template` calls now route through `gen_call_arg(inline_template=True)` for arg generation, so the auto-move-at-last-use logic fires for `Own[T]` args in cpp_template calls (`tpyc/codegen_cpp/builtins.py`, `tpyc/codegen_cpp/expressions.py`). Removed redundant manual `std::move({0})` from `_make_executor_owned_task` (asyncio) and `unsafe_init` (tpy.unsafe). Closes the codegen part of the old "Awaitable[T] rvalue forwarding" bug; the remaining piece is a sema-diagnostic gap tracked in `BUGS.md`.

**Shipped (v1.2 step 3):**

- `is_value_type<T>` specialization is now emitted right after the record's class declaration (was emitted at file end -- caused "specialization after instantiation" for ValueType records used in inline templated calls). `@native`-renamed records use `record_info.native_name` as the qualified C++ type (was using the module's namespace -- specialized a non-existent type). Site: `tpyc/codegen_cpp/generator.py:_emit_value_type_spec`. Asyncio cleanup: `Executor.timer_heap` collapsed from `(deadline, timer_id) tuple` + parallel `_timer_wakers` dict to `list[TimerEntry]`. (The `ValueType` base on TimerEntry was a workaround for the separate heapq `item: T` -> `T&` rvalue-binding gap; dropped once heapq signatures moved to `Own[T]`.)

**Compiler bugs still blocking further cleanup (`BUGS.md`):**

| Bug | What it unblocks |
|-----|------------------|
| `@cpp_template` literal `{...}` produces internal error | Clearer diagnostic; pairs with the escape-syntax feature below. |

**Compiler features (`TODO.md`):**

| Feature | Status | What it unblocks |
|---------|--------|------------------|
| Single-threaded shared-ownership smart pointer `Rc[T]` | **shipped** (`lib/tpy/tplib/rc.py`; construct via `Rc.new(value)`) | `TaskState[T]`, `Task[T]`, `AnyTaskBox`, `AnyTask` → TPy. Biggest remaining shrink: removes the type-erasure stack. Shipped in v1.2 step 4. |
| Atomic `Arc[T]` + `Weak[T]` | v3+ (multi-threaded executor + multi-awaiter Future) | Cross-thread async surface. Not blocking single-threaded v1.x cleanup. |
| `thread_local` storage in TPy | not needed for v1 (v1.2 step 6 used a plain global) | TLS revert is gated on multi-threaded async (v3+). v1.2 step 7 then collapsed the `executor_ops` global entirely; the only remaining single-process global is `_current_executor: Ptr[Executor]` in `lib/tpy/asyncio/_executor.py`. |
| Generic class specializations for void/reference/move-only `T` | **not needed** (v1.2 step 5) | Originally listed as a prerequisite for `Poll[T]` → TPy, but the port shipped without it: `Poll[None]` -> `Poll<std::monostate>` covers the void analog, the reference-T specialization was never instantiated by generated code, and move-only / non-default-constructible T are handled by the `UninitStorage<T>` payload's placement-new contract. |
| `@cpp_template` literal-brace escape syntax (`{{` / `}}`) | partial (free functions work via `str.format`; method-template / UX-diagnostic gaps remain -- see TODO.md / BUGS.md) | Used in v1.2 step 6 for `Waker`'s aggregate-init `@overload @cpp_template("::tpy::Waker{{...}}")` constructor. v1.2 step 7 made the aggregate-init constructor moot -- `Waker` is now a pure-TPy `ValueType` with a plain `__init__` -- so the escape-syntax dependency disappeared with it. |
| TPy method bodies on `@native` classes | not needed for async (v1.2 step 7 superseded it) | Originally proposed to let `Waker.wake()` / `ExecutorHandle.is_null()` move from C++ to TPy. Step 7 made `Waker` non-`@native` and deleted `ExecutorHandle` entirely, so the async-side motivation is gone. Still a real compiler gap for other `@native` types that might want TPy method bodies. |

**Status after v1.2 step 7**: `async.hpp` is down to ~34 lines containing only `CancelledError` (plus `#pragma once` / namespace boilerplate). `Waker` is a pure-TPy `ValueType` in `lib/tpy/tpy/coro/__init__.py` holding `awaker: Ptr[Awaker]` + `task_id` + `generation`; `Waker.wake()` dispatches via the `@dynamic Awaker` vtable. `Executor` inherits `Awaker` so it provides the vtable slot directly. The `ExecutorOps` function-pointer table, the per-`ExecT` templated thunks, `register_executor_ops_from`, the `executor_ops` global, `make_executor_handle`, `clear_executor_ops`, `executor_register_timer_seconds`, and `ExecutorHandle` are all gone. See ASYNC_PROGRESS.md "v1.2 step 7" for the required sema/codegen fixes (parser `builtin_type_key` qname, in-module forward-decl ordering for `@builtin_type` records, cross-module `@dynamic` protocol qualification via `_native_cpp_names`).

**Status after v1.2 step 6** (superseded by step 7, kept for history): `async.hpp` was down to `CancelledError`, the `Waker` / `ExecutorHandle` POD structs, `ExecutorOps` + the templated thunks + `register_executor_ops_from`, `Waker::wake` + `ExecutorHandle::is_null` C++ method impls, the `executor_ops` plain global, and three small bridges (`make_executor_handle`, `clear_executor_ops`, `executor_register_timer_seconds`, plus `operator<<` for `Waker`). Step 7's `@dynamic Awaker` pivot removed all of it.

**What the v1.1 port left explicitly C++ for the long term**: `Task<T>::from_coro<CoroT>` was a candidate but was ported to TPy alongside the type-erasure stack in v1.2 step 4; `Poll<T>` was a candidate but was ported in v1.2 step 5; the templated thunk machinery (`mark_runnable_thunk` / `spawn_thunk` / `register_timer_thunk`) used by `ExecutorOps` was a candidate that the v1.1 design assumed would stay C++ -- it was removed wholesale by v1.2 step 7's dispatch-model pivot.

### v1.5 -- composability surface

Adds the patterns most async code actually needs. Built on v1's frame model; no new compiler primitives.

| Item | Description |
|------|-------------|
| Sync `with` upgrade | `__exit__(exc_type, exc_val, exc_tb)` + `True`-suppresses semantics. Required prerequisite for `async with` parity. See "Sync `with` upgrade" section. **SHIPPED v1.5 M1.** |
| Class-based `isinstance(exc_val, X)` | `dynamic_cast`-based polymorphic dispatch on `Optional[BaseException]`. **SHIPPED v1.5 M2.** |
| Arbitrary `await` placement (if/while/try) | `await` inside `if`/`while`/`try`/`except` bodies via a localized CFG (built by `tpyc/thir/lower/frame_cfg.py` and published on `THIRResumableFrame`). Prerequisite for the composability features below. **SHIPPED v1.5 M3.** The one `try` shape still refused: a decomposed `try` whose `ReturnException` handler (`except StopIteration`) catches a call in its own body -- such a handler is entered by a failing `@error_return` unwrap, not by a C++ throw, and the decomposed regions have no edge for that. A handler no call in the body can enter is unrestricted. See BUGS.md#frame-try-next-error-return-miscompiles. |
| Sync `for x in xs:` with await in body | CFG-lowered to the universal `::tpy::__iter__` / `__next__` path (iterator + result are frame fields stored as `::tpy::frame_loop_slot<T>` -- `frame_slot` storage whose reads skip the dead-slot check, since only the loop's own emitted code reads them, after its init). One strategy only -- no range-counter peephole inside async functions; peepholes still apply to non-async for-loops. Independent from `async for` (different desugaring). **SHIPPED v1.5 M3.1.** |
| Sync `with X:` with await in body | An `await` in a manager expression of an item after the first is refused (`BUGS.md#with-later-item-await-order`); write nested `with` statements. CFG-decomposed via `WithRegion`. Context manager + as-binding live in coro-frame slots. The MANAGER's form follows its value category (an owning `frame_slot<T>` for an rvalue manager, a borrowing `T*` for an lvalue one); the as-TARGET's is independent of that and is spelled from `__enter__()`'s return type via `::tpy::with_enter_t<CM>`, so C++ picks alias-vs-own at instantiation the way a for-loop element does. An owned manager backing an aliasing target is frame-promoted even when the region is NOT decomposed, since the target outlives the statement and the alias must stay live -- but only when it OWNS what it lends: `__enter__` returning storage it merely passes through (a global) leaves the manager block-scoped, so its `__del__` still runs where CPython drops it. Provenance is followed through the body's local bindings, and anything unprovable reads as owned. Each case body is wrapped in `try { ... } catch (BaseException&) { ... } catch (...) { __exit__; throw; }` so cleanup runs on the throw path. When `__exit__` returns bool, the BaseException catch dispatches to a synthesized post-with case label on suppression. **SHIPPED v1.5 M3.2.** |
| `await` inside `finally` body | CFG-decomposed: the in-flight exception (if any) is saved to a `__finally_exc_<n>` `std::exception_ptr` frame field by the try-region's catch-all (via `std::current_exception()`) which then transitions state to the finally body's entry BB. The finally body lives as its own CFG region; an `AsyncFinallyExit` synthetic stmt at the tail rethrows the saved exception (clearing the slot first). Combined with `except` handlers (the handler-body inner catch saves+transitions the same way) and with `return` inside the try body or any handler (parks the value in `__finally_ret_<n>` + sets `__finally_pending_<n>`; AsyncFinallyExit emits the deferred Poll::ready after the rethrow check). One remaining restriction: nesting two `await`-in-`finally` regions (the inner AsyncFinallyExit would need to forward the pending state to the outer slot). **SHIPPED v1.5 M3.3.** |
| Dead-catch elision around no-throw suspend BBs | Per-case predicate `_case_is_no_throw`: a case body with empty user stmts + Yield terminator whose emplace args are all literals / simple names cannot throw anything in scope (the matching live catch sits on the resume case where poll runs). When the predicate holds, the per-case try/catch wrap is skipped entirely. Saves ~10 lines per such case in generated `.cpp` snapshots; matching C++ compiler output is unchanged (unwind tables already elided the wrap). **SHIPPED v1.5 M3.4.** |
| Async methods on user classes | `async def m(self, ...)` lowers to a per-record coro struct `__coro_<Record>_<method>` with `__self: <Record>&` captured as the first ctor arg (parallels generator-method codegen). The class method declaration returns the coro struct; the inline factory body is `return __coro_Class_method(*this, args)`. `await obj.method(args)` lowers to INLINE mode emplace `(obj, args)`. Lifts the v1 PR2 parser-level rejection. Prerequisite for `async with` (`__aenter__` / `__aexit__` are async methods). **SHIPPED v1.5 M4.** |
| `async with` (cleanup-only) | `async with X as y: body` lowers via M3.3-style CFG synthesis: AsyncWithSetup populates `__with_ctx_<n>` (an owning `frame_slot<CM>` for an rvalue manager, or a borrowing `CM*` field for an lvalue manager so `__aenter__`/`__aexit__` act on the original); Yield BBs drive `__aenter__` / `__aexit__` calls; a synthetic TryRegion-with-CFG-finally re-uses the captured-exc + pending-return machinery so exceptions and returns walk through `__aexit__` correctly. v1.5 M5 ships with `exc_val: None` only (cleanup managers). `exc_val: Optional[BaseException]` inspection requires cross-suspension polymorphic exception storage and is deferred to E9 / Phase 20. Multi-item `async with X, Y:` and direct nesting `async with X: async with Y:` in the same function are rejected today (nested-await-in-finally limit); the workaround is to factor inner managers into an `async def` helper. **SHIPPED v1.5 M5.** |
| `async with` (full inspection) | `__aexit__` with `exc_val: Optional[BaseException]` + suppression semantics. Blocked on E9 (polymorphic exception storage via Box[Throwable]). |
| `async for` | `async for y in ait: body` lowers to `__aiter_<uid> = ait.__aiter__()` setup + a Yield(`await __aiter.__anext__()`) wrapped in a synthesized TryRegion+ExceptRegion(StopAsyncIteration -> break). Body lives outside the TryRegion so a body-side `StopAsyncIteration` propagates instead of being silently swallowed. Reuses M3.1's `__for_itr_<uid>` frame field and the existing except-handler emit machinery -- the `AsyncForIterSetup` synthetic carries an `is_async` flag selecting `it.__aiter__()` vs `::tpy::__iter__(it)`. `else:` clause is parser-rejected (same reason as await-in-for/while-else: break-vs-normal-exit distinction not modelled). Tuple unpack `async for (a, b) in it:` works via the parser's existing `__for_tup_<n>` synthetic-var rewrite. **SHIPPED v1.5 M6.** |
| Generic async free functions and methods | `async def f[T](...) -> T` and `async def m[T](self, ...) -> T` on non-generic classes work with T inferred from arguments at the await site. Every await on a direct call to an async def carries the substituted return type and inferred type-args mapping of the callee, propagated on the `TpyAwait` node via `awaited_inferred_type_args`. Codegen qualifies the sub-coro frame field as `__coro_<name><T_sub>` (free function) or `__coro_<Record>_<method><T_sub>` (method); the callee-side template-header machinery covers the in-class forward decl, factory definition, out-of-line `__poll__`, and friend `operator<<`. Generic TypeParamRef params route through a new `FrameCaptureKind.TYPE_PARAM` storage form (`::tpy::param_val_or_ref_t<T>` for ctor params, `::tpy::val_or_ref_t<T>` for frame fields) so a value-typed T stores by value and an object-typed T stores by reference -- same trait-based pattern non-async generic codegen uses. Unblocks `wait_for` / `gather` / future generic asyncio helpers. Async methods on generic *classes* also work (since the F4 generator-resumable-frame migration phase): the same template-header machinery folds in the enclosing record's `[T, ...]`, the inline factory qualifies the receiver as `Box<T>::take`, and `__self` is captured as `Box<T>&`. **SHIPPED v1.5 M7.** |
| `gather` (homogeneous) | `def gather[T](*tasks: Task[T]) -> Own[_GatherFuture[T]]` -- variadic-positional homogeneous form (all tasks share `T`). Sync factory returning the existing `_GatherFuture[T]` awaitable as `Own[...]` (same pattern as `await create_task(coro)` returning a `Task[T]`); each Task is Rc-cloned into an owned list before constructing the future. After `await`, the user observes a `list[T]` of results in input order. Sidesteps the async-def `*args` codegen gap (BUGS.md) by being sync. **SHIPPED v1.5 M9.** |
| `gather` (heterogeneous) | CPython-shape variadic-tuple form `gather[*Ts](*coros) -> tuple[*Ts]`; needs variadic generics + the async-def `*args` codegen fix in BUGS.md. Will coexist with the homogeneous shapes as an overload (different positional element-type pattern) when both prerequisites land. |
| `gather_list` | `async def gather_list[T](tasks: list[Task[T]]) -> Own[list[T]]` runs N already-spawned tasks concurrently and returns their results in input order. On the first sub-task failure (or outer cancel) `_GatherFuture[T]` propagates `cancel()` to the still-pending siblings, waits for them to settle, then re-raises the first exception observed. TPy-only entry alongside `gather(*tasks)` -- CPython's `gather` is heterogeneous-tuple-shaped. Implementation: hand-written `_GatherFuture[T]` Rc-clones each Task handle into an owned list, then polls each unsettled task on every cycle with the awaiter's shared waker. `Task[T]` grows a `clone()` method (one refcount bump on the underlying TaskState). Outer-cancel observation inside still-running sub-tasks is prompt (the cancel-runnable-mark hook on `Task.cancel()` schedules the slot for immediate poll via a per-Task Waker stamped at `create_task` time, **M10**). **SHIPPED v1.5 M9-M10.** |
| `gather_list_settled` / `Settled[T]` | `async def gather_list_settled[T](tasks: list[Task[T]]) -> list[Settled[T]]` -- the `return_exceptions=True` analog: every task is run to completion and each result is reported as a `Settled[T]` record (exactly one of `value` / `exception` populated). The record shape sidesteps the `T | BaseException` union-in-container slicing + `isinstance(x, Box[Throwable])` gaps; callers discriminate on `entry.exception is not None`. **SHIPPED (gather_settled follow-on).** |
| `Event` | `asyncio.Event` -- boolean completion signal (the no-payload analog of `Future`). `set` / `clear` / `is_set` / `wait` match CPython; `await event` is a TPy shorthand for `await event.wait()`. Single-awaiter v1. Built on the same `Waker`-parking shape as `Future[T]`. (Listed under v2 sync primitives below, but shipped early alongside the gather/wait_for work since it needs no new machinery.) **SHIPPED.** |
| `wait_for` | `async def wait_for[T](coro: Own[Cancellable[T]], timeout: float) -> Own[T]` races the inner coroutine against a steady-clock deadline. On expiry, cancels the inner and pumps it through any `finally`-with-await cleanup before raising `TimeoutError`. Inner exceptions other than `CancelledError` propagate unchanged. The deadline starts at the first poll, and a positive `timeout` never expires before the inner has run to its first suspension (CPython arms its timeout with `call_at`). A non-positive `timeout` triggers the deadline on the first poll, but the inner still runs up to its first `await` first, where CPython never starts it (BUGS.md#coroutine-cancelled-before-first-poll-runs-body). Outer-cancel of a `wait_for` task propagates through to the inner -- the resume-case cancel-check (in every async-def coro frame, M8) calls `cancel()` on the in-flight sub-coro before polling, so the inner observes `CancelledError` at its suspension point and can run `finally`-with-await cleanup before the cancellation surfaces. Implementation: `_WaitForFuture[T]` hand-written awaitable holds the inner as `Box[Cancellable[T]]` constructed directly from the moved-in `coro` param. **SHIPPED v1.5 M8.** |
| `TimeoutError` | Built-in exception type. Re-exported from `builtins`; the C++ side is `tpy::TimeoutError` inheriting `Exception`. **SHIPPED v1.5 M8.** (`StopAsyncIteration` shipped in v1.5 M6.) |
| Borrow-return ABI | The async return convention mirrors sync's, per the declared return: the return converts at `async_payload_slot` (`tpyc/thir/lower/context.py`) from the declared return's `ResultPosition.ASYNC_PAYLOAD` classification (`classify_result_representation`), through the sync return's one result sink. `-> C` (bare reference type) is a borrow contract -- the Poll payload is a pointer (`Poll<C*>`), a direct `await` binds an aliasing `C*` frame field, sources gate like sync borrow returns, and a suspending finally parks the pointer (alias-correct). `-> Own[C]` moves (Own is normalized out of `Cancellable[T]`'s type arg, so `Own[Cancellable[T]]` consumers unify; `run`/`wait_for`/`gather_list` are `-> Own[T]` accordingly). Generic `-> T` splits per instantiation via `val_or_ptr_t<T>` (the `to_val_or_ptr` return lift). A tuple with a reference or open-`T` element (and otherwise plain values) classifies `RESULT_TUPLE`, the sync tuple return's form (`to_cpp_return`: `Poll<std::tuple<int32_t, C*>>`, `std::tuple<::tpy::val_or_ptr_t<T>, ...>`); the payload type, the await lift slot (a borrowing lift is a bare `BORROW_TUPLE` field, not an owning `frame_slot`) and sema's borrow verdict (`async_result_aliases`, per element per instantiation) all read that classification. Every other tuple keeps storage form. A `return await` forwards the awaited payload as is, so a borrowing tuple forwarded into a storage tuple is refused (`res.return_await_form`) until the awaited result is a THIR value (TODO.md); an owned tuple into a borrowing one, or a borrowing tuple rooted in the forwarder's own local or temporary, is sema's "Cannot return this tuple" error, as in sync. Borrow-returning coroutines are DIRECT-AWAIT-ONLY: erasure surfaces (`Own[Cancellable[T]]` args, `Awaitable`-protocol slots, erased handle bindings) reject at sema with the `Own[C]` fix-hint (for a tuple, each borrowing element wrapped: `-> tuple[int32, Own[C]]`) -- task result slots (`TaskState.result: UninitStorage[T]`) are owned and outlive the borrow's source. Unblocks `__aenter__ -> Self: return self` (`async with server as s`). Pointer-variant Union / recursive-union-wrapper returns still keep storage form (BUGS.md). **SHIPPED.** |

### v2 -- breadth

Library breadth + first real I/O. Each item is sized to land independently.

| Item | Description |
|------|-------------|
| Sync primitives | `Lock`, `Semaphore`, `BoundedSemaphore`, `Queue` **SHIPPED** (FIFO `_WaitQueue` waiter queue a cancelled waiter leaves (see Cancellation), `async with` for the locks; mirror the early-shipped `Event`; `BoundedSemaphore` is a `Semaphore` subclass whose `release` rejects an over-release; `Queue[T]` adds getter/putter/joiner waiter sets + `maxsize`/`join`/`task_done`). All built on the same `Waker`-parking shape. |
| Multi-awaiter `Future[T]` | If single-awaiter v1 turns out to be limiting in practice. |
| Task introspection | `Task.add_done_callback`, `get_name`, `set_name`, `done`, `result`, `exception`. |
| `Reactor` interface | **SHIPPED (M1)** -- the `Reactor` protocol in `asyncio/_executor.py`, designed against epoll. Concrete-typed on the executor for M1; making it a swap-in (`@dynamic` field + `asyncio.run` factory arg) is a follow-up. |
| First I/O reactor | **SHIPPED (M1)** -- `EpollReactor` (epoll on Linux, kqueue on macOS / *BSD via the shared `tpy_epoll_*` C ABI) + fd-backed awaitables (`_SockRecv` / `_SockSendAll`) + the low-level loop surface `asyncio.get_running_loop().sock_recv / sock_sendall` on non-blocking sockets (`socket.setblocking`). See "I/O reactor" below. |
| `sock_accept` / `sock_connect` | **SHIPPED (M2)** -- `_SockAccept` / `_SockConnect` awaitables in the same shape; `loop.sock_accept(sock)` -> `(conn, addr)` (conn non-blocking), `loop.sock_connect(sock, addr)` (non-blocking connect + `SO_ERROR` check). Unblocks real async TCP client/server (`tplib/async_echo_*` in the `tpy-examples` repo). |
| asyncio streams | **SHIPPED** -- client: `open_connection` -> `StreamReader` (`read`/`readexactly`/`readline`/`readuntil`/`at_eof`) + `StreamWriter` (`write`/`drain`/`close`/`wait_closed`/`is_closing`) over the reactor, sharing the socket via `Rc[socket]`; `IncompleteReadError`. server: `start_server(handler, host, port)` -> `Server` (background accept loop running the async `handler` per connection on the async-fn->Callable coercion; `serve_forever`/`close`/`getsockname`/async-with). `StreamReader.readuntil(sep)` SHIPPED (the async-def `bytes`-param coro-frame gap is fixed -- str/bytes params are captured owned); `limit`/`LimitOverrunError` still deferred. |

#### I/O reactor (v2 M1, SHIPPED)

The reactor is the executor's second wake source alongside the timer heap.
All TPy + a thin reactor binding (epoll on Linux, kqueue on macOS / *BSD).

- **`Reactor` protocol** (`asyncio/_executor.py`): `register_fd(fd, events,
  waker)` / `unregister_fd(fd)` / `poll(timeout_ms)` / `count()` / `close()`.
  (`register_fd`, not `register` -- `register` is a reserved C++ keyword and
  the structural-conformance concept would emit an unparseable
  `t.register(...)`.) Designed against epoll; the kqueue backend implements
  the same surface at the C-ABI level (an io_uring one could too).
- **`EpollReactor`**: owns an epoll fd + a single-waiter `fd -> Waker`
  registry. One-shot: a fired fd is `EPOLL_CTL_DEL`'d before its waker is
  woken, so the awaitable re-arms on its next would-block. RAII-closes the
  epoll fd. Single waiter per fd (read OR write at a time) suffices for the
  M1 surface; independent read+write waiters on one fd is deferred.
- **Executor integration**: a lazily-created `reactor` field (a pure-timer /
  pure-CPU program never opens an epoll fd). When no task is runnable,
  `wait_for_event` blocks in `epoll_wait` bounded by the nearest timer
  deadline (-1 == forever when only fds are pending), then fires expired
  timers; it returns `False` (the
  "no progress possible" condition) only when neither timers nor fds are
  pending. The timer-only fast path keeps using `sleep_until_steady`.
  `run_until` runs one batch of ready tasks per loop iteration, the way
  CPython's `_run_once` runs the callbacks ready at its start: `run_batch`
  polls the tasks queued when it starts, and a task woken or spawned
  meanwhile (a `set`, a `put`, a released `Lock`) runs in the next batch.
  Between two batches the loop polls the reactor without blocking
  (`poll_without_waiting`) and fires due timers when tasks are still
  runnable, or blocks in `wait_for_event` when none is, then delivers
  pending signals -- so a task looping on `await asyncio.sleep(0)` cannot
  starve timers, I/O or a Ctrl-C. A task woken by fd readiness or a due
  timer runs one batch later than that: in CPython the ready fd / timer
  callback runs in the batch after the wait and only completes the future
  the task awaits, whose wakeup (a `call_soon`) runs in the batch after.
  The executor stages those wakes (`staged_q`) and queues them behind the
  wakes of the batch that follows the wait; a task that wakes a staged
  task during that batch (a `cancel()`, an `Event.set`, the Ctrl-C
  handler's cancel of the root) moves it into the next batch at that
  point, as CPython schedules the wakeup where the future completes and
  the timer / reader callback then finds it done. When the root
  completes, the loop runs one more iteration -- a non-blocking poll,
  signal delivery and one batch -- before it returns, as CPython's stop
  is itself a callback the root's completion schedules, so the tasks
  runnable then take one more step before the shutdown drain cancels them.
  **Scheduling boundary.** Task interleaving follows CPython's loop for
  `sleep(0)` batches, timer and I/O wakes (the one-batch hop), cancels and
  the stop after the root. The executor queues tasks, not callbacks, so
  the exact order in rarer races can differ: `wait_for` decides its
  timeout by the clock at its next poll
  (BUGS.md#asyncio-wait-for-timeout-by-clock), and a `gather` reaches its
  awaiter one batch earlier than CPython's two callback hops
  (BUGS.md#asyncio-gather-wake-one-pass-early).
  Modelling the loop as CPython's callback queue is the TODO.md entry
  "Model the asyncio loop as CPython's callback queue".
- **fd awaitables + surface**: `_SockRecv` / `_SockSendAll` / `_SockAccept` /
  `_SockConnect` are hand-written awaitables (not `async def`s -- the retry
  loop parks by returning Pending + arming the reactor). Each holds a
  `Ptr[socket]` and drives the `socket` methods
  (`recv` / `connect` / `getsockopt_int`, the private `_send_from` =
  offset-advancing `send`, and the private `_accept_nonblocking` = `accept`
  + setblocking), parking when they raise
  `BlockingIOError` -- mirroring CPython's
  `loop.sock_*`, which catch EAGAIN/EINPROGRESS off the same public methods
  rather than reaching into socket internals. `socket._raise_errno` is the
  single errno->exception map (BlockingIOError on EAGAIN/EWOULDBLOCK/
  EINPROGRESS, else SocketError). `EventLoop.sock_recv` / `sock_sendall` /
  `sock_accept` / `sock_connect` are thin sync factories returning them (the
  `gather(...) -> Own[...]` shape); `asyncio.get_running_loop()` returns the
  `EventLoop`. `socket.socket.setblocking(False)` (an fcntl `O_NONBLOCK`
  helper) is the prerequisite.
- **reactor binding**: `lib/tpy/_bindings/posix_epoll.py` over flat
  `tpy_epoll_*` wrappers in `runtime/cpp/src/stdlib/epoll_impl.cpp` (the real
  `<sys/epoll.h>` lives only there -- the packed `struct epoll_event` and the
  `EPOLL*` macros never enter a TPy-generated TU; mirrors `socket_impl.cpp`).
  That one file holds two backends behind the same flat ABI: epoll on Linux,
  kqueue on macOS / *BSD (the kqueue branch maps the EPOLLIN/EPOLLOUT bits onto
  EVFILT_READ/WRITE and emulates epoll's level-triggered, caller-disarmed
  semantics), so `EpollReactor` and the rest of `asyncio/` are unchanged across
  platforms.

`sock_accept` / `sock_connect` shipped in M2; the streams layer
(`open_connection` + `start_server` -> `StreamReader`/`StreamWriter`) shipped on
top. Deferred (TODO.md): `StreamReader.readuntil` `limit`/`LimitOverrunError`
(the method shipped); swap-in reactor
(`@dynamic`-typed field + `asyncio.run` factory arg); independent read+write
waiters on one fd; the `runnable_q` / per-fd structures' scaling.

### v3+ -- post-v2

Independent extensions, listed in no particular order. Each is its own design exercise; treat as a placeholder rather than a plan.

| Item | Why it's later |
|------|---------------|
| Additional reactors (io_uring, asio, libuv) | One `Reactor`-protocol backend in v2 validates the interface; alternatives can follow. (kqueue already ships as a C-ABI-level backend in `epoll_impl.cpp` for macOS / *BSD, transparent to the `Reactor` layer -- a *protocol*-level swap-in is the remaining work.) |
| Multi-threaded executor | Requires E1 (Send/Sync) progress; opt-in, single-threaded path keeps working. |
| `@error_return` async (`await foo()?`) | Cross-tier composition needs its own design. |
| Async generators (`async def` + `yield`) | Combines two state machines. |
| `__await__` adaptation | For user CPython interop. |
| `@noalloc` async | Frame allocation control. |
| Subprocess, signals, DNS, SSL | Each its own integration with the v2 reactor. |
| `asyncio.Future` cross-thread completion | Multi-threaded extension. |

### Future extension (separate refactor)

| Item | Description |
|------|-------------|
| Migrate generators onto resumable-frame | Tracked in TODO.md (Refactor). Generators today have their own statement-level codegen; once async ships, the language has two parallel state-machine codegens. Migration unifies them. |

---

## Goals

1. **Standard Python `async def`/`await` syntax** that runs in TPy-compiled form and (within the v1/v1.5 surface) under CPython without source changes.
2. **Performance comparable to native C++ async stacks.** 100k-connection-class workloads must be reachable, even if v1 doesn't ship the I/O reactor needed to demonstrate it.
3. **Composability with the rest of TPy**: integrates with the exception model, value-type ownership, etc.
4. **A user-replaceable asyncio surface** so tplib (or user code) can ship its own scheduler, reactor, and primitive set without touching the language.
5. **Path to LLVM backend**: the lowering must not depend on C++20 coroutines or any other C++ compiler feature. State-machine codegen we own end-to-end.

## Non-goals

- Full CPython `asyncio` surface. v3+ may grow more, but `EventLoopPolicy`, custom loops, and the older callback-style API are out of scope.
- A real I/O reactor in v1; a public `Reactor` protocol before v2.
- Multi-threaded executor before v3.
- Async generators, `__await__` adaptation, `@noalloc` async, `@error_return` async in v1.

---

## Design principles

1. **Compiler emits the state machine.** `async def` lowers to a TPy struct with a `poll(waker) -> Poll[T]` method. C++20 coroutines are not used.

2. **Awaitability is structural.** A type is awaitable iff it has the right `poll` method. Same model as `Iterator[T]`.

3. **Single-threaded by default.** v1 executor is single-threaded; no `Send`/`Sync` constraints surface. Public APIs stay neutral on threading.

4. **Exception-based cancellation.** `Task.cancel()` injects `CancelledError` at the next suspension point (one requested during the task's own poll at the next real suspension, or as the task returns -- CPython's `_must_cancel`; see "Cancellation" below).

   **Graceful shutdown on SIGINT (SHIPPED).** `asyncio.run` handles Ctrl-C for the duration of the run as CPython's asyncio.run does: the first Ctrl-C cancels the root task (so its `finally`/`__aexit__`/`wait_closed` cleanup runs via the normal cancellation path above, and spawned tasks are cancelled by the run's teardown), then `run` raises `KeyboardInterrupt`; a second Ctrl-C raises `KeyboardInterrupt` where it is delivered (in the running coroutine, or out of the loop), and the run's teardown first cancels every unfinished task once more, the root included (CPython's `Runner.close` -> `_cancel_all_tasks`), so a hung cleanup `await` ends with `CancelledError` and the cleanup around it runs; the teardown drain is bounded and does not wait on timers or I/O (BUGS.md#asyncio-drain-no-wait). Any exception that leaves `run_until` (the second Ctrl-C, a task's `SystemExit` / `KeyboardInterrupt`, the no-progress `RuntimeError`) takes that path; a normal completion only cancels the spawned tasks. The mechanism is CPython's Runner's: when SIGINT is at `signal.default_int_handler` as the run starts, `_SignalScope` installs `asyncio._on_sigint` as SIGINT's handler (`signal._install_run_handler`) -- an ordinary user handler of the runtime's process-wide signal layer (`runtime/cpp/src/stdlib/signal_impl.cpp`, behind `posix_signal`; see LANGUAGE_FEATURES.md "Ctrl-C (SIGINT) -> `KeyboardInterrupt`"), whose async-signal-safe `SA_RESTART` handler sets a flag and writes a wake fd (an `eventfd` on Linux, a self-pipe on macOS / *BSD, which lack `eventfd`). `_on_sigint` calls `Executor.on_sigint`, which counts the Ctrl-C in `Executor.interrupt_count` and cancels the root task on the first (requested from a check point inside another task's poll it takes effect at the root's next suspension; one requested during the root's own poll is held in `TaskState.must_cancel` until that poll returns, as CPython's `Task._must_cancel`: an `await` that completes without suspending still runs, a Pending poll hands the cancel to the frame and wakes the root to take it at that suspension, and a Ready one ends the root cancelled with its value dropped) and raises `KeyboardInterrupt` on a later one. At the end of the run, before the shutdown drain (CPython's Runner restores its handler before `close()`, so a Ctrl-C during the drain raises `KeyboardInterrupt` instead of cancelling the root again), `_SignalScope.restore_sigint` puts `default_int_handler` back only while `_on_sigint` is still the handler (compared by function identity), so a `signal.signal(SIGINT, ...)` made inside the run replaces it for the rest of the run and stays afterwards. Like every handler, it runs in the coroutine that reaches a synchronous check point, or from the loop: `_SignalScope` (`posix_signal.async_begin()` / `async_end()`) registers the wake fd in the reactor, so a signal wakes a blocked `epoll_wait` / `kevent` race-free (the byte is pending even if the signal lands just before the wait), and `run_until` calls `posix_signal.async_deliver()` after each wait, the non-blocking poll between two batches of ready tasks included (it runs a handler only when something is pending); after a wait the wake fd fired on (the one-shot reactor no longer holds it) the delivery also drains the fd with nothing pending, so a byte left by a delivery that raced a signal does not keep the reactor firing, and the loop re-registers the fd, because the reactor disarms an fd once it fires -- a wait that ended on I/O or a timer pays no read. A delivery drains the fd before clearing the flag, so a signal landing in between is never lost. Without a process-level layer (`--no-main` / extension builds) `async_begin()` arms one, with the SIGINT handler, for the run and `async_end()` restores the host's (`_on_sigint` is installed there too, through `tpy_signal_set_for_run` -- SIGINT only, the one disposition the run's disarm restores -- which the public `signal.signal` refuses on a layer the run armed itself); with SIGINT inherited as ignored, off the thread that armed the layer, or inside a `tpy::DeferSignals` scope (a run started from a `__del__` or another cleanup body, where delivery is deferred past the body), the run handles no SIGINT (CPython installs its handler only on the main thread over the default one). Two deliberate consequences: SIGTERM keeps its default (terminate), matching CPython (graceful SIGTERM is a divergent enhancement, see TODO.md); and because the wake fd keeps the reactor fd-count >= 1, the "no progress possible" deadlock guard is suppressed during a signal-armed run (also CPython-faithful -- it has no such guard).

5. **Minimal compiler surface, maximal library surface.** Compiler knows about a small set of types in `tpy`; everything user-facing lives in `asyncio` and is replaceable.

6. **CPython source compat within scope.** v1/v1.5 surface runs unchanged in both. We don't promise compat for unsupported `Task`/`Future` methods or for asyncio modules outside the supported set.

7. **New resumable-frame abstraction; don't extend generator codegen.** Owning the lowering preserves the LLVM-backend path; absorbing generator codegen would be its own large project. Migrate generators later.

8. **No dependency on `@dynamic` for v1.** `Task[T]` storage is a purpose-built type-erased poll-box, independent of TPy's `@dynamic` protocol infrastructure (which doesn't support generic protocols or owning fields today, and we don't want to block on advancing it).

---

## Decisions (locked)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Lowering | New shared resumable-frame abstraction; state-machine struct with `poll(waker) -> Poll[T]` | Owning the lowering preserves the LLVM-backend path. |
| Awaitable protocol | Structural; type is awaitable iff it has `poll(self, waker: Waker) -> Poll[T]` | Matches `Iterator[T]`. Zero-cost dispatch via monomorphization. |
| `Poll[T]` representation | Custom `tpy::Poll<T>`: tagged value with `Pending` and `Ready[T]` states (special-cased for void/reference/move-only/non-default-constructible T) | Cleanest API; alternatives (`std::variant`, `std::optional`) have known holes. |
| `Coroutine[T]` value model | Single-use, must-use value type; sema enforces consumption-on-await-or-Task-wrap; sub-coroutines live as in-frame fields where statically known | Avoids per-call heap allocation for deep async chains; "single-use" matches CPython. |
| `Task[T]` heterogeneous storage | Purpose-built C++ runtime poll-box: `Task<T>` holds `unique_ptr<AsyncFrameBase<T>>`; `AsyncFrameImpl<CoroT>` wraps a concrete coroutine frame and forwards `poll`. Same pattern as `std::function`. | Self-contained C++ template, ~50 LOC of runtime. Independent of `@dynamic` infrastructure (which doesn't support generic protocols / owning fields today). |
| Executor threading | Single-threaded for v1 | No `Send`/`Sync` work needed. 100k-conn workloads are I/O-bound. |
| Cancellation | Exception-based: `cancel_pending` flag, throw at resumed-await position, propagation through C++ native exception mechanism (per-case try/except/finally re-establishment) | Matches CPython. No manual unwind tracking. |
| Exception storage in `Task` | `std::exception_ptr` to preserve dynamic type after catch | C++ exceptions thrown by value, caught by reference; can't store as `BaseException` value without slicing the dynamic type. |
| `@error_return` interaction | Mutually exclusive with `async def` in v1; sema rejects "not yet supported" | Defers cross-tier design. |
| Naming | CPython names (`Awaitable`, `Coroutine`, `Task`, `asyncio.Future`) | Familiar. |
| Where it lives | `tpy` for compiler-referenced primitives; `asyncio` for the library API | `import asyncio` works the same in both. |
| `lib/cpy/asyncio.py` stub | Not shipped | A stub `from asyncio import *` would import itself via PYTHONPATH. CPython phase uses CPython's stdlib `asyncio`. |
| Public `Reactor` protocol | Out of v1 (v2 item) | Shape will follow the first real backend. |

---

## Coroutine value model

`Coroutine[T]` is the type returned by `async def`. Each `async def` lowers to a distinct generated struct conforming to `Awaitable[T]`.

An **await-bound local participates in auto-move like any other owned local**: `p = await make()` followed by a last use of `p` moves at that use, whatever the sink (call arg, container insert, field write, return). The bind assigns a frame field rather than declaring a C++ local, so codegen registers it at the resume-bind seam (`gen_async.py`) instead of at the var-decl arm; missing that registration is what made a `@nocopy` payload emit an uncompilable copy. Moving out of a frame field is safe under loop re-entry because the next read is preceded by the next iteration's write.

### Single-use, must-use semantics

A `Coroutine[T]` value is **single-use** (consumed by `await` or `Task` wrap) and **must-use** (constructing one and dropping it without consumption is a sema error). Concretely:

- `await x` consumes `x`. After this, `x` is inaccessible.
- `Task(x)` / `create_task(x)` consumes `x` into a heap-allocated Task.
- `helper(x)` -- passing a coroutine to a function -- moves ownership to the helper. The helper must consume it (or pass it on); sema tracks this transitively.
- Returning a coroutine moves it to the caller, who must consume it.
- A coroutine value at end of scope without any consumption is a sema error.
- Storing a coroutine in a list is allowed (the list owns it); the list must eventually pass each element to `await` or `Task`. (Concrete sema rules for containers covered in Open Questions; v1 may restrict to homogeneous lists for `gather`.)

This matches CPython (a coroutine raises if awaited twice, and "coroutine was never awaited" warns at GC time). The closest existing TPy analog is `Own[T]`; the implementation can lean on the same lifetime tracking infrastructure.

**SHIPPED (bound coroutines / create_task de-intrinsic)** with these deltas
from the spec above: a bound coroutine holds its CONCRETE frame inline
(`std::optional<__coro_*>` local / frame field; internal ConcreteCoroType
subtyping Cancellable[T]) -- binding and `await c` never allocate; the one
heap allocation (the `make_adapter` wrap into `unique_ptr<Cancellable<T>>`)
happens exactly at type-erasure boundaries: create_task/run args,
`Own[Cancellable[T]]` params/returns, and template-frame callees
(static-protocol / Fn params). Consumption moves the handle. A concrete
binding holds one frame type (mixed rebind/branch-bind rejected -- bind
to a new name); recursive bindings are rejected like inline recursive
awaits (infinite-size by-value embedding), with create_task as the
named escape (the Task is the heap indirection). Bound async-METHOD coroutines
borrow their receiver until consumption (a temporary receiver lives for the
binding's statement, BUGS.md#frame-handle-outlives-fresh-argument), and warn on receiver-escaping consumption
(create_task / return). Never-consumed and
rebind-over-unconsumed are compile *warnings* (CPython's RuntimeWarning
severity), not errors; double-consume and use-after-move are errors.
Container storage (the list case above) is NOT supported (`Box[Cancellable]`
is the owned-storage spelling); module-scope bindings are rejected; so is
any borrow of a handle (protocol-annotated alias, bare-protocol borrow
param, ternary over handles) -- handles are consume-only. `run` /
`create_task` additionally enforce CPython's coroutine-only contract
(TypeError for create_task, ValueError for run) at compile time as a
STATIC approximation of `iscoroutine`: the arg's static type must be
`Cancellable[T]` itself, not a merely-conforming awaitable (`Task`,
`Future`, user records). The approximation cannot see through laundering
(a conforming record behind a `-> Own[Cancellable[T]]` factory passes and
runs where CPython raises) -- declared divergence, crash-direction under
CPython.

### Where the frame lives

| Context | Allocation |
|---------|-----------|
| Local in `async def` (`x = some_coro()`) | Stack value, until consumed by `await` or `Task` wrap. |
| Awaited inside `async def` (`await some_coro()`) | Moved into a frame field (`__sub_*`) of the parent coroutine's frame -- *when statically known*. Otherwise (e.g. dynamic awaitable held via `Task`), its own heap allocation. |
| Wrapped in `Task` (`create_task(coro)`) | Heap-allocated. The Task owns the heap allocation; address is stable for the task's lifetime. |
| Stored in a list/dict | Stored as the value type (move-only). The container owns it. When awaited, moved into a frame field or wrapped in a Task. |

### Top-level allocation

For a chain `f -> g -> h` where each `await`s the next, *and where each sub-coroutine type is statically visible at its `await` site*, only the top-level Task heap-allocates. `g`'s frame is a field inside `f`'s frame; `h`'s frame is a field inside `g`'s. All in one heap block.

When the awaited type isn't statically known (e.g. awaiting a `Task[T]` whose inner coroutine type is erased, or awaiting through a dynamic protocol), the inner coroutine has its own (small) heap allocation. This is unavoidable cost for dynamic dispatch -- same as Tokio's `Box<dyn Future>`.

### `Task[T]` storage

`Task[T]` is a purpose-built type-erased poll-box, written by hand in the runtime:

```cpp
namespace tpy {

template <typename T>
struct AsyncFrameBase {
    virtual Poll<T> poll(Waker waker) = 0;
    virtual void cancel() = 0;
    virtual ~AsyncFrameBase() = default;
};

template <typename T, typename CoroT>
struct AsyncFrameImpl : AsyncFrameBase<T> {
    CoroT coro;
    explicit AsyncFrameImpl(CoroT&& c) : coro(std::move(c)) {}
    Poll<T> poll(Waker w) override { return coro.__poll__(w); }
    void cancel() override { coro.__cancel_pending = true; }
};

template <typename T>
class Task {
    std::unique_ptr<AsyncFrameBase<T>> frame_;
    // ... task state, result/exception storage, cancel state, etc.
public:
    template <typename CoroT>
    Task(CoroT&& c) : frame_(std::make_unique<AsyncFrameImpl<T, CoroT>>(std::forward<CoroT>(c))) {}

    Poll<T> poll(Waker w) { return frame_->poll(w); }
    void cancel() { if (frame_) frame_->cancel(); }
};

} // namespace tpy
```

About 50-80 LOC of runtime template code. One virtual call per Task poll (the same vtable cost any type-erased poll-box pays). Static `await` of a known coroutine type still goes through structural `Awaitable[T]` -- zero-cost via monomorphization.

This is independent of TPy's `@dynamic` protocol mechanism. `@dynamic` doesn't currently support generic protocols (`Awaitable[T]` is generic over T) or owning fields without `Box[P]`; both are tracked as future items in `docs/DYNAMIC_PROTOCOL_DESIGN.md`. Building Task on `@dynamic` would block v1 on advancing those features. The hand-written poll-box ships immediately.

### Parameter capture

Async params become frame fields; the capture rule depends on whether the coroutine can outlive the calling scope (as it can for any `create_task`'d coroutine):

- **Value types** (int, float, tuple, etc.): copied into the frame.
- **View-family `str` / `bytes`** params -- bare or `str | None` / `bytes | None` (`is_owned_in_coro_frame`): captured OWNED. The factory/ctor take the borrow form (`string_view` / `span`, or the nullable `optional<view>`) so the call stays zero-copy, but the frame field is the owned storage (`std::string` / `tpy::bytes`, wrapped in `std::optional` for the nullable forms) -- the borrow is copied in once at frame construction (`view_owned_copy_init`), so it survives suspension instead of dangling on a temporary argument. Explicit view types (`StrView` / `BytesView` / `Span[T]`) have no owned form and stay borrow-form (the zero-copy escape hatch).
- **`Own[T]`** params: moved into the frame.
- **Reference types** (list, dict, classes): borrow-checker enforces that the referent outlives the coroutine. For coroutines that are immediately awaited (synchronous-shaped `await some_async(items)`), this is provable and the borrow is fine. For escaping calls (`create_task(some_async(items))` where `items` is local to the caller), the borrow checker rejects it -- the caller must pass `Own[T]` (move ownership in) or wrap in `Box`. The capture is `const T&` when the body never mutates the parameter: the frame reads the same Phase-2 const-borrow verdict the non-resumable twin's signature does, so a caller holding only its own const borrow can drive the coroutine, and every frame slot derived from that capture (loop iterators, a pointer-form local bound out of it, an `@auto_readonly` view over it) follows the const spelling.
- **Pointer-repr `Optional[NonValue]`** params (`T | None` where `T` is a reference type): stored as `T*` (or `const T*` for `readonly[T | None]`) in the frame, mirroring sync's `const T*` parameter shape. Same `nullptr`-doubles-as-uninitialized-and-None convention as the matching hoisted-locals row below. The caller-side `&`-lift is applied at the sub-future `emplace(...)` call site by the same `_gen_optional_ptr_arg` coercion sync uses.
- **Generic `T | None` params**: the same deferral, through `opt_val_or_ptr_t<T>` -- `std::optional<T>` for a value-typed T at instantiation, `T*` for an object-typed one -- as both the ctor parameter and the frame field. Every leaf read is form-neutral (`*p` / `p->x` read both forms; the None test renders `::tpy::opt_has_value(p)`), so the frame needs no coro-specific shape.
- **Generic `T | None` results and locals**: an `async def f[T](x: T) -> T | None` polls `Poll<::tpy::opt_val_or_ptr_t<T>>`, the sync result's form, and a `T | None` frame local bound only by declarations, assignments and walruses is a field of that trait form (`::tpy::opt_val_or_ptr_t<T> p{};`), written through the same conversion as the sync local. A local some `for`, `with`, unpack, `match` or `except` target binds keeps the frame form, which has no conversion into the trait (refused at the target, BUGS.md#generic-optional-loop-target-refused).
- **Generic `TypeParamRef` params** (M7): the value-vs-reference choice is deferred to the C++ instantiation site via the `param_val_or_ref_t<T>` / `val_or_ref_t<T>` traits. The ctor takes `::tpy::param_val_or_ref_t<T>` -- the instantiation's own parameter form: the value itself at a scalar or ValueType record, the view at `str` / `bytes`, `const T&` at `int` / `String` / a tuple, `T&` for object-typed T; the frame field is `::tpy::val_or_ref_t<T>` (`T` for value, `T&` for object), initialized through `::tpy::param_handoff<T>`, so a by-value parameter moves in and a view or `const&` one is copied in (same as the explicit value-type case above), and an object-typed T borrows (same as the explicit reference-type case). The borrow-checker rule for the latter is the same as for the explicit reference-type case above.

For the borrowing shapes (reference types, pointer-repr `Optional[NonValue]`, pointer-variant union), the sub-coro frame stores a pointer/reference *into the argument*. When that argument is an **rvalue temporary** (`await f(Dog("x"))`), materializing it as a local of the suspending `case` block would dangle the moment the case exits via `continue`. The argument is seated where it is lowered, like every temporary a generator or coroutine factory's handle keeps (the keep plan, `plan_keeps` in `tpyc/thir/lower/frame_seat.py`, read where every argument temp is created, `held_temp`): it crosses the `await`, so it lives in a `__head_arg_N` holder of the awaiter's frame, filled where it is evaluated -- `__head_arg_0.emplace(Dog("x"))` -- and the borrow points at a frame field that outlives the sub-coro. A tuple literal's temporary elements take a seat each. Four rules decide every such seat, in a resumable body as in an ordinary function: (1) a fresh argument lives for its statement, and an `await` inside the statement is part of it -- so a temporary an awaited call's argument or receiver borrows (`await co(wrap(Src(1))[1])`, `await collect(make(n)[2:12])`, `await make_pair(i, 2).left.add(1)`) sits in a `__head_arg_N` holder across the suspension; (2) a compound statement's head keeps every fresh value its loop object may borrow until the statement ends; (3) a resumable frame holds those kept temporaries in frame slots, one per site, reassigned on each loop pass; (4) a fresh value at a parameter the callee writes is passed as a mutable lvalue (`as_mut_lvalue`). No lifetime shape is refused here: a handle that outlives those seats -- a `Task`, a yielded view, a pointer the callee stores, a loop or `with` target carrying a borrow out of the pass -- dangles exactly as its sync twin does, and is MIR's to warn (BUGS.md#frame-handle-outlives-fresh-argument). An argument at a structural protocol parameter is handed to the sub-coro as the rvalue it is, which then owns it. Stable-lvalue args (names, field chains) and `None` are left in place.

This is escaping-closure semantics; reusing whatever TPy's existing closure capture rules require. A reference borrow that escapes a non-async closure is already rejected; async inherits the same rule. (If gaps surface in TPy's closure-borrow tracking, they're shared bugs.)

---

## Resumable-frame abstraction

The compiler-internal abstraction shared by `async def` lowering (and, eventually, generators) is a **resumable frame**: a struct that holds suspended state and a method that resumes it.

### Components

| Component | Description |
|-----------|-------------|
| State integer | Discriminates which suspension point to resume from. `S_INITIAL = 0`, `S_RESUME_<n>` for each suspension in source order, `S_JOIN_<n>` for control-flow joins, `S_DONE`. A state whose case would only re-dispatch (`__state = S_X; continue;`) -- read off the CFG by `_redispatch_target`: a chain of blocks that emit no statement (`pass`, a docstring, the setup of a loop whose source is its own iterator) and leave no region with cleanup, ending in a `Fall` onto another case or in an `await` of an already-bound coroutine -- shares its target's case: its label is stacked onto the target's, so a loop pays one dispatch per iteration. Such a body carries no region `try` and no narrowing re-extraction, since it can neither throw nor read. |
| Body placement | A templated frame (type params, a protocol-typed param, a deduced-type slot -- an `Fn` param, a genexpr's capture --, a method on a generic class) defines its body and factory inline next to its struct in the header, where another module that reaches it instantiates them. A generator expression's frame created by a plain `.cpp` body is not in the header at all: it is emitted whole, in an anonymous namespace, above that body (docs/COMPREHENSION_DESIGN.md "Where the frame is emitted"). A non-template generator's `__next__` of at most 40 rendered lines is defined `inline` in `<mod>_inl.hpp` (a genexpr's, in a module that emits no such file -- none of its genexprs sits in a method, a generator or an `async def` --, goes to the `.cpp`): the consumer calls it once per element, gcc inlines it only when it is declared `inline` (even under LTO) and its definition is in the consumer's TU, and the win fades with size (measured, consumer in another module: -24% at 29 lines, -2% at 77, none past ~84). A larger body stays out-of-line in the module's `.cpp`. The bodies cannot sit in the `.hpp` itself, because a header inside an include cycle (a package and its submodule, or an import cycle) is parsed before the headers it depends on are complete. Every `.cpp` includes, at the end of its own include block, the `_inl.hpp` of each module it can reach (transitive imports, their parent packages, the implicit stdlib) whose generators are not all defined in its header (a generator function or a method of a non-generic record, in either case without explicit type params of its own), its own included. Finally helpers, nested defs, the factory and every non-template async `__poll__` stay in the `.cpp`; moving `__poll__` has not been measured. |
| Captured params | Frame fields per the capture rules above. |
| `for` loop fields | A loop whose body suspends keeps its iteration state in the frame: the source slot `__for_src_N` (only when the frame HOLDS the source: a fresh value, or an iterator object reached through a method call rooted at a param, a capture or `self`, held by reference), and per strategy the counters (`range`), the iterator pair (`begin_end`, native containers), the step result (`next`, a source that is its own iterator) or the iterator and step result (`iter_next`, everything else). Every one of them is spelled off ONE class-scope alias, `using __for_src_N_t = decltype((<the source's own render>))` (an rvalue's stripped to the owned value by `::tpy::for_source_t`), so the fields carry exactly the type and const the setup stores: a `T&` method on a const receiver gives a `const_iterator` pair by reference collapsing, a combinator or a generator expression gives its frame type without the compiler naming it. The pointer-form loop variable and the unpack targets that alias a member take their pointee from the same alias (`::tpy::begin_elem_t`, `::tpy::step_elem_t`, `::tpy::step_elem_member_t`). The render is produced at struct emission under the frame body scope with an UNEVALUATED temp sink (an argument temporary renders as `std::declval<T&>()`), and the struct emits its hoisted locals and these aliases in dependency order: an alias after the locals its render names, a loop variable after its loop's alias. Sema's own const verdict on the source (`is_const_storage_source`) still feeds the loop variable's BINDING (the frame's const bindings, which the rest of the body reads); where it disagrees with the deduced type the body's mutation is a C++ error, not a silent copy. A loop that does not suspend keeps its block-local iterators, and takes a frame-held source (the same alias) only when its body lends an element out. |
| Hoisted locals | Any local live across at least one suspension is hoisted to a frame field, including destructuring-assignment targets (`a, b = ...`). The field is typed from the local's DECLARATION (`SemanticContext.local_decl_type`), not from what the body walk last stored: the field is the local's slot, so a rebind to a narrower rvalue -- a container literal at an `xs: list[T] | None` local -- must not retype it. A name with no declaration of its own (a parameter, a loop variable) falls back to the binding's type. Value-type locals emit as plain `T`. A deduced view-family (`str`/`bytes`) local resolves to the OWNED type before the hoist whenever any source is non-static (a param, container element, or unpack temp -- `ViewVarInfo.frame_unsafe_source`): the sync view-vs-owned deduction assumes the source outlives the binding's scope, which a frame field crossing a suspension violates. Literal / `Final` sources (static storage) and locals viewing an explicit `StrView`/`BytesView` binding (the user's view contract travels with the data) keep the zero-copy view; an explicit view annotation is never promoted -- the locals side of the param rule above. Pointer-repr `Optional[NonValue]` locals (`T \| None` where `T` is a reference type) emit as `T*` initialized to `nullptr` -- `nullptr` doubles as "uninitialized" and "None", avoiding a `std::optional<std::optional<T>>` double-wrap that breaks for `@nocopy T` and would diverge from CPython aliasing. An RVALUE written into such a pointer field materializes in a per-write-site `std::optional<T>` frame field (`__ptr_slot_fN`, reserved by the frame builder's `_prescan_resumable_ptr_slots`) -- a case-block or per-call slot would die across the suspension while the pointer field survives; alias-sourced writes stay plain `&lvalue` aliases (mutation visibility), and a loop's re-executed site destroys the prior payload at the rebind. A **borrow alias** -- a non-value local aliasing existing storage, whether single-assign (`a = items[0]`) or a tuple-unpack borrow target from a stable source (a name/field, or a call returning a borrow tuple `std::tuple<T*, ...>`) -- emits as a `T*` (or `const T*` for a readonly source) aliasing the live source, so mutation after the suspension is visible on the source (CPython aliasing); a value-copying `frame_slot<T>` would silently diverge. Only sources resolving to storage that outlives the frame are aliased: a value-tuple rvalue temp (a tuple literal) and an exception-handler binding fall back to the owning copy. An `__await_lift_*` temp (an awaited tuple result) is always owned, so it takes owning `frame_slot<std::tuple<...>>` storage regardless of element form -- even a reference-element result like `tuple[list[T], int]`, which would otherwise be misfiled as a borrow tuple -- and is moved out at the unpack. Other non-value locals emit as `tpy::frame_slot<T>` (a union member constructed on first write + runtime alive flag; T is not constructed until source-level first write). Codegen emits `.emplace(value)` for first-init and rebind, dodging the `name = {}` brace-init -> nullopt corruption that plagued the legacy outer-`std::optional<T>` shape; reads share `operator*` / `operator->` access. A plain non-value local is an owning `::tpy::frame_slot<T>` field (`.emplace` writes) unless some rvalue rebind of it must keep the superseded object alive for a loan (sema's alias-rebind OWN verdict): then it is a `T*` field over per-site `std::optional<T> __ptr_slot_fN` materialization fields (`FrameLocalKind.REBIND_PTR`), and an IN_PLACE rebind assigns through the pointer. **Field order** (`codegen_cpp/frame_fields.py`): every field -- locals, lifts, the loop source aliases, loop / rebind-slot / `with` / `try` machinery, frame objects, sub-futures -- is placed by one stable topological sort over two edge kinds. A LIFETIME edge (a field borrows another's storage: a frame object the roots sema recorded, a lift what its expression reads, a rebound local its rebind slots, a loop var its loop's fields, a `with` target its manager) orders a field whose destruction may run user code (`TpyType.drop_runs_user_code`; for a held generator or coroutine, the callee's `FunctionInfo.frame_close_runs_user_code`, decided in sema by `sema/frame_close.py` -- a `finally` / `with` around a suspension, or a held local, owned parameter, suspending loop's source or awaited coroutine whose destruction may) after everything it borrows, transitively, since fields die in reverse order; a SPELLING edge (a `using` alias after the fields its `decltype` reads, a field after the alias it is spelled off) always orders. Ties keep the base layout (locals, aliases, loop machinery, rebind slots, `with`, `try`, frame objects held by value, sub-futures), so a frame object stays late unless a `for` over it pulls it -- together with what it borrows -- ahead. A cycle, or a frame object whose borrows are untraced pulled ahead by a spelling edge, is a located reject. **Release:** a loop whose held source or iterator may run user code is a `LoopSourceRegion`: leaving it by any edge releases those fields through the same cleanup-action list the `finally` / `with` exits use (normal edges, the `return` finally chain, catch entries, the abandonment destructor). Every other field dies with the frame object, not when the body finishes (`BUGS.md#finished-frame-keeps-locals`). |
| Expression result slots | When `await x` appears in a non-statement position, each await's intermediate result is a frame field. The lowering breaks compound expressions into a sequence of "compute -> await -> store result" steps. |
| Sub-future fields | Each `await x` allocates a frame field of `x`'s type, wrapped in `std::optional<>` so it can be destroyed in place after `Ready` *or* after a caught exception (see Frame Cleanup). Distinct awaits at non-overlapping suspension intervals can share a single field via `std::variant` (see Open Questions). |
| `cancel_pending` flag | Set by `Task.cancel()`; checked at every suspension's resume point (inside the appropriate try wrappers). |
| Resume table | The body of `poll(waker)` is a `switch (state)` over resume points. Each case re-establishes the source-level try/except/finally structure that was active at the corresponding suspension. With `--emit-source`, the definition echo above `poll` tags each suspending Python line with the `S_RESUME_<n>` that resumes after it, and each resume case carries a `// after: <line>` note (`S_INITIAL` gets `// entry`), so the state machine can be read against the Python. |

### Try/except/finally re-establishment

This is the load-bearing part of the abstraction. **Each case body is wrapped in the source-level try/except/finally structure that was active at that suspension point.** This is how throws (from cancellation, from sub-future poll, from user code) propagate through the right user handlers.

If the source is

```python
try:
    x = await a()
    try:
        y = await b()
    except ValueError as e:
        handle(e)
    finally:
        cleanup_b()
finally:
    cleanup_a()
```

then `case S_AFTER_A:` is wrapped in `try { ... } catch (...) { cleanup_a(); throw; }` (the outer finally). `case S_AFTER_B:` is wrapped in two layers. The cancel check at each suspension is inside the wrappers, so a thrown `CancelledError` triggers the right handlers.

Standard state-machine codegen pattern. No `__unwind` bitset, no manual finally-running; let C++'s native exception machinery do it.

### Finally-body deduplication

Naive expansion duplicates each `finally` body at every site that may throw or fall through. For non-trivial finally bodies, this is real code bloat. Codegen emits each finally as a private member function of the frame struct (`__finally_outer()`, `__finally_inner()`, ...) and calls it from each path. The bodies have access to frame fields via `this`.

### Move/pin rules

- A coroutine frame must not move once it has STARTED (a sub-future field assignment or a borrowed-await pointer targets it from then on); a Task heap-allocation is its final home. Sema enforces it: `await` and `create_task` consume the handle, and a method call on a bound handle (the hand-driven `c.__poll__(w)`) or a lend of it to a parameter that may poll it (`poll_once(c)`) marks it started, after which a move -- into a task, an `Own[Cancellable[T]]` slot, or another name -- is a compile error. The backstop is the frame's state, `::tpy::frame_state`: a frame (coroutine, generator, generator expression) stores `S_DONE` as its entry case's first statement (a yield overwrites it with its resume point), and moving an entered frame panics in every build mode. The one frame that never writes its state before it is exhausted is a generator expression whose loop the constructor seeds: its iterators point outside it, so moving it is harmless.
- Sub-future fields live at stable sub-addresses inside the parent's frame. As long as the parent's allocation doesn't move, sub-futures are pinned automatically.

---

## Codegen transform

Before ordering modules, the compiler adds a dependency-only `tpy.coro` edge
for each module declaring an async function or method, recursively including
methods on nested records. File and source-string compilation share this
post-discovery step. It conservatively includes unused inline async declarations
so discovery does not duplicate the frame-emission eligibility decision.
The existing resolver, registration, ordering and include mapping handle the
dependency; no Python binding or runtime import statement is synthesized, and
`asyncio` is not pulled in. Synchronous modules and ordinary generators gain no
edge. Configured library paths remain authoritative: a missing coroutine runtime
produces a located configuration diagnostic at the async declaration.

Coroutine and named generator frames live in their defining module's namespace,
including frames for methods on nested records. A shared identifier helper
encodes nested owner components with their lengths under a digit-prefixed
suffix, keeping them distinct from existing free-function and flat-record frame
names. Awaited frames and delegated generators use the same naming contract;
class scopes are not part of a frame's namespace qualification.
Factory declarations whose signatures reference nested types follow the enclosing
record definitions, using the same scheduling rule as ordinary functions.
Frame-struct forward declarations remain early so record methods can name them.

### `async def` lowering -- worked example

```python
async def fetch(url: str) -> str:
    try:
        resp = await http_get(url)
        return resp.body
    finally:
        log("done")
```

```cpp
struct __FetchCoro {
    ::tpy::frame_state __state;   // copy deleted; a move after entry panics
    bool __cancel_pending;
    std::string url;
    std::optional<HttpGetCoro> __sub_0;
    HttpResponse resp;

    enum { S_INITIAL = 0, S_AFTER_HTTP_GET = 1, S_DONE = 2 };

    void __finally_outer() { log("done"); }

    tpy::Poll<std::string> poll(tpy::Waker waker) {
        switch (__state) {
        case S_INITIAL:
            __state = S_DONE;   // until a suspension records where to resume
            try {
                __sub_0.emplace(http_get(std::move(url)));
                __state = S_AFTER_HTTP_GET;
            } catch (...) {
                __finally_outer();
                throw;
            }
            [[fallthrough]];
        case S_AFTER_HTTP_GET: {
            try {
                if (__cancel_pending) {
                    __cancel_pending = false;
                    throw tpy::CancelledError();
                }
                auto r = __sub_0->poll(waker);
                if (r.is_pending()) return tpy::Poll<std::string>::pending();
                resp = std::move(r.value());
                __sub_0.reset();
                __state = S_DONE;
                std::string result = resp.body;
                __finally_outer();
                return tpy::Poll<std::string>::ready(std::move(result));
            } catch (...) {
                __sub_0.reset();   // explicit cleanup of in-flight sub-future
                __finally_outer();
                throw;
            }
        }
        case S_DONE:
            tpy_panic("poll after Ready");
        }
    }
};
```

Each case body is wrapped in the source-level try/finally; the cancel check is inside the wrapper. `__finally_outer()` consolidates the `finally` body. The `catch (...)` resets in-flight sub-future slots before running the finally, so caught exceptions don't leave stale slots in the frame.

### Multi-await in expressions

`x = await a() + await b()` is rewritten in sema to a sequence with intermediate slots:

```python
__r_a = await a()
__r_b = await b()
x = __r_a + __r_b
```

Both `__r_a` and `__sub_b` cross suspension points and become frame fields. `__r_a` outlives the second await; `__sub_b` is alive only between S_BEFORE_B and S_AFTER_B.

### Frame cleanup on caught exceptions

When a `try`/`except` inside a coroutine catches an exception that originated from a sub-future poll, the sub-future field must be explicitly reset before continuing -- otherwise the optional remains "engaged" with a logically-consumed sub-future, and a subsequent re-poll would see a stale state.

Codegen handles this in the catch wrapper: every `catch (...)` that wraps an `await` site does `__sub_n.reset()` as the first action before user `except` handlers run. The user code never observes the leftover slot.

### `await` only inside `async def`

Sema rejects `await` outside `async def` with a clear error pointing at `asyncio.run()`.

---

## Cancellation

Exception-based: `task.cancel()` injects `CancelledError` at the next suspension point. Matches CPython.

### Mechanism

- Each frame has a `cancel_pending: bool`.
- `Task.cancel()` calls into the task's `AsyncFrameBase::cancel()`, which sets `cancel_pending = true` on the coroutine frame, then calls the task's waker.
  - If task state is `Done` or `Cancelled`: no-op.
  - If the task is being polled (the cancel comes from code its own poll runs, e.g. a Ctrl-C handler at one of its check points): the frame is left alone and `TaskState.must_cancel` records the request -- CPython's `Task._must_cancel`. When the poll returns Pending the cancel goes to the frame and the task is woken, so it lands at the suspension it just reached (an `await` that completed without suspending in that poll was not cancelled); when it returns Ready the task completes as cancelled, its value dropped.
- At every suspension's resume point (inside the wrapping try/finally for that suspension), the case body checks `cancel_pending`. If set, clear and `throw CancelledError()`.
- The throw propagates through wrapping try/except/finally per the source structure. `try`/`finally` runs cleanup; `except CancelledError as e:` catches if the user wants to consume cancellation.
- The throw exits `poll()`; the Task observes the throw and transitions to `Cancelled`.

### Why per-suspension, not pre-switch

Putting the cancel check before `switch (state)` and throwing from there leaves the user's try/except/finally behind in C++ source structure (no try is open at the throw point). The user expects cancellation at an `await` to be caught by the surrounding `try` -- so the check goes inside the case body's try wrappers.

### Sub-future propagation

A cancelled frame hands the cancel to the awaitable it is suspended on before polling it again (`tpy::poll_with_cancel`, `runtime/cpp/include/tpy/async.hpp`): a child coroutine frame takes it at its own suspension and runs its `finally` / `__aexit__` on the way out, as in CPython, where the cancel is thrown into the innermost awaited coroutine. A child that returns Ready on that poll is overruled: the parent raises `CancelledError` anyway.

The leaf awaitables -- the ones that park a waker themselves -- each implement `cancel()` so the cancel lands there: the next poll raises `CancelledError` and the parked waker leaves the primitive. `SleepFuture` and the socket awaitables flag the poll (a socket one also disarms its reactor fd). `Lock.acquire`, `Semaphore.acquire` and `Queue.get` / `put` / `join` share `_PrimitiveWait`, which removes its entry from the condition's FIFO `_WaitQueue` (each entry has a ticket; tickets grow and wakes pop from the front, so a waiter tells a spurious re-poll from its wake in O(1)): a later release / put / get neither wakes the cancelled task nor hands it the resource, a cancelled acquirer never holds the lock or a permit, and a waiter woken but cancelled before it ran passes the wake to the next one when the condition still holds (CPython's wake-up-next on a cancelled acquire / get / put). `Event` (its own awaitable) frees its single waiter slot when the cancelled task holds it (a task woken and cancelled before it ran may have been replaced there by another waiter, which keeps its place); `Future.cancel()` cancels the Future as CPython's does -- it is done, awaiting it raises `CancelledError`, `set_result` / `set_exception` raise `InvalidStateError` -- and cancelling the task awaiting a Future cancels the Future too (CPython's `Task.cancel` cancels the future it waits on). `tpy.channel`'s `recv` / `send` free their park slot the same way.

Cancelling sub-tasks created via `create_task` requires explicit `subtask.cancel()`. A future `TaskGroup` primitive (v2+) handles cooperative cancellation.

### Catching `CancelledError`

`CancelledError` is `BaseException`, so `except Exception` doesn't accidentally swallow it. Code that wants cleanup but propagation uses `try`/`finally`. Code that intentionally consumes cancellation catches it explicitly.

A future sema warning could flag "caught `CancelledError` without re-raising" but is open question, not v1.

---

## `Poll[T]` representation

`tpy::Poll<T>` is a tagged value: `Pending` or `Ready[T]`. C++ shape:

```cpp
template <typename T>
class Poll {
    bool ready_;
    // T payload, possibly via union/optional/aligned-storage
public:
    static Poll<T> pending();
    static Poll<T> ready(T&& value);
    bool is_pending() const;
    bool is_ready() const;
    T&& value() &&;       // move out
    const T& value() const&;
};
```

Special cases:

- **`Poll<void>`** -- just `bool ready_`, `value()` returns void. `Ready` constructor takes no arg. Retained as a runtime specialization for handwritten C++; TPy-side `Poll[None]` now lowers to `Poll<std::monostate>` through the primary template (the unit type carried as a payload, `value()` returns `std::monostate{}`).
- **Reference T** (`Poll<T&>`) -- payload is `T*` internally; `value()` returns `T&`.
- **Move-only T** -- payload uses `UninitStorage<T>` (TPy lowering) or aligned storage (handwritten C++ spec); `value() &&` moves out exactly once.
- **Non-default-constructible T** -- payload uses `UninitStorage<T>` / aligned storage so `Poll<T>::pending()` doesn't require constructing a T.

Implementation is small (~100 LOC of templated runtime) but each case needs to be tested.

---

## Waker model

A `Waker` is a small value type that lets a parked task be re-scheduled.

```cpp
struct Waker {
    Executor* exec;
    uint32_t task_id;
    uint32_t generation;

    void wake() const {
        if (exec->slots[task_id].generation != generation) return;
        exec->mark_runnable(task_id);
    }
};
```

- `task_id` indexes into the executor's task table.
- `generation` increments each time a slot is reused; `wake()` checks generation matches and silently no-ops on mismatch.
- This makes wakers safely no-op-on-completion: late wakes from timers or `Future` waiter lists, after their parked task completed/cancelled, just don't do anything.

Public Waker shape stays minimal so a future multi-threaded executor doesn't change the API.

---

## Context propagation

Single-threaded v1 uses a thread-local "current executor" pointer:

- `asyncio.run(coro)` sets the thread-local on entry and clears on exit.
- `create_task`, `sleep`, `Future.__poll__` (for waker registration) read the thread-local.
- Calling `create_task` outside `asyncio.run()` raises `RuntimeError("no running event loop")`.
- Calling `asyncio.run()` while one is already running (recursive) raises `RuntimeError("asyncio.run() cannot be called from a running event loop")`. Matches CPython.

Multi-threaded extension (v3+) routes the executor reference through the `Waker`'s context; the user-visible API doesn't change.

---

## `Future[T]` (manual completion)

`asyncio.Future[T]` is the building block for `gather`, `wait_for`, and (later) sync primitives. Distinct from `tpy.Awaitable[T]`: `Future[T]` is a concrete TPy class implementing `Awaitable[T]` with an external completion API.

```python
class Future[T]:
    _done: bool
    _result: UninitStorage[T]      # initialized only when _done and no exception
    _exception: BaseException | None
    _waiter: Waker | None          # single-awaiter; see below

    def __init__(self) -> None:
        self._done = False
        self._exception = None
        self._waiter = None

    def poll(self, waker: Waker) -> Poll[T]:
        if self._done:
            if self._exception is not None:
                raise self._exception
            return Poll.ready(self._result.take())   # consumes; see ownership note
        if self._waiter is not None:
            raise RuntimeError("Future already has a waiter (single-awaiter v1)")
        self._waiter = waker
        return Poll.pending()

    def set_result(self, value: T) -> None:
        if self._done:
            raise InvalidStateError("invalid state")
        self._result.set(value)
        self._done = True
        if self._waiter is not None:
            self._waiter.wake()
            self._waiter = None

    def set_exception(self, exc: BaseException) -> None: ...
    def done(self) -> bool: return self._done
```

### Design choices

- **`UninitStorage[T]`** rather than `T | None`: avoids the "T can be None" ambiguity, supports non-default-constructible T.
- **Single-awaiter for v1.** A second waiter is an explicit `ValueError`, not silent replacement. CPython allows multiple awaiters; we treat this as a TPy v1 limitation. Multi-awaiter `Future[T]` is a v2 extension if it turns out to matter.
- **Result ownership: `Future.__poll__` consumes.** `_result.take()` moves the stored value out. After it's been polled to Ready once, the Future is empty -- a subsequent poll raises (also matches the single-awaiter model). CPython allows repeated `Future.result()` after done; v1 diverges intentionally to keep ownership simple. Multi-awaiter v2 will need to address this (probably via reference return or by caching the result).

### Cancellation interaction

`Future.cancel()` cancels the Future, as CPython's does: it becomes done and cancelled, its parked awaiter is woken and raises `CancelledError`, and a later `set_result` / `set_exception` raises `InvalidStateError("invalid state")`. Cancelling the task that awaits a Future cancels the Future too (CPython's `Task.cancel` cancels the future the task waits on), so the producer's `set_result` then raises `InvalidStateError` rather than storing a value nobody will take. A Future already done is left as is by either cancel.

---

## Sync `with` upgrade (v1.5 M1 -- SHIPPED)

For `async with` to support `__aexit__(exc_type, exc_val, exc_tb)` + suppression, sync `with` must support the same on `__exit__`. v1.5 M1 lands the sync side as a hard cutover -- no compat shim. See `docs/ASYNC_PROGRESS.md` "v1.5 M1" for the implementation notes.

### What shipped

- `__exit__(self, exc_type, exc_val, exc_tb) -> bool | None`. `bool` return gates suppression; `None` return is cleanup-only. `exc_type` and `exc_tb` are typed `None` (no traceback / type-object machinery in v1.5). `exc_val` is `Optional[BaseException]` for inspection, or `None` for cleanup-only managers (user opt-out).
- Codegen emits `catch (BaseException& __exc) { if (!__exit__(...)) throw; }` for suppression-aware managers, `catch (...) { __exit__({}, nullptr, {}); throw; }` for foreign C++ exceptions (no suppression), and the normal-path `__exit__` call on fall-through / return / break / continue.
- Sema rejects `__exit__` return types other than `bool` / `None`, and exc-param types outside `None` / `Optional[BaseException]`.
- Liveness: a `with` whose `__exit__` may suppress does not terminate solely on body-termination (the bool could be `True`).
- All stdlib `__exit__` declarations (file IO, sockets, etc.) are already `-> None` and migrated without body changes.

### Deferred to M2

- **Class-based exception dispatch via `isinstance(exc_val, X)`.** Today's `isinstance` lowers to `std::holds_alternative<T>(variant)` over union members; `BaseException`-rooted hierarchies need `dynamic_cast` instead. Adding that is tractable, but `Optional[BaseException]` currently slices on value-conversion boundaries (`take(ValueError("x"))` -> `BaseException __tmp = ValueError("x")` -- dynamic type lost). Shipping `dynamic_cast`-based isinstance without fixing the slicing creates a feature that works on catch-sourced `exc_val` but silently fails for user-constructed exceptions -- a footgun. M2 either fixes the slicing first or restricts dynamic_cast to known-polymorphic sources. In v1.5 M1 the diagnostic on `isinstance(exc_val, X)` points users at `if exc_val is not None:` for binary suppression.
- **`type(exc)` for `exc_type`.** v1.5 keeps `exc_type` typed as `None`. Full Python-style runtime type tokens are a v2 extension.
- **Traceback.** `exc_tb` typed as `None`. Full traceback machinery is a future extension.

---

## `async with` / `async for` (v1.5)

### `async with x as y:` desugaring

```python
__cm = x
y = await __cm.__aenter__()
__exc = None
try:
    <body>
except BaseException as e:
    __exc = e
if __exc is not None:
    __suppress = await __cm.__aexit__(type(__exc), __exc, None)
    if not __suppress:
        raise __exc
else:
    await __cm.__aexit__(None, None, None)
```

`type(__exc)` resolution: see Sync `with` upgrade above.

### `async for y in it:` desugaring

```python
__aiter = it.__aiter__()
while True:
    try:
        y = await __aiter.__anext__()
    except StopAsyncIteration:
        break
    <body>
```

The desugaring is written as a rebinding of `__aiter`, but the frame slot that
holds it is `::tpy::aiter_type_t<S>` -- `std::decay_t` of the `__aiter__`
return -- so an iterator returned in BORROW form (the `return self` idiom) is
COPIED into the frame and the caller's object never advances
(`BUGS.md#aiter-self-copied-into-frame`).

`__anext__` throws `StopAsyncIteration` at end of iteration. Sync iteration uses `std::expected<T, StopIteration>` via `@error_return`, but `@error_return` async is rejected in v1. So v1.5's `__anext__` lives in the throw tier: each iteration end is one C++ exception throw. Cost is once per iteration end (not per element), which is acceptable.

A future v3+ extension could move `__anext__` to `@error_return` once async + `@error_return` is designed.

---

## v1 backend: the simple loop

The v1 executor drives tasks against a runnable deque + timer min-heap. Public surface: `asyncio.run()`, `asyncio.create_task()`, `asyncio.sleep()`. The `Executor` class is internal.

Each iteration of `Executor.run_until` is one pass of CPython's
`BaseEventLoop._run_once`, seen from its batch:

```
stopping = false
loop:
    # poll the batch runnable NOW; wakes during the batch wait for the next pass
    repeat len(runnable) times:
        task_id = runnable.pop_front()
        task.__poll__(Waker{exec, task_id, gen})   # Ready -> retire the slot
    runnable.extend(staged); staged.clear()   # the previous wait's wakes
    if stopping: return
    # CPython stops one pass after the root completes: what is runnable now
    # takes one more step
    stopping = main task done
    # collect events, staging the slots of ready fds and due timers
    if stopping or runnable not empty:
        reactor.poll(0)                       # non-blocking
    elif no timers and no fds:
        raise "no progress possible"
    else:
        reactor.poll(until nearest timer)     # or sleep_until(nearest timer)
    while timers.peek().deadline <= now():
        timers.pop().waker.wake()             # deadline order, staged
    run the pending signal handlers; re-arm the wake fd if it fired
```

Because a task woken during a batch runs in the next pass, after the events
collected in between, a task requeueing itself (`await asyncio.sleep(0)`)
cannot starve timers or I/O, and a task requeued earlier runs before one
whose timer or fd fired in the same pass. A timer or fd wake is staged and
reaches its task one batch later still, CPython's callback that resolves the
future and then the task's wakeup; a task that wakes a staged task in
between (a `cancel()`, an `Event.set`) moves it into the next batch.
`asyncio.sleep(d)` starts its delay at its first poll and always suspends
there -- a positive delay registers a timer, a non-positive one wakes its
own task (CPython's bare `yield`).

No public `Reactor` (the `EpollReactor` is internal).

Exception storage uses `std::exception_ptr` to preserve the dynamic type after catch. When a downstream `await` re-throws (e.g. `await failed_task` propagates the stored exception), it does so via `std::rethrow_exception`.

---

## CPython compatibility

### What works under both (v1 + v1.5 + v2 sync primitives)

- `async def`, `await`, `async with`, `async for`.
- `import asyncio`; `from asyncio import run, sleep, gather, gather_list, create_task, wait_for, Task, Future, Event, Lock, Semaphore, BoundedSemaphore, Queue, QueueEmpty, QueueFull, CancelledError, TimeoutError`. (`gather` is the homogeneous variadic form; the heterogeneous `gather[*Ts]` tuple shape remains deferred.)
- `Queue[T]` via `put`/`get`/`put_nowait`/`get_nowait`/`qsize`/`empty`/`full`/`join`/`task_done` and `maxsize` (`QueueEmpty`/`QueueFull` on the nowait paths).
- `Event` / `Lock` / `Semaphore` / `BoundedSemaphore` via their `acquire`/`release`/`set`/`wait`/`locked` API and `async with`. `Lock`/`Semaphore` are not awaitable directly (`await lock` is rejected, matching CPython) -- acquisition goes through `acquire` / `async with`. (`Event` does allow the `await event` shorthand, a TPy extension, since waiting on an Event has no acquire-without-release footgun.) `BoundedSemaphore.release` raises `ValueError` on over-release, like CPython.
- The methods on `Task[T]` and `Future[T]` that v1/v1.5 ships.

### What does not match (until v2+)

- `Task.add_done_callback`, `Task.get_loop`, `Task.get_name`, `Task.set_name` -- v2.
- Multi-awaiter `Future`: v2.
- Repeated `await future` after done: v2 (with multi-awaiter).
- The `loop = asyncio.get_event_loop()` pattern -- TPy has no public `Executor` API.

### CPython phase

`lib/cpy/asyncio.py` is **not** shipped (a `from asyncio import *` stub would import itself). CPython phase imports CPython's stdlib `asyncio` directly. Tests using v2+ asyncio surface or TPy-specific behavior carry `no_cpython.txt`.

---

## Interaction with existing features

### Exceptions

`raise` in `async def` propagates out of the next `poll()` call (or immediately on first poll). `try`/`except`/`finally` work via per-suspension try wrappers in case bodies. `CancelledError` is `BaseException` so `except Exception` doesn't catch it.

### `@error_return`

Rejected on `async def` in v1 with "not yet supported". Future extension can add `await foo()?` without breaking v1 source.

### Generators

Generators stay on their existing codegen in v1. An `async def` with `yield` is an async generator -- rejected for v1.

### `with` (sync)

Gets a v1.5 upgrade to support `__exit__(exc_type, exc_val, exc_tb)` + suppression, in tandem with `async with` shipping.

### `for` (sync)

Unchanged.

### Decorators that mutate function bodies

Macro-generated wrappers need to consider whether the wrapped function is async. v1 either rejects async-wrapping decorators or requires explicit support. Decisions deferred to the macro-system extension.

### Borrow checking / readonly

Borrow-tracking and `@readonly` apply to async function bodies the same way as sync. Frame fields participate in the same lifetime analysis. The escaping-call rule (above) handles the case where a coroutine outlives its caller.

---

## Open questions

Deliberately unresolved in v1; flagged for future work.

1. **`Waker` by value vs by reference.** Doc assumes by value (small POD). Confirm during runtime implementation.
2. **`CancelledError` re-throw semantics.** Sema warning for "caught without re-raise"? Probably yes; specifics in implementation.
3. **`gather` exception propagation policy.** RESOLVED in v1.5 M9 as: on the first sub-task failure, propagate `cancel()` to siblings, wait for them to settle, then re-raise the first exception observed. That diverges from CPython's `return_exceptions=False` default, which re-raises at once and leaves the siblings running (BUGS.md#asyncio-gather-cancels-siblings-on-failure). `return_exceptions=True` is covered by `gather_list_settled`.
4. **`gather` heterogeneous result type.** RESOLVED in v1.5 M9 by splitting on homogeneity: ship `gather(*tasks: Task[T]) -> list[T]` (homogeneous variadic-positional, sync factory) and `gather_list(tasks: list[Task[T]]) -> list[T]` (homogeneous list-shaped) today. The heterogeneous variadic-tuple form `gather[*Ts](*coros) -> tuple[*Ts]` (needs variadic generics + the BUGS.md async-def `*args` codegen fix) remains deferred and will coexist as an overload of `gather` distinguished by element-type uniformity.
5. **Top-level `await` in REPL.** Out of scope for v1; needed eventually for the REPL.
6. **Sub-future field reuse.** Distinct awaits of the same coroutine type at non-overlapping suspension intervals could share storage via `std::variant<Coro1, Coro2, ...>` (one slot, tagged by current suspension state). Optimization, not correctness; planned approach but not v1 critical.
7. **Frame-field destruction order on throws.** C++ unwinds in stack order; verify it matches Python's lexical destruction order, or document the divergence.
8. **Container support for `Coroutine[T]` values.** RESOLVED in v1.5 M9 by sidestep: gather takes `list[Task[T]]` (concrete generic type, no protocol-in-container issue). User pre-spawns each coro via `asyncio.create_task` to materialize a Task handle. Direct `list[Awaitable[T]]` storage of structural-protocol elements remains an open sema item; only needed when/if variadic-tuple gather (open question 4) drives the requirement.
9. **`type(exc)` for `with`/`async with` exception args.** v1.5 likely uses an internal exception-type token rather than full Python-style `type()`. Concrete token shape is a v1.5 implementation detail.
10. **Rvalue receivers on awaited async methods.** RESOLVED: `await Summer(5).add(1)` and `await make_pair(i, 2).left.add(1)` seat the fresh receiver (or the fresh value a field receiver reads out of) in a `__head_arg_N` holder of the awaiter's frame for the statement (rule (1) above). A bound handle over a temporary receiver (`c = Counter(40).bump(5)`) seats the receiver in a frame holder too; the handle awaited after a later pass refills that holder dangles as its sync twin does (BUGS.md#frame-handle-outlives-fresh-argument).

---

## Implementation order

1. **Runtime types in `tpy`** (`Awaitable[T]`, `Coroutine[T]`, `Poll[T]`, `Waker`, `CancelledError`). Defines the contract; can validate against hand-written conforming types.
2. **Sema for `async def` / `await` / exclusion rules / Coroutine value model.** Uses a placeholder `Task<T>` type to express the "consumed by Task wrap" rule; the real Task lands in step 5.
3. **Resumable-frame abstraction in codegen.** Largest single piece. Build with the future generator migration in mind. Includes per-suspension try/except/finally re-establishment, finally deduplication, frame cleanup on caught exceptions.
4. **`async def` lowering on top of the abstraction.**
5. **`Task[T]` poll-box (C++ runtime) and `asyncio.Future[T]` (TPy stdlib).**
6. **Cancellation** (`cancel_pending`, throw-at-suspension, propagation, `Task.cancel()`).
7. **`asyncio` library v1**: `run`, `create_task`, `sleep`, simple executor, exception_ptr-backed task storage.
8. **v1.5**: sync `with` upgrade for `__exit__` exc args, `async with`, `async for`, `gather`, `wait_for`. Sync `with` upgrade is a sub-design of its own (see section).

Each step is independently testable. The runtime + sema can validate the protocol shape with hand-written conforming types before the codegen abstraction lands.
