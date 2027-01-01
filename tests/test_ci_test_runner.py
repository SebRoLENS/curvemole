"""CI worker termination must preserve pytest results and completed teardown."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run_ci_tests.py"


def run_worker(directory, args, *, hard_exit, pythonpath=None):
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    if pythonpath is not None:
        env["PYTHONPATH"] = str(pythonpath)
    command = (
        f"import runpy; runner = runpy.run_path({str(RUNNER)!r}); "
        f"status = runner['main']({args!r}, hard_exit={hard_exit!r}); raise SystemExit(status)"
    )
    return subprocess.run([sys.executable, "-c", command], cwd=directory, env=env,
                          capture_output=True, text=True, timeout=20)


@pytest.mark.parametrize("status", [0, 1, 2, 3, 4, 5])
def test_completed_worker_preserves_every_pytest_exit_status(tmp_path, status):
    (tmp_path / "pytest.py").write_text(
        "import atexit\nfrom pathlib import Path\n"
        "atexit.register(lambda: Path('interpreter-exit').write_text('ran'))\n"
        "def main(args):\n"
        "    assert args == ['-q', 'example']\n"
        "    print('test output was flushed')\n"
        f"    return {status}\n", encoding="utf-8")
    result = run_worker(tmp_path, ["-q", "example"], hard_exit=True, pythonpath=tmp_path)
    assert result.returncode == status, result.stderr
    assert "test output was flushed" in result.stdout
    assert f"pytest.main returned {status}" in result.stdout
    assert not (tmp_path / "interpreter-exit").exists()


@pytest.mark.parametrize("success", [True, False])
def test_real_pytest_finalizes_fixtures_and_plugins_before_worker_exit(tmp_path, success):
    (tmp_path / "conftest.py").write_text(
        "import atexit\nfrom pathlib import Path\nimport pytest\n"
        "atexit.register(lambda: Path('interpreter-exit').write_text('ran'))\n"
        "def record(text):\n"
        "    with open('completed', 'a') as stream: stream.write(text + '\\n')\n"
        "@pytest.fixture\n"
        "def resource():\n"
        "    yield\n"
        "    record('fixture finalized')\n"
        "def pytest_sessionfinish(session, exitstatus):\n"
        "    record('session status=' + str(int(exitstatus)))\n"
        "def pytest_unconfigure(config):\n"
        "    record('plugins finalized')\n", encoding="utf-8")
    (tmp_path / "test_example.py").write_text(
        f"def test_example(resource):\n    assert {success!r}\n", encoding="utf-8")
    result = run_worker(tmp_path, ["-q", "test_example.py"], hard_exit=True)
    expected = 0 if success else 1
    assert result.returncode == expected, result.stdout + result.stderr
    assert (tmp_path / "completed").read_text().splitlines() == [
        "fixture finalized", f"session status={expected}", "plugins finalized"]
    assert not (tmp_path / "interpreter-exit").exists()


def test_normal_exit_mode_keeps_interpreter_cleanup(tmp_path):
    (tmp_path / "pytest.py").write_text(
        "import atexit\nfrom pathlib import Path\n"
        "atexit.register(lambda: Path('interpreter-exit').write_text('ran'))\n"
        "def main(args): return 0\n", encoding="utf-8")
    result = run_worker(tmp_path, [], hard_exit=False, pythonpath=tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "interpreter-exit").read_text() == "ran"


def run_shared(directory, *args, **files):
    """Run a small suite in two processes; each keyword is the text of one test file."""
    for name, text in files.items():
        (directory / f"test_{name}.py").write_text(text, encoding="utf-8")
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    return subprocess.run([sys.executable, str(RUNNER), "--jobs=2", "-q", *args], cwd=directory,
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)


PASSING = "import pytest\n@pytest.mark.parametrize('n', range(3))\ndef test_pass(n): pass\n"


def test_shared_run_completes_every_test_once_in_private_directories(tmp_path):
    record = (
        "import os, tempfile\nfrom pathlib import Path\n"
        "def test_first(tmp_path):\n"
        "    home = Path(os.environ['HOME'])\n"
        "    assert Path(tempfile.gettempdir()).is_relative_to(home)\n"
        "    assert tmp_path.is_relative_to(home.resolve())\n"
        f"    with open({str(tmp_path / 'ran')!r}, 'a') as stream: stream.write(__name__ + '\\n')\n")
    result = run_shared(tmp_path, a=record, b=record, c=PASSING,
                        d="import pytest\ndef test_skip(): pytest.skip('reason')\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASSED: 6 of 6 collected tests completed (0 failed, 1 skipped)" in result.stdout
    assert sorted((tmp_path / "ran").read_text().split()) == ["test_a", "test_b"]


def test_shared_run_reports_a_failing_test_and_completes_the_others(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")  # as a redirected Windows console
    result = run_shared(tmp_path, a="def test_bad():\n    assert 1 == 2, 'clear reason Å λ 中'\n", b=PASSING)
    assert result.returncode == 1
    assert "clear reason Å λ 中" in result.stdout
    assert "FAILED test_a.py::test_bad" in result.stdout
    assert "FAILED: 4 of 4 collected tests completed (1 failed, 0 skipped)" in result.stdout


@pytest.mark.parametrize("status", [0, 1, 7])
def test_shared_run_fails_when_a_process_exits_during_a_test(tmp_path, status):
    crash = (f"import os\ndef test_crash():\n    print('last words', flush=True)\n    os._exit({status})\n"
             "def test_lost(): pass\n")
    crash = "def test_earlier():\n    assert False, 'earlier reason'\n" + crash
    result = run_shared(tmp_path, "-s", a=crash, b=PASSING)
    assert result.returncode == 1
    assert "last words" in result.stdout
    assert "earlier reason" in result.stdout
    assert f"ended unexpectedly with exit code {status} while running test_a.py::test_crash" in result.stdout
    assert "2 tests were not completed:" in result.stdout
    assert "test_a.py::test_lost" in result.stdout


def test_shared_run_stops_a_hanging_process(tmp_path):
    hang = "import time\ndef test_hang():\n    print('started', flush=True)\n    time.sleep(600)\n"
    result = run_shared(tmp_path, "-s", "--stall-timeout=5", a=hang, b=PASSING)
    assert result.returncode == 1
    assert "stopped after 5 seconds without progress while running test_a.py::test_hang" in result.stdout
    assert "started" in result.stdout


@pytest.mark.parametrize("text", ["import missing_module_for_this_test\n", "def helper(): pass\n"])
def test_shared_run_fails_on_collection_errors_and_empty_suites(tmp_path, text):
    result = run_shared(tmp_path, a=text)
    assert result.returncode == 1, result.stdout
    assert "FAILED: 0 of 0" in result.stdout


def test_shared_run_fails_when_processes_collect_different_tests(tmp_path):
    different = "import os\nexec(f'def test_{os.getpid()}(): pass')\n"
    result = run_shared(tmp_path, a=different, b=PASSING)
    assert result.returncode == 1
    assert "The processes collected different tests" in result.stdout


def test_shared_run_combines_the_coverage_of_every_process(tmp_path):
    (tmp_path / "measured.py").write_text("def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    test = "import time\nimport measured\ndef test_it():\n    time.sleep(1)\n    assert measured.{0}()\n"
    result = run_shared(tmp_path, "-p", "pytest_cov", "--cov=measured", "--cov-report=term-missing",
                        "--cov-report=xml:coverage.xml", a=test.format("a"), b=test.format("b"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'line-rate="1"' in (tmp_path / "coverage.xml").read_text(encoding="utf-8")
    assert "100%" in result.stdout


def test_slow_file_hints_name_existing_tests():
    import runpy

    for name in runpy.run_path(str(RUNNER))["SLOW_FILES"]:
        assert (RUNNER.parents[1] / "tests" / name).is_file(), name


def test_shared_run_keeps_measuring_after_a_test_removes_the_tracer(tmp_path, monkeypatch):
    monkeypatch.setenv("COVERAGE_CORE", "pytrace")
    (tmp_path / "measured.py").write_text("def a():\n    return 1\n")
    result = run_shared(tmp_path, "-p", "pytest_cov", "--cov=measured", "--cov-report=xml:coverage.xml",
                        a="import sys\nimport measured\ndef test_remove(): sys.settrace(None)\n"
                          "def test_later(): assert measured.a() == 1\n", b=PASSING)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'line-rate="1"' in (tmp_path / "coverage.xml").read_text(encoding="utf-8")
