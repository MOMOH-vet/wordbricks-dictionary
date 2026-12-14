"""Local, bounded failure report. Never include exception messages or game data."""
import json
import platform
import sys
import urllib.error
import urllib.parse
from instance import data_folder

SDK = "0.11.0-preview.1"
REPO = "MOMOH-vet/wordbricks-dictionary"
STAGES = ("startup", "check", "lookup", "build", "preview", "contribute", "review", "doctor", "verify")
CODES = ("tk", "network", "access", "file", "input", "unexpected")


def record(stage, error, folder=None):
    folder = folder or data_folder()
    code = ("tk" if stage == "startup" and type(error).__name__ in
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
