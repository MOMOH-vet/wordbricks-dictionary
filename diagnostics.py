"""Local, bounded failure report. Never include exception messages or game data."""
import errno
from http.client import IncompleteRead
import json
import platform
import socket
import ssl
import sys
import urllib.error
import urllib.parse
from instance import data_folder

SDK = "0.30.0"
REPO = "MOMOH-vet/wordbricks-dictionary"
STAGES = ("startup", "check", "lookup", "build", "preview", "audit", "catalog", "contribute", "review", "doctor", "verify")
REPLY_CODES = ("cli-reply", "cli-format", "cli-count", "cli-length", "cli-text")
REVIEW_CODES = ("agent-changed", "review-guard", "cli-exit", "cli-timeout", "cli-local", *REPLY_CODES)
CODES = ("tk", "network", "http", "tls", "access", "file", "input", "unexpected", *REVIEW_CODES)


def connection_failure(error):
    """Only a lost transport merits an early reconnect. Never inspect error text."""
    if isinstance(error, urllib.error.HTTPError):
        return "http"  # Also a URLError. Includes denials and rate limits.
    if isinstance(error, urllib.error.URLError):
        error = error.reason
        if isinstance(error, str):
            return "network"
    if isinstance(error, ssl.SSLEOFError):
        return "network"
    if isinstance(error, ssl.SSLError):
        return "tls"
    if isinstance(error, ValueError) and isinstance(error.__cause__, IncompleteRead):
        return "network"
    if isinstance(error, (TimeoutError, ConnectionError, socket.gaierror, socket.herror, IncompleteRead)):
        return "network"
    if isinstance(error, OSError) and (
            error.errno in (errno.ENETDOWN, errno.ENETUNREACH, errno.ENETRESET, errno.EHOSTUNREACH)
            or getattr(error, "winerror", None) in (10050, 10051, 10052, 10064, 10065)):
        return "network"
    return None


class ReviewError(ValueError):
    """Only a fixed category may leave the reviewer, never a prompt or CLI output."""
    def __init__(self, code):
        self.code = code if code in REVIEW_CODES else "review-guard"
        super().__init__(self.code)


def record(stage, error, folder=None):
    folder = folder or data_folder()
    if stage == "review" and isinstance(error, ReviewError):
        code = error.code
    elif stage == "startup" and type(error).__name__ in {"ImportError", "ModuleNotFoundError", "TclError"}:
        code = "tk"
    else:
        code = connection_failure(error) or (
            "access" if isinstance(error, PermissionError) else
            "file" if isinstance(error, OSError) else
            "input" if isinstance(error, (ValueError, KeyError, TypeError)) else "unexpected")
    system = platform.system()
    report = {"sdk": SDK, "os": system if system in ("Linux", "Darwin", "Windows") else "other",
              "python": f"{sys.version_info.major}.{sys.version_info.minor}",
              "stage": stage if stage in STAGES else "startup", "code": code}
    try:
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "last-error.json").write_text(json.dumps(report), encoding="utf-8")
    except OSError:
        pass
    return report


def draft(report):
    # Only constructed in memory, never from a local log or untrusted project file.
    return f"https://github.com/{REPO}/issues/new?" + urllib.parse.urlencode(
        {"title": f"SDK failure {SDK} / {report['stage']} / {report['code']}",
         "body": json.dumps(report)})
