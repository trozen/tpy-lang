"""The harness and what the compiler is made of: a test binary holds the runtime's own C++
sources, with or without the cache of the compiled stdlib (`conftest.build_and_run`), and
the key of that cache follows every file of the compiler."""

import sys
from importlib.util import spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest


@pytest.mark.parametrize("cached", [None, []], ids=["no_cache", "empty_cache"])
def test_a_program_named_as_a_source_of_the_runtime(cached: list[str] | None, tmp_path: Path,
                                                    pytestconfig: pytest.Config) -> None:
    if conftest.exec_is_cross() or any(map(pytestconfig.getoption, ("--build-only", "--no-exec"))):
        pytest.skip("needs a binary that runs here")
    code = tmp_path / "sys_impl.d" / "src" / "sys_impl.cpp"
    code.parent.mkdir(parents=True)
    code.write_text("#include <tpy/tpy.hpp>\n"
                    "namespace tpy { extern const BigInt sys_maxsize; }\n"
                    "int main() { return ::tpy::sys_maxsize > ::tpy::BigInt(1) ? 0 : 1; }\n")
    done = conftest.build_and_run(tmp_path, "sys_impl", all_cpp_files=[code],
                                  precompiled_objects=cached, exclude_cpp_relpaths=set())
    assert done.success, done.stderr


def test_the_key_of_the_cache_follows_a_package(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    code = tmp_path / "bodies.py"
    code.write_text("a = 1\n")
    key = conftest._tpyc_hash.__wrapped__
    before = key()
    spec = spec_from_file_location("tpy_cpp", tmp_path / "__init__.py",
                                   submodule_search_locations=[str(tmp_path)])
    monkeypatch.setitem(sys.modules, "tpy_cpp", SimpleNamespace(__spec__=spec))
    with_it = key()
    code.write_text("a = 2\n")
    assert len({before, with_it, key()}) == 3
