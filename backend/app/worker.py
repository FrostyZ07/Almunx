"""Batch 5 owns this file. The chat route adds tasks to the queue, then calls wake()."""

from fastapi import FastAPI


def start(app: FastAPI) -> None:
    """Called once at startup: start the worker thread and sweep up tasks left from last time."""


def wake() -> None:
    """Called after a task is added. Must return at once."""


def stop() -> None:
    """Called at shutdown."""
