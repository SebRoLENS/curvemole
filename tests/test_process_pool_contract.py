"""managed_process_pool reads two private ProcessPoolExecutor attributes to bound
teardown. If a Python release renames them, teardown would silently stop
terminating stuck workers; this contract test catches that."""
import multiprocessing
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from curvemole.core.process_pool import managed_process_pool


def _sleep(seconds):
    time.sleep(seconds)
    return seconds


def test_executor_still_exposes_the_attributes_used_for_teardown():
    pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    try:
        pool.submit(_sleep, 0).result(timeout=60)
        assert isinstance(getattr(pool, "_processes", None), dict)
        assert getattr(pool, "_executor_manager_thread", None) is not None
    finally:
        pool.shutdown(wait=True)


def test_teardown_terminates_a_worker_that_is_still_busy():
    pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    started = time.monotonic()
    with managed_process_pool(pool):
        pool.submit(_sleep, 0).result(timeout=60)  # worker is up
        processes = list(pool._processes.values())
        pool.submit(_sleep, 120)  # would block an ordinary shutdown for two minutes
    assert time.monotonic() - started < 60
    assert processes and not any(process.is_alive() for process in processes)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc to find the workers")
@pytest.mark.parametrize("kind", ["fit", "uncertainty"])
def test_workers_stop_when_the_parent_is_killed(kind):
    """A killed or crashed CurveMole cannot run the teardown of its pools."""
    code = """
import multiprocessing, sys, time
from concurrent.futures import ProcessPoolExecutor
from curvemole.core.fitting import _init_fit_process
from curvemole.core.uncertainty import _init_uncertainty_worker
if __name__ == "__main__":
    context = multiprocessing.get_context("spawn")
    initializer, arguments = {"fit": (_init_fit_process, (None, {})),
                              "uncertainty": (_init_uncertainty_worker, (None, {}, None, 1.0))}[sys.argv[1]]
    pool = ProcessPoolExecutor(2, mp_context=context, initializer=initializer, initargs=arguments)
    futures = [pool.submit(time.sleep, value) for value in (0, 0, 300, 300, 300)]
    futures[0].result(); futures[1].result()
    print(*pool._processes, flush=True)
    time.sleep(300)
"""
    parent = subprocess.Popen([sys.executable, "-c", code, kind], stdout=subprocess.PIPE, text=True)
    workers = [int(value) for value in parent.stdout.readline().split()]
    try:
        assert len(workers) == 2 and all(map(_running, workers))
        parent.kill()
        parent.wait()
        deadline = time.monotonic() + 10
        while any(map(_running, workers)) and time.monotonic() < deadline:
            time.sleep(.05)
        assert not any(map(_running, workers))
    finally:
        parent.kill()
        parent.wait()
        parent.stdout.close()
        for pid in filter(_running, workers):
            os.kill(pid, signal.SIGKILL)


def _running(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False
