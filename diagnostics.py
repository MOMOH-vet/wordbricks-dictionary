"""Local, bounded failure report. Never include exception messages or game data."""
import json
import platform
import sys
import urllib.error
import urllib.parse
from instance import data_folder

SDK = "0.26.0"
REPO = "MOMOH-vet/wordbricks-dictionary"
STAGES = ("startup", "check", "lookup", "build", "preview", "contribute", "review", "doctor", "verify")
REVIEW_CODES = ("agent-changed", "review-guard", "cli-exit", "cli-timeout", "cli-reply", "cli-local")
CODES = ("tk", "network", "access", "file", "input", "unexpected", *REVIEW_CODES)


class ReviewError(ValueError):
    """Only a fixed category may leave the reviewer, never a prompt or CLI output."""
    def __init__(self, code):
        self.code = code if code in REVIEW_CODES else "review-guard"
        super().__init__(self.code)


def record(stage, error, folder=None):
    folder = folder or data_folder()
    code = (error.code if stage == "review" and isinstance(error, ReviewError) else
            "tk" if stage == "startup" and type(error).__name__ in
            {"ImportError", "ModuleNotFoundError", "TclError"} else
            "network" if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)) else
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
