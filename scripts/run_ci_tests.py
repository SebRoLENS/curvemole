"""Run pytest in disposable CI workers, preserving their completed exit status.

Windows workers have occasionally stayed alive after printing a successful test
summary. End that worker directly after pytest.main returns, rather than waiting
for interpreter finalization. Pytest has already completed fixtures, reporters
and plugin shutdown at that point. Ordinary pytest commands and the application
do not use this entry point.

Without options this runs one pytest process. ``--jobs=N`` shares the same tests
between N processes, each with its own home, settings and temporary directory:

* every process collects the whole suite, then takes one test file at a time from
  the common list, so a file always runs in one process and in its usual order;
* the run succeeds only if every process ends normally and every collected test
  was completed exactly once. A crash, a hang or a lost test is an error;
* a process that completes no test for ``--stall-timeout`` seconds is stopped;
* the output of each process is printed when all have ended, failures last;
* with ``--cov`` the measurements are combined before writing the reports.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

WORKER_DIRECTORY = "CURVEMOLE_CI_WORKER_DIRECTORY"
WORKER_NUMBER = "CURVEMOLE_CI_WORKER_NUMBER"

# Started first, so that no process is left alone with a long file at the end.
# This only affects the duration: other files follow in the usual order.
SLOW_FILES: tuple[str, ...] = (
    "test_mcmc.py", "test_plot_navigation_layout.py", "test_undo_exactness.py",
    "test_plot_rendering_real.py", "test_export_superseded_files.py",
    "test_parameter_link_editor.py", "test_saved_steps_replay.py",
    "test_multi_session_import.py", "test_parameter_copy.py", "test_desktop_multi_open.py",
)


def use_utf8_output() -> None:
    """Accept every character of the test output; Windows pipes use a legacy encoding."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")


class SharedFiles:
    """Pytest plugin: run the test files that no other process has taken."""

    def __init__(self, directory: Path, number: int):
        self.directory = directory
        self.stream = (directory / f"events-{number}.jsonl").open("a", encoding="utf-8")

    def record(self, *event) -> None:
        # One flushed line per event: it must survive a crash of this process.
        self.stream.write(json.dumps(event) + "\n")
        self.stream.flush()

    def claim(self, index: int) -> bool:
        try:
            os.close(os.open(self.directory / f"claim-{index}", os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            return False
        return True

    def claimed_items(self, items):
        files: dict[str, list] = {}
        for item in items:
            files.setdefault(item.nodeid.split("::", 1)[0], []).append(item)
        slow = {name: index for index, name in enumerate(SLOW_FILES)}
        order = sorted(files, key=lambda name: slow.get(name.rsplit("/", 1)[-1], len(slow)))
        for index, name in enumerate(order):
            if self.claim(index):
                self.record("file", name)
                yield from files[name]

    def pytest_runtestloop(self, session):
        """Pytest's own loop, over the claimed files only."""
        self.record("collected", [item.nodeid for item in session.items])
        if session.testsfailed and not session.config.option.continue_on_collection_errors:
            raise session.Interrupted(f"{session.testsfailed} errors during collection")
        if session.config.option.collectonly:
            return True
        trace = sys.gettrace()
        claimed = self.claimed_items(session.items)
        item = next(claimed, None)
        while item is not None:
            following = next(claimed, None)
            self.record("start", item.nodeid)
            if trace is not None and sys.gettrace() is None:
                # Python removes a tracer that raises, as coverage's does when a test
                # exhausts the stack; the rest of the suite would not be measured.
                self.record("retrace", item.nodeid)
                sys.settrace(trace)
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
            self.record("done", item.nodeid)
            if session.shouldfail:
                raise session.Failed(session.shouldfail)
            if session.shouldstop:
                raise session.Interrupted(session.shouldstop)
            item = following
        return True

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.record("failed", report.nodeid, report.longreprtext)
        elif report.skipped:
            self.record("skipped", report.nodeid)


def main(argv: list[str] | None = None, *, hard_exit: bool | None = None) -> int:
    import pytest

    directory = os.environ.pop(WORKER_DIRECTORY, None)
    if directory is None:
        status = int(pytest.main(argv))
    else:
        use_utf8_output()
        # Removed from the environment: tests start this script themselves.
        plugin = SharedFiles(Path(directory), int(os.environ.pop(WORKER_NUMBER)))
        status = int(pytest.main(argv, plugins=[plugin]))
        plugin.record("status", status)
    print(f"CI pytest.main returned {status}; fixture teardown and pytest shutdown completed.",
          flush=True)
    if hard_exit is None:
        hard_exit = sys.platform == "win32"
    if hard_exit:
        # Do not turn failures, interruptions or collection errors into success.
        # Flush the final diagnostics before bypassing interpreter-only cleanup.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)
    return status


class Worker:
    """One pytest process with private directories, and what it has reported."""

    def __init__(self, directory: Path, number: int, arguments: list[str]):
        self.number = number
        self.events_path = directory / f"events-{number}.jsonl"
        self.log_path = directory / f"output-{number}.txt"
        self.coverage_path = directory / f"coverage-{number}"
        self.offset = 0
        self.collected: list[str] | None = None
        self.files: list[str] = []
        self.done: list[str] = []
        self.failed: dict[str, str] = {}
        self.skipped: set[str] = set()
        self.running: str | None = None
        self.status: int | None = None
        self.problem: str | None = None
        self.last_progress = time.monotonic()
        # Short names: Windows paths and Unix socket names have a length limit.
        home = directory / str(number)
        temporary = home / "t"
        temporary.mkdir(parents=True)
        environment = os.environ.copy()
        environment.update({
            WORKER_DIRECTORY: str(directory), WORKER_NUMBER: str(number),
            "HOME": str(home), "USERPROFILE": str(home),
            "TMPDIR": str(temporary), "TEMP": str(temporary), "TMP": str(temporary),
            "MPLCONFIGDIR": str(home / "mpl"), "COVERAGE_FILE": str(self.coverage_path),
        })
        for name in ("CONFIG", "DATA", "CACHE", "STATE"):
            environment[f"XDG_{name}_HOME"] = str(home / name.lower())
        with self.log_path.open("wb") as log:
            # A file, not a pipe: a surviving grandchild cannot keep us waiting.
            self.process = subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), *arguments,
                 f"--basetemp={temporary / 'p'}"],
                env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt")

    def read_events(self) -> None:
        if not self.events_path.exists():
            return
        with self.events_path.open("rb") as stream:
            stream.seek(self.offset)
            data = stream.read()
        complete = data[:data.rfind(b"\n") + 1]
        if not complete:
            return
        self.offset += len(complete)
        self.last_progress = time.monotonic()
        for line in complete.splitlines():
            kind, value, *details = json.loads(line)
            if kind == "collected":
                self.collected = value
            elif kind == "file":
                self.files.append(value)
            elif kind == "start":
                self.running = value
            elif kind == "done":
                self.done.append(value)
                self.running = None
            elif kind == "failed":
                self.failed[value] = details[0]
            elif kind == "skipped":
                self.skipped.add(value)
            elif kind == "status":
                self.status = value

    def kill(self) -> None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)
        self.process.kill()
        self.process.wait()

    def poll(self, stall_timeout: float) -> bool:
        """Update this worker and tell whether it is still running."""
        if self.problem is not None:
            return False
        code = self.process.poll()
        self.read_events()
        where = f" while running {self.running}" if self.running else ""
        if code is None:
            if time.monotonic() - self.last_progress <= stall_timeout:
                return True
            self.kill()
            self.problem = f"stopped after {stall_timeout:g} seconds without progress{where}"
        elif self.status is None:
            self.problem = f"ended unexpectedly with exit code {code}{where}"
        elif code != self.status:
            self.problem = f"pytest returned {self.status} but the process exit code was {code}"
        elif code not in (0, 1, 5):  # 5: the other processes had taken every file
            self.problem = f"pytest did not complete (exit code {code})"
        elif code == 5 and self.files:
            self.problem = "pytest ran none of the tests it had taken"
        elif code == 1 and not self.failed:
            self.problem = "pytest reported a failure outside the tests (exit code 1)"
        return False


def verify(workers: list[Worker]) -> tuple[int, list[str]]:
    """Return the size of the suite and every reason the run is not complete."""
    problems = [f"Process {worker.number} {worker.problem}" for worker in workers if worker.problem]
    collections = [worker.collected for worker in workers if worker.collected is not None]
    if not collections:
        return 0, [*problems, "No process collected the tests"]
    expected = Counter(collections[0])
    for collected in collections[1:]:
        if Counter(collected) != expected:
            different = sorted((Counter(collected) - expected) + (expected - Counter(collected)))
            problems.append(f"The processes collected different tests: {', '.join(different[:5])}")
            expected |= Counter(collected)
    if not expected:
        problems.append("No tests were collected")
    completed = Counter(name for worker in workers for name in worker.done)
    for label, names in (("not completed", sorted((expected - completed).elements())),
                         ("run more than once", sorted((completed - expected).elements()))):
        if names:
            problems.append(f"{len(names)} tests were {label}:")
            problems += [f"  {name}" for name in names[:20]]
            if len(names) > 20:
                problems.append(f"  and {len(names) - 20} more")
    return expected.total(), problems


def write_coverage(directory: Path, workers: list[Worker], reports: list[str]) -> bool:
    """Combine the measurement of every worker, then write the requested reports."""
    missing = [worker.number for worker in workers if not worker.coverage_path.exists()]
    if missing:
        print(f"No coverage measurement from process {', '.join(map(str, missing))}", flush=True)
        return False
    environment = dict(os.environ, COVERAGE_FILE=str(directory / "coverage"))

    def coverage(*arguments: str) -> bool:
        return subprocess.run([sys.executable, "-m", "coverage", *arguments],
                              env=environment, check=False).returncode == 0

    success = coverage("combine", "-q", *(str(worker.coverage_path) for worker in workers))
    for report in reports:
        kind, _, destination = report.partition(":")
        if kind.startswith("term"):
            success = coverage("report", *(["-m"] if "missing" in kind else [])) and success
        else:
            success = coverage(kind, *(["-o", destination] if destination else [])) and success
    return success


def print_output(worker: Worker, *, failed: bool) -> None:
    title = f"Output of process {worker.number} ({len(worker.done)} tests)"
    # A successful output is folded in the GitHub log; a failed one stays open.
    fold = not failed and os.environ.get("GITHUB_ACTIONS") == "true"
    print(f"::group::{title}" if fold else f"\n===== {title} =====", flush=True)
    print(worker.log_path.read_text(encoding="utf-8", errors="replace"), flush=True)
    if worker.status is None:
        # Pytest prints the reasons at its end, which this process did not reach.
        for name, reason in worker.failed.items():
            print(f"----- {name} -----\n{reason}", flush=True)
    if failed and worker.files:
        print(f"Process {worker.number} ran these files in this order:\n  {' '.join(worker.files)}",
              flush=True)
    if fold:
        print("::endgroup::", flush=True)


def run_parallel(jobs: int, arguments: list[str], *, stall_timeout: float) -> int:
    started = time.monotonic()
    reports = [value.partition("=")[2] for value in arguments if value.startswith("--cov-report=")]
    arguments = [value for value in arguments if not value.startswith("--cov-report=")]
    measure = any(value == "--cov" or value.startswith("--cov=") for value in arguments)
    if measure:
        arguments.append("--cov-report=")
    directory = Path(tempfile.mkdtemp(prefix="cm"))
    workers: list[Worker] = []
    try:
        for number in range(1, jobs + 1):
            workers.append(Worker(directory, number, arguments))
        next_message = started + 60
        while any([worker.poll(stall_timeout) for worker in workers]):
            if time.monotonic() >= next_message:
                next_message += 60
                total = max((len(worker.collected or ()) for worker in workers), default=0)
                print(f"{time.monotonic() - started:5.0f} s: "
                      f"{sum(len(worker.done) for worker in workers)} of {total} tests, "
                      f"{sum(len(worker.failed) for worker in workers)} failed; now "
                      + ", ".join(worker.running or "-" for worker in workers), flush=True)
            time.sleep(0.2)

        total, problems = verify(workers)
        failures = [name for worker in workers for name in worker.failed]
        for bad in (False, True):
            for worker in workers:
                if bool(worker.problem or worker.failed) == bad:
                    print_output(worker, failed=bad)
        if measure and not problems and not write_coverage(directory, workers, reports):
            problems.append("The coverage reports could not be written")
        completed = sum(len(worker.done) for worker in workers)
        skipped = sum(len(worker.skipped) for worker in workers)
        for name in failures:
            print(f"FAILED {name}")
        for problem in problems:
            print(f"ERROR {problem}" if not problem.startswith("  ") else problem)
        print(f"{'FAILED' if failures or problems else 'PASSED'}: {completed} of {total} collected "
              f"tests completed ({len(failures)} failed, {skipped} skipped) in {jobs} processes, "
              f"{time.monotonic() - started:.0f} s", flush=True)
        return 1 if failures or problems else 0
    finally:
        for worker in workers:
            if worker.process.poll() is None:
                worker.kill()
        shutil.rmtree(directory, ignore_errors=True)


def command_line(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--jobs", default="1")
    parser.add_argument("--stall-timeout", type=float, default=600)
    options, arguments = parser.parse_known_args(argv)
    jobs = (os.cpu_count() or 1) if options.jobs == "auto" else int(options.jobs)
    if jobs <= 1:
        return main(arguments)
    use_utf8_output()
    return run_parallel(jobs, arguments, stall_timeout=options.stall_timeout)


if __name__ == "__main__":
    raise SystemExit(command_line(sys.argv[1:]))
