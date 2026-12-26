"""Rerun a finished workflow run whose only failures are jobs GitHub never started.

GitHub cancels a job that receives no hosted runner within about fifteen minutes,
mostly on macOS. Such a job has executed nothing, so repeating it cannot hide a
failure. One job that failed for any other reason leaves the whole run untouched.

GitHub also runs the jobs that depend on a repeated one. Publishing jobs run on Linux
after every platform has succeeded, so a missing macOS or Windows runner always stops
the run before the publication that depends on it.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from urllib.parse import quote

MAX_ATTEMPTS = 3
UNASSIGNED = "The job was not acquired by Runner of type hosted"
# This gate only repeats the results of the other jobs, which are all examined here.
SUMMARY_JOBS = {"CI result"}
# Test and build jobs only: every job that can publish or write a branch runs on Linux.
RETRIED_LABELS = ("macos-", "windows-")
PASSED = {"success", "skipped", "neutral"}


def api(path: str, *options: str) -> dict | list:
    repository = os.environ["GITHUB_REPOSITORY"]
    return json.loads(subprocess.check_output(
        ["gh", "api", *options, f"repos/{repository}/{path}"], text=True))


def never_started(job: dict) -> bool:
    if job.get("runner_id") or job.get("steps"):
        return False
    if not any(label.startswith(RETRIED_LABELS) for label in job["labels"]):
        return False
    return any(UNASSIGNED in (note.get("message") or "")
               for note in api(f"check-runs/{job['id']}/annotations?per_page=100"))


def refusal(run: dict, attempt: int) -> str:
    """Why this run must not be repeated, or an empty string."""
    if run["status"] != "completed" or run["run_attempt"] != attempt:
        return "it is already running again"
    if attempt >= MAX_ATTEMPTS:
        return f"it already had {attempt} attempts"
    latest = api(f"actions/workflows/{run['workflow_id']}/runs"
                 f"?branch={quote(run['head_branch'], safe='')}&event={run['event']}&per_page=1")["workflow_runs"]
    if not latest or latest[0]["id"] != run["id"]:
        return "a newer run replaces it"
    pages = api(f"actions/runs/{run['id']}/jobs?per_page=100&filter=latest", "--paginate", "--slurp")
    failed = [job for page in pages for job in page["jobs"] if job["conclusion"] not in PASSED]
    causes = [job for job in failed if job["name"] not in SUMMARY_JOBS]
    if not causes:
        return "no failed job was found"
    real = [job["name"] for job in causes if not never_started(job)]
    if real:
        return "these jobs are not macOS or Windows jobs left without a runner: " + ", ".join(real)
    print("Jobs without a runner: " + ", ".join(job["name"] for job in causes))
    return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    args = parser.parse_args()
    reason = refusal(api(f"actions/runs/{args.run_id}"), args.attempt)
    if reason:
        print(f"Run {args.run_id} is not repeated: {reason}.")
        return
    subprocess.run(["gh", "run", "rerun", str(args.run_id), "--failed",
                    "--repo", os.environ["GITHUB_REPOSITORY"]], check=True)
    print(f"::notice::Requested attempt {args.attempt + 1} of run {args.run_id}.")


if __name__ == "__main__":
    main()
