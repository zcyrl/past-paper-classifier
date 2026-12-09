"""Long jobs (download, process, build) run in the background, so switching steps never stops them.

Each subject runs in its own app process, so one registry per process is one registry per subject.
A job never calls Streamlit itself; pages read its progress with jobs.get(name) and draw it.
"""
from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field

import streamlit as st


@dataclass
class Job:
    name: str
    label: str
    progress: float = 0.0
    text: str = ""
    lines: list = field(default_factory=list)
    result: object = None
    error: str = ""
    done: bool = False
    started: float = field(default_factory=time.time)
    finished: float = 0.0
    seen: bool = False                 # the page has redrawn once after it finished (header counts refresh)
    stoppable: bool = False
    cancelled: bool = False

    def log(self, message):
        self.lines.append(str(message))
        del self.lines[:-200]

    def set_progress(self, fraction, text=""):
        self.progress, self.text = max(0.0, min(1.0, float(fraction))), str(text)

    @property
    def running(self) -> bool:
        return not self.done


@st.cache_resource
def _registry() -> dict:
    return {"jobs": {}, "lock": threading.Lock()}


def get(name: str) -> Job | None:
    return _registry()["jobs"].get(name)


def busy() -> list:
    """Jobs still running (any name)."""
    return [j for j in _registry()["jobs"].values() if j.running]


def start(name: str, label: str, fn, stoppable: bool = False, **kwargs) -> Job:
    """Run fn(log=..., progress=..., **kwargs) in a thread. Does nothing if a job with this name is running.
    stoppable: fn also gets stop=<callable>, true once someone pressed Stop (fn checks it between steps)."""
    reg = _registry()
    with reg["lock"]:
        old = reg["jobs"].get(name)
        if old and old.running:
            return old
        job = Job(name, label, stoppable=stoppable)
        reg["jobs"][name] = job
    if stoppable:
        kwargs["stop"] = lambda: job.cancelled

    def run():
        try:
            job.result = fn(log=job.log, progress=job.set_progress, **kwargs)
            job.progress = 1.0
        except Exception as e:              # shown on the page; the app keeps working
            job.error = f"{e}"
            job.log(traceback.format_exc(limit=3))
        finally:
            job.done, job.finished = True, time.time()

    threading.Thread(target=run, name=f"job-{name}", daemon=True).start()
    return job


def clear(name: str):
    reg = _registry()
    with reg["lock"]:
        job = reg["jobs"].get(name)
        if job and job.done:
            reg["jobs"].pop(name, None)


def cancel(name: str):
    job = get(name)
    if job and job.running and job.stoppable:
        job.cancelled = True
        job.text = "stopping after this file"
