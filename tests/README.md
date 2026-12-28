# Test harness notes

Overview, commands and case layout live in `CLAUDE.md` ("Testing"); this file
holds the harness internals. The CPython extension harness is documented in
`tests/interop/README.md`.

## Exec-result cache

The exec phase (C++ build + run) skips only when this exact build already ran
green on this machine's toolchain. That is tracked by a gitignored,
content-addressed marker cache under `~/.cache/tpyc/exec-results/`, shared
across worktrees.

The key covers everything that determines the binary and its output: the
toolchain, the runtime headers, every module's generated C++ (the stdlib
included), the commands that compile the stdlib object set every case
links, hand-written C++ companions, link flags and stdin fixtures. So a
compiler edit that leaves the emitted C++ and those commands identical
reuses the cache, while switching `--cxx` or touching the runtime re-keys
every case. `--force-exec` ignores the cache; `--clean` wipes it together
with the shared PCH and stdlib object caches. The key derivation (`compute_exec_fingerprint`) is unit-tested
in `tests/test_exec_fingerprint.py`.

One exception: system-mode third-party libraries (`--dep-mode`) enter the
key only through their link flags, so a system-library upgrade does not
re-key and can skip stale-green; run `--force-exec` after such an upgrade
(the nightly always does).

The ext-exec phase of `tests/test_interop_exec.py` is gated by the same cache.

## CPython-run fingerprint

The cpy phase skips when the session-level `cpy_stubs` hash and the case's
committed keys in `expected/.fingerprints` all match
(`compute_cpy_fingerprints`): `main` is the sha256 of `main.py`, and
`cpy_src` hashes every other source the CPython run reads -- the other
`*.py` under `src/` (recursively, so sibling modules and packages count)
and the `src/input.txt` stdin fixture. `cpy_src` is omitted when `src/`
holds `main.py` alone.

## Program runs

The exec and cpy phases run the program in a fresh empty cwd
(`_run_program`) and kill it after `RUN_TIMEOUT_S` (300s), which fails the
case with the tail of its output; a hung program would otherwise hold its
worker, and the session, indefinitely. A case must not depend on a pipe's
capacity: a user past `fs.pipe-user-pages-soft` gets one-page pipes (a
build host running a few sessions' workers and compile servers is), so a
case that writes more than 4 KB into a pipe before reading it uses a file
instead.

## Cache eviction

The stdlib object and PCH caches are keyed on the compiler source and the
runtime headers, so every edit adds an entry beside the old ones (about 80MB
for a stdlib set). Each session marks the entries it uses (a `.used` file),
and at configure time one process per machine, at most once an hour, removes
the entries unused for `$TPYC_CACHE_MAX_AGE` (`"<n>d"`, default `3d`, `0`
turns it off) and the exec-result markers unused for 30 days or that age,
whichever is longer (a hit refreshes a marker). Remote workers sweep their
own host's cache the same way. The PCH cache is shared with `tpy` and the
REPL: one builder, `tpyc.toolchain.shared_pch`, keys an entry on the runtime
headers' content and the PCH build command (opt flags included), so the
harness, a CLI release build, a CLI `--debug` build and the REPL each use
their own entry under `pch/`, and both `tpy` (after a build) and the REPL (at
startup) sweep as well (`docs/BUILD_PIPELINE.md` "Precompiled Headers").
Leftover `repl-<key>` entries from older REPLs age out like the rest. One
`tpy| cache sweep:` line reports what went.
An entry no session has marked yet counts as used when its loader file was
last read (atime) or the entry itself last changed, and is kept for at least
14 days, so a run with an older harness keeps its entries even where atime
does not move. Only names the cache writes (sha256 keys, `repl-<key>`, exec
markers) are touched, whatever else the root holds; an entry whose build
lock is held is being built and stays, and one a lock-free reader marks used
while the sweep renames it away is renamed back (not airtight: a reader that
accepts it between the two renames, or one whose entry another builder
recreated meanwhile, loses the PCH for that one build). In a PCH entry that stays,
builder temp files (`<name>.<pid>.tmp`) older than the max age go: a build
killed over a ready entry leaves them, and no builder takes its lock again. The sweep is `tpyc.toolchain.sweep_shared_cache`, unit-tested in
`tpyc/test_cache_sweep.py`; `--clean` still wipes everything.

## Harness output

Harness-emitted status lines (cache builds, toolchain/ccache status, the
active-options summary, warnings) are prefixed with `tpy|` so they stand out
from pytest's own output.

- The terminal summary adds a `tpy| exec:` tally of how many cases built+ran
  vs skipped via the exec-result cache (or that exec was disabled via
  `--no-exec`, or built without running under `--build-only` / a cross
  toolchain).
- When a shared input (toolchain, runtime headers, or the full stdlib output)
  changed since this checkout's last run -- invalidating every case's marker --
  a `tpy| exec:` line at session start names the cause, so a whole-suite
  re-verify is not a surprise.
- When a committed cpy fingerprint is stale (the session-level `cpy_stubs`
  hash, surfaced once at session start, or a per-case `main` hash, otherwise
  buried in the warnings summary), the summary includes a bold-yellow
  `STALE FINGERPRINTS` banner naming the refresh command(s). The session stays
  green, but the stale fingerprint cannot be missed.
- `tpy| operation records:` counts the comparisons, membership tests and loops
  whose record from sema was compared with what the lowering decided
  (`lowered_operations.py`; a disagreement fails its case): the ones whose
  method was compared, the ones checked by operator, types and shape only (the
  lowered node names no method: a plain C++ operator, a tuple or a union, a
  loop), the records nothing lowered at their location answers to, and the
  lowered operations no record answers to. Not compared:
  which methods the elements of a tuple and the members of a union run, how a
  plain `for` or a comprehension steps its source, and a method that is
  `_hidden_from_operators` where the lowering, which knows none, picks another; the unit
  tests of the records cover those (`tpyc/sema/test_operation_records.py`).

## MIR verdict snapshot

Every case that reaches codegen has `expected/mir.txt`: one line per
emitted body, `<module>::<declaration>: <verdict>`, for the case's own
modules and the library modules its `snapshot_lib_modules` names
(`harness/stdlib_render`: all of `lib/tpy`), modules by name and each
module's bodies in `--dump-mir` order. The declaration is the body's
identity in `--dump-mir` and the MIR call workspace
(`collect.body_declaration`: `Owner.name@line:col`, `#2` for an
`@auto_readonly` twin, `<genexpr>` for a generator expression, an enum
method under its enum); the verdict is `MIRBodyVerdict.describe()`, the
text `--dump-mir` prints for a refused body and the `# tpyc: mir(...)`
messages quote: status, reason, storage state, conflict kinds and the
callee summary state. A body whose verdict changes is snapshot churn,
compared exactly like `diag.txt` and rewritten by `--update-snapshots`.

The snapshotted library modules are analyzed in a MIR workspace of their
own, so naming one neither changes the case's own verdicts nor adds
warnings to its `diag.txt`. The text is rendered where the compile runs
(`conftest._mir_verdicts`, `CompileResult.mir_text`): a forked compile
returns it over the pipe. A case that does not reach codegen has no
`mir.txt`; one left beside it fails the case (update mode wipes it).

## Copy check

`copy_verdict.py` runs after the comp phase of every case that compiles, over
its own modules and the library modules it snapshots. It holds what sema
recorded for each place that takes ownership (`TpyModule.takings`: a part is
new, moved, copied or shared) against the copies the C++ makes. A part recorded
as copied is copied once and printed its diagnostic, a written `copy()` is one
copy, and any other part is not copied. A closure's captures are held against
its C++ capture list the same way; one whose warning says the closure "may
keep its own copy" is right with either form.

Any other outcome fails the case. A disagreement with a BUGS.md entry is named
at its line in a new case (`# tpyc: copy_gap(slug, direction, place)`), and by
identity in `copy_verdict_known.txt` where an annotation would change an
existing case's generated source comments. The failure prints the direction and
the place. Each annotation or line covers one finding, and one that nothing
answers fails. The file also lists, with `-` for the slug, the arguments whose
callee's copies the types do not tell; `test_copy_verdict.py` bounds their
number.

The check tells copied from not copied. It does not tell new, moved and shared
from each other, and does not see a diagnostic printed for a part that is not
copied. Diagnostics are matched by line and text. An entry missing at a place
where no copy shows is found by the presence check alone
(`tpyc/sema/taking_presence.py`). Copies no place takes are not looked at:
`xs + ys`, `xs.copy()`, a key stored by `d[k] = v`, `d.setdefault`,
`d.update` or `|=` (the key of a dict literal or comprehension has its place),
`Any` to `Any`, `Callable` to `Callable`.

Copies made inside the C++ a value is handed to are not in the lowered code;
the check knows them per parameter (`callee_copies`), and
`cases/ownership/callee_copies` counts them at run time. The full list
of what the check does not see is at the top of `copy_verdict.py`; interop
cases and update mode are on it.

## Settled-types check

`settled_compare.py` runs after the comp phase of every case that compiles,
over its own modules and the library modules it snapshots. It holds each
module's settled types (`TpyModule.settled_types`, `tpyc/sema/settled.py`:
the type each number literal, and each tuple literal holding one, takes at each
slot it enters, and the settled type of each expression typed by a literal or
a pending type) to what they must be:

- the readers sema's consumers use (`final_type`, `expr_type`,
  `folded_into`) are asked, not the tables alone: `expr_type` of an
  expression that is no literal's value and that sema left settled must be
  sema's own type for it, and of a cast over a literal the literal's answer;
- presence: every number literal has a record, or is a part of a fold whose
  root, a node above it, has one (a fold part with a record fails); every literal-valued
  operator or select, and every expression typed by a literal or a pending
  type, answers;
- a record names a type: a slot left a union, tuple or container, or a width
  that cannot hold the literal, fails; an undecided union element passes only
  as an element of a container literal, repeat or comprehension;
- a whole tuple literal's record is a tuple type of its arity, and gives each
  element with a record of its own a type that offers that one (itself, an
  Optional's payload, a union's member); a comparison operand's
  record is its own type (the first of `int32`, `int64` and `int` that has
  it) or the number type of the other side;
- a literal has one boundary, but a chained comparison's middle, a
  tuple-literal membership needle, an augmented subscript key and a written
  default (one per landing);
- a gap write the check's own record refused, and disagrees with, fails
  (outside a trial);
- `# tpyc: settled(<value>: <type>)` pins the final type of each literal of
  that value on its line; `<type> & <type>` for a literal whose boundaries
  disagree, `undecided` for an undecided element. A pin on a line with no
  such literal fails, and the annotation is refused in an `error_` case
  (nothing publishes settled types there);
- `settled_compare_thir.py` compares the records with the old lowering's
  THIR literal types where it builds them, a folded expression's type with
  the folded literal's (a box into `Any`: the type the box stores), outside
  the positions it builds differently by design (`pin_of`). It is a file of
  its own, deleted with the old lowering together with its import and its one
  call in `settled_compare.check_module`. A read is not compared: the old
  lowering types it by the same written type.

`SETTLED_MUTATE=<row>:drop|wrong` (set in the environment of a test run)
drops every write of one writer row (`Settled.row`; `<prefix>*` for a
family), or writes it at a wrong width: each row's mutation must fail some
case, which is how the check shows it can fail. No suite runs that sweep: run
it by hand after changing a writer. Two rows fail only unit tests
(`tpyc/sema/test_settled.py`): `N-obj` (a subscripted tuple literal) and
`P-isinstance` (an `isinstance` subject). `tests/test_settled_compare.py` pins
each refusal on hand-built inputs.

## Forked compiles

A program's compile spends most of its front-end time analyzing the stdlib
modules every program imports. On Linux each xdist worker therefore starts,
on first use, one compile server per template key (`tests/fork_compile.py`):
a fresh interpreter that analyzes the template's layers once
(`Compiler.prepare`, see `docs/ARCHITECTURE.md`) and then forks once per
request. The child finishes the program (`Compiler.finish`) and runs the
request's function, `fn(compiler, run, *args)`, the same function the
in-process path runs, and returns its result as plain data over a pipe.
Two clients use it:

- `test_case`: `conftest.compile_case` -- diagnostics, codegen into the
  case's `__tpyc__`, MIR and every comp-only annotation check (`type()`,
  `non_null()`, `bounds_safe()`, `is_send()`, `frame_send()`, `mir()`,
  `mir_summary()`, the MIR line facts, ...). They run once per local
  module, each against that module's own sema facts and MIR verdicts
  (`conftest.validate_module_annotations`), so an annotation in a sibling
  module is checked like one in `main.py`; an error names its file.
- The sweeps (`test_ref_sink_sweep.py`, `test_arg_family_sweep.py`,
  `test_property_position_sweep.py`, `test_tuple_element_matrix.py`): their
  scripts compile through `program_compile.compile_program` in
  `scripts/thir_migration/review/`, and the session fixture
  `sweep_compiles` sends it to the servers. The function is
  `program_compile.program_facts` -- diagnostics, the THIR survey's dumps and
  rejects per entry-module body, or the emitted C++ -- and each sweep reads
  its verdicts off those facts in the worker. A standalone script run
  installs no runner and compiles in-process.

- Template keys: `base` prepares the implicit stdlib; `asyncio` adds a layer
  rooted at `asyncio`. A `base` child whose program reaches asyncio answers
  "reroute" before analyzing anything and the case goes to `asyncio`.
- Library C++ is generated once per server: after `prepare`, a throwaway
  child finishes an empty program and generates every template module
  (`conftest.emit_library`, with `TEST_CODEGEN_OPTIONS`); the server keeps
  each module's sources (`Compiler.generate_module_sources`) and the THIR
  face witnesses its generation added. A case's `compile_case` writes those
  sources through the compiler's own write step
  (`Compiler.write_module_sources`, at the case's layout paths) and adds
  those witnesses instead of generating the template modules, so
  its result equals the in-process one. This rests on a module's C++ not
  depending on the rest of the program (`docs/ARCHITECTURE.md`). It
  generates every module as before when the case's codegen options differ,
  when a program module renamed a template module's header path (a
  workspace-wide include-path collision), or when the program registered a
  return-exception name the template did not (that set is keyed by bare
  name and library bodies read it); a module the case's
  `snapshot_lib_modules` names is always generated, so its snapshot pins
  the case's own generation. A server whose library generation reported a
  diagnostic stores nothing (a case writing the stored files would not
  report it), so its cases generate every module. The servers' ready reply
  lists the modules, or why there are none -- a failed generation or that
  diagnostic (`_Server.library`). Library modules outside the templates are
  still generated per case.
- What the function raised (`pytest.fail` included) is raised again in the
  worker, with the child's traceback as a note. A child killed by a signal
  fails its test with the signal and the child's stderr. A reroute or a
  refusal raised by `run()` wins over whatever the function made of it.
- The program compiles in the worker process instead (the plain path) with
  `--no-fork-compile`, off Linux, for a compiler configuration that is not
  the templates' (a non-default `default_int`, other library directories),
  for a case's `plugin` / `dsl_opts`, when the
  child refuses the prepared layers
  (`LayerReuseRefused`: a module name the prepared layers resolved, hit or
  miss, or a macro probe miss resolves differently from the case directory, e.g.
  a program-local `typing.py`, or the program changes a prepared module's
  C++ namespace), and for the rest of
  the worker's session once a server fails to start or dies -- the summary
  then carries one `tpy| WARNING: forked compiles stopped` line. Refused
  cases are counted in a `tpy| forked compiles: N case(s) compiled
  in-process` line.
- The nightly's `cpy-3.12` row runs with `--no-fork-compile`, so the path
  users run (`Compiler.compile()` in one process) is tested every night;
  the other rows fork.
- Everything else (direct `compile_with_diagnostics` callers,
  subprocess-based tests) compiles in-process.
- Debug a compile with `--no-fork-compile`: a forked child's stdin is
  `/dev/null` and its output is shown only when it dies, so `breakpoint()`,
  `--pdb` or a debug print inside the compiler goes nowhere.
