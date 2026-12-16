"""Exceptions shared by background job runners."""

from __future__ import annotations


class JobError(Exception):
    """An expected, user-reportable job failure. The message is shown in the dashboard."""


class JobCancelled(Exception):
    """Raised at a stage boundary when the user asked to stop the job."""
