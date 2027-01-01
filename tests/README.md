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

## Working cases

Every case runs the front end, and its diagnostics and annotations are
compared. After that a case is one of:

- **right**: listed in `tests/working_cases.txt`, one `cases/<group>/<case>` per
  line. Everything is compared: diagnostics, and output and panic text once a
  program compiles.
- **not yet working**: the front end gave what it should and the backend
  refused the program. It is an expected failure (`-rx` prints why).

Anything else fails: a crash, a changed diagnostic, a wrong annotation, another
error, a listed case that is not right, a right case that is not listed. The
`tpy| cases:` line of the summary counts both kinds.

`tests/lacking_diagnostics.txt` lists the cases whose `diag.txt` holds
diagnostics nothing here gives, each with exactly those lines. The rest of
such a case is compared as everywhere; once a listed line comes back, or
another one goes missing, the case fails until its entry is right again. A case
is in one of the two files only.

A line behind `+ ` in that file is the opposite: a diagnostic given for now that `diag.txt`
does not have. Where it is the error that ends the compile, the program stops there instead
of at the backend's refusal, and what `diag.txt` has beyond it is listed as lacking. Such an entry
says that a program which does not compile yet stops for a wrong reason; the reason is filed.

The generated C++ and `mir.txt` under `expected/` come from the compiler on
`master`: nothing here compares, rewrites or deletes them, except in a group
with `compare_cpp` ("The minimal library"), and
`# tpyc: mir...` notes are not checked.

    uv run pytest tests/test_case.py --add-working-cases

adds the unlisted cases that are right. It has to see a case's output to call
it right, so together with `--no-exec`, `--build-only`, `--no-cpy` or a cross
toolchain it is refused, except for a selection of `error_` cases with
`--no-exec`. `--update-snapshots` fails on a case the backend refuses and leaves
its files alone: the backend's refusal is never an expected result.

A macro refuses in the same words (`MacroNotSupportedYet`: "compiling print() with 'file=' is
not supported yet"), and a program it refuses is not yet working either. The front end has
then stopped there: every line of `diag.txt` it did not come to is listed in
`tests/lacking_diagnostics.txt` like any other. An `error_` case
that is listed may expect such a refusal: its `diag.txt` ends in it, and the case is right.

A test outside `tests/cases` that needs a compiled program carries
`tpyc.testing.needs_backend`: an expected failure when the backend's refusal is
what stopped it, a failure for any other reason and when it passes (remove the
mark then).

## Sweeps

`tests/test_sweeps.py` compiles generated programs -- one per combination of a
type and a position -- and compares sema's verdict and warnings with the tables
`tests/sweeps/<name>.expected.json`. The generators are the modules beside them:
argument families, reference sinks, property positions, tuple elements. After an
intended change of a verdict:

    uv run python tests/update_sweeps.py [<name>...]

## The minimal library

The first programs of the new pipeline are the cases of `tests/cases/new_thir`,
whose `options.json` says `"library": "tests/new_thir/lib"`: they compile
against `tests/new_thir/lib`, the real library's files with the few
declarations those programs use. Like the real library's, its files get no
warnings: a case does not report them, only errors. Only `tpy/_bootstrap` and `tpy/_typing` are
whole copies. They are copied word for word, but the
operators and constructors of the number types leave out their C++ text (they belong to the
language, and the C++ output spells them). The methods of `str`, `bytes`, `StrView` and
`BytesView` stand as in the real library, with `@cpp_template` or the name of a C++ function
(`@native("tpy::str_concat", function=True, ...)`); the last two are there because sema holds
some locals as views and compares them by the methods of these. `tpy/_core/_functions.py` has
`len_truth`, which the lowering calls by itself for the truth of an object with `__len__`, and
`copy`, whose import makes the module part of every program. Any other C++ text is written
`@native(cpp_template=...)`. Any other declaration
enters with the program that needs it, and each program has to be right on the real
library too. `testlib.py` holds what only tests use, `print` with one value
per call and, if wanted, a word before it that names the section of the case, which `builtins`
passes on (the word is written before the value is worked out, so a value that prints is kept in a
name first): the real one is a macro, and this library has none. It prints `bytes` as the
real one does, by the runtime's `BytesPrinter`, so without a copy.
`tests/test_new_thir_lib.py` holds the declarations to the real ones, and
`tests/test_new_thir_run.py` runs the same cases on the real library.

The group's `"compare_cpp": true` says that the C++ under `expected/` is this
backend's own: it is compared and regenerated like the other expected files.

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
  (nothing publishes settled types there).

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
The function is `conftest.compile_case` -- diagnostics, every comp-only
annotation check (`type()`, `non_null()`, `bounds_safe()`, `is_send()`,
`frame_send()`, ...) and the C++ written into the case's `__tpyc__`. The
checks run once per local module, each against that module's own sema facts
(`conftest.validate_module_annotations`), so an annotation in a sibling
module is checked like one in `main.py`; an error names its file.

- Template keys: `base` prepares the implicit stdlib; `asyncio` adds a layer
  rooted at `asyncio`. A `base` child whose program reaches asyncio answers
  "reroute" before analyzing anything and the case goes to `asyncio`.
- What the function raised (`pytest.fail` included) is raised again in the
  worker, with the child's traceback as a note. A child killed by a signal
  fails its test with the signal and the child's stderr. A reroute or a
  refusal raised by `run()` wins over whatever the function made of it.
- The program compiles in the worker process instead (the plain path) with
  `--no-fork-compile`, off Linux, for a compiler configuration that is not
  the templates' (a non-default `default_int`, other library directories),
  for a case's `plugin` / `dsl_opts` / `library`, when the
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
