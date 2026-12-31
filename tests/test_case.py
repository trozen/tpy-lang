"""Unified test case runner: compile + optional exec + optional CPython verification.

Each folder under tests/cases/ becomes one test item. The COMP phase compares
the diagnostics and validates the annotations, of every case. A case then is
right, and tests/working_cases.txt lists it, or the backend refused it, and it
ends as an expected failure, "not yet working"; anything else fails. The
generated C++ and MIR verdicts under expected/ are another backend's: nothing
compares, rewrites or deletes them, except where options.json says
`compare_cpp`: there the C++ is compared like the rest.

The EXEC phase skips when this exact build already ran green on this machine's
toolchain, tracked by a local content-addressed cache (see conftest's
exec-results helpers). This is local, not committed: a fresh checkout
re-verifies the C++ build+run once, then caches, so `--force-exec` is no longer
needed to exercise exec. The CPY phase skips via committed fingerprints
(CPython output is toolchain-independent, so a committed key is portable).

Flags:
    --cxx VALUE          C++ toolchain for exec (mirrors `tpyc --cxx`; `list`
                         to enumerate). Re-keys the stdlib/PCH/exec caches.
    --force-exec         Run exec/cpy phases unconditionally (bypass auto-skip).
    --clean              Wipe shared PCH + stdlib .o + exec-results caches;
                         implies --force-exec.
    --add-working-cases  List the cases that are right instead of failing the
                         unlisted ones.
    --update-snapshots   Regenerate expected files + fingerprints; implies
                         --force-exec. Equivalent to UPDATE_EXPECTED=1.
    UPDATE_EXPECTED=1    Env-var form of --update-snapshots (for CI / wrappers).
    TPY_KEEP_TEST_BINARIES=1  Keep linked per-case binaries after a passing
                         exec phase (default: deleted -- nothing reads them
                         and they accumulate ~2.3MB per case).
"""

import dataclasses
import shutil
import warnings
from pathlib import Path

import pytest

from conftest import (
    NOT_YET_WORKING,
    RIGHT,
    TESTS_DIR,
    UPDATE_EXPECTED,
    check_refused_case,
    stopped_elsewhere,
    read_working_cases,
    record_case_verdict,
    unlisted_right_case_problem,
    KEEP_TEST_BINARIES,
    case_binary_path,
    get_module_name,
    plugin_extensions_for,
    compile_for_case,
    get_case_default_int,
    validate_annotations,
    error_case_annotation_problems,
    fail_annotations,
    load_case_options,
    module_to_expected_path,
    check_or_update,
    discover_cases,
    find_extra_src_files,
    find_extra_include_dirs,
    find_force_includes,
    build_and_run,
    cpy_phase_applicable,
    exec_is_cross,
    get_stdlib_cache,
    merge_link_flags,
    plan_exec_phase,
    run_cpython,
    compute_session_fingerprints,
    read_session_fingerprints,
    compute_cpy_fingerprints,
    read_fingerprints,
    write_fingerprints,
    compute_exec_fingerprint,
    exec_pass_is_cached,
    record_exec_pass,
    record_exec_outcome,
    record_stale_fingerprint,
)


def _sweep_case_binary(build_dir: Path, module_name: str) -> None:
    """Drop the case's linked binary unless TPY_KEEP_TEST_BINARIES asks
    otherwise -- called on every non-failing exit path so dead executables
    never accumulate under tests/cases/."""
    if not KEEP_TEST_BINARIES:
        try:
            case_binary_path(build_dir, module_name).unlink(missing_ok=True)
        except OSError:
            pass


@pytest.mark.parametrize("case_dir, main_src", [
    pytest.param(case_dir, main_src, id=name)
    for name, case_dir, main_src in discover_cases()
])
def test_case(case_dir, main_src, request):
    name = case_dir.relative_to(TESTS_DIR).as_posix()
    _check_case(name, case_dir, main_src, request)
    # Every check of the case passed.
    record_case_verdict(request, RIGHT)
    if name not in read_working_cases():
        problem = unlisted_right_case_problem(request.config, name)
        if problem:
            pytest.fail(problem, pytrace=False)


def _check_cpp(expected_dir: Path,
               modules: list[tuple[str, Path | None, Path | None, bool]]) -> None:
    """The generated files of the case's own modules, and no others."""
    folders = [expected_dir / "include", expected_dir / "src"]
    if UPDATE_EXPECTED:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
    compared = set()
    for name, hpp, cpp, is_local in modules:
        for ext, generated in ((".hpp", hpp), (".cpp", cpp)):
            if is_local and generated is not None:
                expected = module_to_expected_path(expected_dir, name, ext)
                compared.add(expected)
                check_or_update(generated.read_text(), expected, f"{name}{ext}",
                                name_function=True)
    left = sorted(str(p.relative_to(expected_dir)) for folder in folders
                  for p in folder.rglob("*") if p.is_file() and p not in compared)
    if left:
        pytest.fail(f"Nothing generates these files under {expected_dir}: {', '.join(left)}",
                    pytrace=False)


def _check_case(name: str, case_dir: Path, main_src: Path, request) -> None:
    """Returns when the case is right; fails, or ends as not yet working when
    the front end is right and the backend refused the program."""
    expected_dir = case_dir / "expected"
    # Plugin-claimed extensions (e.g. `.pas`) strip alongside `.py` so
    # the module name matches what the compiler derives internally.
    # The set is asked from the same conftest helper that wires the
    # plugin into Compiler -- both sides agree on which extensions
    # a given test's frontend claims.
    module_name = get_module_name(
        main_src, plugin_extensions_for(main_src))
    build_dir = case_dir / "__tpyc__"
    is_error = case_dir.name.startswith("error_")
    is_panic = case_dir.name.startswith("panic_")
    is_warn = case_dir.name.startswith("warn_")
    force_exec = (
        request.config.getoption("--force-exec")
        or request.config.getoption("--clean")
        or UPDATE_EXPECTED
    )
    no_exec = request.config.getoption("--no-exec")
    # Cross toolchains auto-degrade to build-only: the binaries cannot run
    # here, so manual and CI invocations behave identically with no flag.
    build_only = request.config.getoption("--build-only") or exec_is_cross()

    # An error case's annotations are gated as a set (see
    # `error_case_annotation_problems`): at least one `error` leg, no `ok`.
    # Read off src/ alone, so it runs before update mode wipes the tree.
    src_dir = case_dir / "src"
    if is_error:
        problems = error_case_annotation_problems(src_dir)
        if problems:
            pytest.fail("\n".join(problems), pytrace=False)

    # ----- COMP PHASE ---------------------------------------------------------
    result = compile_for_case(
        main_src, build_dir, request.config, default_int=get_case_default_int(case_dir))

    expected_diag = expected_dir / "diag.txt"
    result = stopped_elsewhere(name, result)
    if result.unfinished and is_error and name in read_working_cases():
        # Listed: the refusal is the error the case expects.
        result = dataclasses.replace(result, refusal=None, unfinished=False,
                                     diagnostics=f"{result.diagnostics}{result.refusal}\n")
    if result.refusal is not None:
        check_refused_case(name, expected_diag, result.diagnostics)
        # Against diag.txt: a leg may stand on a line only it still has.
        expected = expected_diag.read_text() if expected_diag.exists() else ""
        errors = [e for f in sorted(src_dir.rglob("*.py"))
                  for e in validate_annotations(f, expected)] + result.annotation_errors
        if errors:
            pytest.fail("\n".join(errors), pytrace=False)
        if name in read_working_cases():
            pytest.fail(f"The compiler refuses a listed case: {result.refusal}",
                        pytrace=False)
        if UPDATE_EXPECTED:
            pytest.fail(f"Nothing to regenerate, no program runs: {result.refusal}",
                        pytrace=False)
        record_case_verdict(request, NOT_YET_WORKING)
        pytest.xfail(NOT_YET_WORKING)

    # In update mode, clear stale artifacts so nothing lingers from a previous run
    if UPDATE_EXPECTED:
        for fname in ("diag.txt", "output.txt", "panic.txt", ".fingerprints"):
            f = expected_dir / fname
            if f.exists():
                f.unlink()

    # Diagnostics snapshot
    check_or_update(result.diagnostics, expected_diag, "Diagnostics")

    # Inline # tpyc: annotations must match diagnostics. Validated in update
    # mode too, against the diagnostics just snapshotted: an update run that
    # skipped this rewrote diag.txt around a wrong annotation and left the
    # NEXT plain run to fail on it.
    all_annotation_errors: list[str] = []
    for src_file in sorted(src_dir.rglob("*.py")):
        all_annotation_errors.extend(validate_annotations(src_file, result.diagnostics))
    fail_annotations(request, all_annotation_errors)

    # Handle compile failure
    if not result.success:
        if not UPDATE_EXPECTED and not is_error:
            pytest.fail(
                f"Non-error test failed to compile: {main_src}\n"
                f"--- diagnostics ---\n{result.diagnostics}",
                pytrace=False,
            )
        # Error cases stop here: no code to verify, no runtime to run
        return

    # Error tests must NOT compile successfully -- in update mode too: the
    # only snapshot an error case owns is diag.txt, already written, and
    # running on would record output for a case that asserts a rejection.
    if is_error:
        pytest.fail(
            f"Error test compiled successfully (expected compilation failure): {main_src}",
            pytrace=False,
        )

    if load_case_options(case_dir).get("compare_cpp"):
        _check_cpp(expected_dir, result.all_modules)

    # Additional semantic annotations. These read compile facts and feed no
    # snapshot, so a wrong one cannot corrupt a regeneration; they keep the
    # update-mode exemption CLAUDE.md documents.
    if not UPDATE_EXPECTED and result.annotation_errors:
        pytest.fail("\n".join(result.annotation_errors), pytrace=False)

    # ----- EXEC PHASE ---------------------------------------------------------

    # Entry native_module has no generated .cpp -- nothing to build/run
    entry_cpp = next(
        (cpp for name, _, cpp, _ in result.all_modules if name == module_name),
        None,
    )
    if entry_cpp is None:
        return

    # cpy phase still skips via committed fingerprints (CPython output is
    # toolchain-independent, so a committed key is portable); exec does not.
    cpy_stubs_unchanged = (
        compute_session_fingerprints()["cpy_stubs"]
        == read_session_fingerprints().get("cpy_stubs")
    )
    case_fps = read_fingerprints(case_dir)

    expected_runtime_file = expected_dir / ("panic.txt" if is_panic else "output.txt")

    # Exec is gated on a local, content-addressed pass marker (see conftest):
    # skip only when this exact build already ran green on this machine's
    # toolchain -- a committed fingerprint can't attest the build worked here.
    # get_stdlib_cache() is memoized + prewarmed in pytest_configure, so
    # fetching it here (rather than only in the build branch below) is cheap.
    # Under --no-exec nothing builds, so skip it -- building the .o set here
    # would need a C++ toolchain the exec-free run doesn't require.
    # A `library` of the case's own is built with the case: those objects are not its.
    stdlib_cache = (None if no_exec or "library" in load_case_options(case_dir)
                    else get_stdlib_cache())
    # System-mode deps (--dep-mode) are not compiled into the stdlib cache;
    # the cache's link flags must join the case's own (empty in bundled mode).
    tp_link_flags = merge_link_flags(
        result.third_party_link_flags,
        stdlib_cache.link_flags if stdlib_cache else [])
    # Build-only skips the fingerprint entirely: it neither reads the marker
    # (its answer must be a current build) nor records one (built != ran green).
    exec_fp = ""
    marker_hit = False
    if not no_exec and not build_only:
        exec_fp = compute_exec_fingerprint(
            case_dir, result.all_modules,
            result.link_flags, tp_link_flags,
            stdlib_output_hash=stdlib_cache.output_hash if stdlib_cache else "",
        )
        marker_hit = exec_pass_is_cached(exec_fp)
    plan = plan_exec_phase(no_exec=no_exec, build_only=build_only,
                           force_exec=force_exec,
                           expected_exists=expected_runtime_file.exists(),
                           marker_hit=marker_hit)

    if plan == "disabled":
        record_exec_outcome("disabled")
    elif plan in ("build", "build+run"):
        all_cpp_files = [cpp for _, _, cpp, _ in result.all_modules if cpp is not None]
        extra_src = find_extra_src_files(case_dir)
        extra_includes = find_extra_include_dirs(case_dir)
        force_includes = find_force_includes(case_dir)
        cache = stdlib_cache
        # Combine test-supplied include dirs with third-party-resolved ones
        # (e.g. PCRE2 src dir for tests that import the `re` module).
        all_extra_includes = list(extra_includes) + list(result.third_party_include_dirs)
        # Third-party C sources (e.g. PCRE2 .c) are pre-compiled into the
        # stdlib cache; don't re-compile per-test or we'd duplicate symbols.
        per_test_c_sources = None if cache and cache.objects else (result.third_party_c_sources or None)
        run_result = build_and_run(
            build_dir, module_name,
            all_cpp_files=all_cpp_files,
            extra_src_files=extra_src or None,
            extra_include_dirs=all_extra_includes or None,
            force_includes=force_includes or None,
            link_flags=result.link_flags or None,
            precompiled_objects=cache.objects if cache else None,
            exclude_cpp_relpaths=cache.cpp_relpaths if cache else None,
            extra_link_flags=tp_link_flags or None,
            c_sources=per_test_c_sources,
            run=(plan == "build+run"),
        )
        if run_result.cpp_build_failed:
            pytest.fail(
                f"C++ compilation failed for {main_src}.\n"
                f"--- stderr ---\n{run_result.stderr}",
                pytrace=False,
            )
        if plan == "build":
            # Linked cleanly -- build-only's whole signal. Nothing ran, so
            # there is no output to compare and no pass marker to record.
            record_exec_outcome("built")
        elif run_result.success:
            if is_panic and not UPDATE_EXPECTED:
                pytest.fail(f"Panic test ended without a panic: {main_src}", pytrace=False)
            check_or_update(run_result.stdout, expected_dir / "output.txt", "Output")
        else:
            if not UPDATE_EXPECTED and not is_panic:
                pytest.fail(
                    f"Non-panic test panicked for {main_src} (exit code {run_result.returncode}).\n"
                    f"--- stderr ---\n{run_result.stderr}",
                    pytrace=False,
                )
            check_or_update(run_result.stderr, expected_dir / "panic.txt", "Panic output")
            # Panic tests may also print on stdout before the panic
            # (tpy_terminate_handler flushes stdout). Capture that
            # too so pre-panic side effects are observable. Guard on
            # either side having content so empty-stdout panic tests
            # don't generate stub files, but a regression that drops
            # stdout from a test that previously had observable
            # pre-panic output is still caught.
            if run_result.stdout or (expected_dir / "output.txt").exists():
                check_or_update(run_result.stdout, expected_dir / "output.txt", "Output")
        if plan == "build+run":
            # All comparisons above raise on mismatch, so reaching here means
            # the build+run reproduced the expected output: cache the pass so
            # unchanged cases skip exec on the next run without --force-exec.
            record_exec_pass(exec_fp, request.node.name)
            record_exec_outcome("ran")
    else:
        record_exec_outcome("skipped")
        if not is_warn and not (expected_dir / "output.txt").exists() and not is_panic:
            # Compiled cleanly but no expected output recorded; warn so user can
            # run update_snapshots.py -k <case>
            warnings.warn(
                f"Test '{case_dir.name}' compiles but has no expected/output.txt "
                f"(run update_snapshots.py -k {case_dir.name})",
                stacklevel=1,
            )

    # Exec checks passed (failures raise above): drop the linked binary
    # unless explicitly kept. Rebuilds don't read it, so retaining it only
    # accumulates dead executables across the corpus. Swept on the
    # marker-cache skip path too, so binaries left by older harness versions
    # (or by runs with TPY_KEEP_TEST_BINARIES=1) disappear on the next suite
    # run.
    _sweep_case_binary(build_dir, module_name)

    # ----- CPY PHASE ----------------------------------------------------------

    ran_cpy = False
    current_cpy_fps: dict[str, str] | None = None
    cpy_applicable = cpy_phase_applicable(
        build_only=build_only,
        no_cpy=request.config.getoption("--no-cpy"),
        is_panic=is_panic,
        no_cpython_marker=(case_dir / "no_cpython.txt").exists(),
        output_exists=(expected_dir / "output.txt").exists(),
    )
    if cpy_applicable:
        current_cpy_fps = compute_cpy_fingerprints(main_src)
        sources_unchanged = all(
            case_fps.get(key) == current_cpy_fps.get(key) for key in ("main", "cpy_src")
        )
        can_skip_cpy = (
            not force_exec
            and cpy_stubs_unchanged
            and sources_unchanged
        )
        if not can_skip_cpy:
            ran_cpy = True
            cpython_output = run_cpython(main_src)
            # Cpy never writes output.txt -- the exec phase is the source of
            # truth. Even in UPDATE_EXPECTED, cpy must agree with what exec
            # wrote, otherwise the test fails with a clear diff.
            check_or_update(
                cpython_output,
                expected_dir / "output.txt",
                "CPython output",
                compare_only=True,
            )

        # Warn when the per-case CPython-run fingerprint is stale. The next non-
        # forced run will re-execute cpy until it's refreshed.
        # Skip the warning when only the session-level cpy_stubs hash was stale --
        # that's already surfaced once at session start, no need to repeat per case.
        if (
            ran_cpy
            and not UPDATE_EXPECTED
            and cpy_stubs_unchanged
            and not sources_unchanged
        ):
            record_stale_fingerprint(case_dir.name)
            warnings.warn(
                f"Test '{case_dir.name}': CPython-run fingerprint stale -- "
                f"the next non-forced run will re-execute cpy. "
                f"Refresh via update_snapshots.py -k {case_dir.name}",
                stacklevel=1,
            )

    # ----- Record per-case fingerprint in update mode ------------------------
    # The only committed per-case fingerprints left are `main` and `cpy_src`,
    # which gate the (toolchain-independent) cpy phase. Exec inputs are
    # tracked by the local exec cache instead, so they're no longer recorded here. Session-level
    # fingerprints are written once on master by pytest_configure.
    if UPDATE_EXPECTED:
        new_fps: dict[str, str] = {}
        if ran_cpy and current_cpy_fps is not None:
            new_fps.update(current_cpy_fps)
        # write_fingerprints removes the file when new_fps is empty, so cases
        # with no cpy phase end up with no per-case fingerprint file.
        write_fingerprints(case_dir, new_fps)
