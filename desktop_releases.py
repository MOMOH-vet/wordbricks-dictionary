"""Desktop release notifications. Only the trusted bootstrap installs code."""
from contextlib import contextmanager
from dataclasses import dataclass
from http_body import checked_body
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import urllib.request

import desktop_update
from install import plain, version

LATEST = "https://api.github.com/repos/MOMOH-vet/wordbricks-dictionary/releases/latest"
LIMIT = 256 * 1024
CHECK_MS = 6 * 60 * 60 * 1000
RETRY_MS = 15 * 60 * 1000
NOTICE_MS = 30_000


@contextmanager
def session_files(script, current):
    """Keep older installed launchers working after their temp directory expires."""
    original = script.resolve().parent
    if not original.name.startswith("wb-app-") or original == desktop_update.ENTRY.parent:
        yield
        return

    # The old launcher is not replaced by a desktop update. Re-verify the
    # same package before redirecting imports, including a rollback or probe.
    first = sys.path[0]
    if Path(first).resolve() != original:
        raise ValueError("Unexpected desktop import path")
    store = desktop_update.folder()
    plain(store)
    testing = "--probe-update" in sys.argv[1:]
    names = (desktop_update.PROBE,) if testing else (desktop_update.ACTIVE, desktop_update.PREVIOUS)
    for name in names:
        try:
            release, archive = desktop_update.package(desktop_update.read(store / name), fresh=testing)
        except (OSError, ValueError):
            continue
        if release == current:
            break
    else:
        raise ValueError("The running release is no longer installed")

    with tempfile.TemporaryDirectory(prefix="wb-session-", dir=store) as tmp:
        target = Path(tmp)
        desktop_update.unpack(release, archive, target)
        for file in target.rglob("*"):
            other = original / file.relative_to(target)
            plain(other)
            if file.is_dir():
                if not other.is_dir():
                    raise ValueError("Unexpected application directory")
            elif (not other.is_file() or file.stat().st_size != other.stat().st_size
                  or file.read_bytes() != other.read_bytes()):
                raise ValueError("Running application does not match the signed release")
        sys.path[0] = str(target)
        # Launchers from 0.23 import the HTTP reader before selecting the
        # desktop. Keep their bound updater functions, but let the application
        # load its own reader (including interrupted response handling).
        prior_reader = sys.modules.pop("http_body", None) if (target / "http_body.py").is_file() else None
        try:
            yield target
        finally:
            if prior_reader is not None:
                sys.modules["http_body"] = prior_reader
            if sys.path and sys.path[0] == str(target):
                sys.path[0] = first


@dataclass(frozen=True)
class Notice:
    release: str
    automatic: bool


def parse(info, current, elapsed, server_time):
    """A late first poll must not turn an older release into an automatic update."""
    if not isinstance(info, dict) or info.get("draft") is not False or info.get("prerelease") is not False:
        return None
    tag = info.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]{1,5}(\.[0-9]{1,5}){2}", tag):
        return None
    assets = info.get("assets")
    if version(tag[1:]) <= version(current) or not isinstance(assets, list) or not any(
            isinstance(a, dict) and a.get("name") == desktop_update.NAME and a.get("state") == "uploaded"
            for a in assets):
        return None
    # A signing timestamp can predate publication. Missing or ambiguous dates
    # can enable the button but must not authorize an unattended restart.
    try:
        published = datetime.strptime(info["published_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        # Compare two durations. The PC's clock may be fast or slow. Allow
        # for the one-second resolution of both timestamps on GitHub.
        age = (server_time - published).total_seconds()
        automatic = 0 <= age and age + 1 < elapsed
    except (KeyError, TypeError, ValueError):
        automatic = False
    return Notice(tag[1:], automatic)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected release metadata redirect")


def latest(current, started):
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))
    request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                                      "Cache-Control": "no-cache",
                                                      "User-Agent": "WordBricks-desktop"})
    elapsed = time.monotonic() - started
    with opener.open(request, timeout=12) as response:
        data = checked_body(response, LIMIT)
        if len(data) > LIMIT:
            raise ValueError("Oversized release metadata")
        try:
            now = parsedate_to_datetime(response.headers["Date"])
            if response.headers.get("Age", "0") != "0" or abs((now - datetime.now(timezone.utc)).total_seconds()) > 300:
                now = None
        except (KeyError, TypeError, ValueError, OverflowError):
            now = None
    return parse(json.loads(data), current, elapsed, now)


class Monitor:
    """One preparation at a time, even when a manual click joins an automatic check."""

    def __init__(self, app, current, background):
        self.app = app
        self.root = app.root
        self.current = current
        self.background = background
        self.started = time.monotonic()
        self.notice = self.pending = self.poll_id = self.install_id = None
        self.manual = None
        self.cancelled_release = None
        self.preparing = False
        self.generation = 0

    def stop(self):
        self.generation += 1
        for timer in (self.poll_id, self.install_id):
            if timer is not None:
                self.root.after_cancel(timer)
        self.poll_id = self.install_id = None

    def start(self):
        if self.poll_id is None and self.app.auto_updates.get():
            self.poll_id = self.root.after(1500, self.poll)

    def poll(self):
        self.poll_id = None
        if not self.app.auto_updates.get():
            return
        if self.preparing or self.manual or self.pending:
            self.poll_id = self.root.after(RETRY_MS, self.poll)
            return
        generation = self.generation

        def done(notice, error):
            if not self.app.auto_updates.get() or self.poll_id is not None:
                return
            self.poll_id = self.root.after(RETRY_MS if error else CHECK_MS, self.poll)
            if error or generation != self.generation:
                return
            if notice and notice.release == self.cancelled_release:
                notice = Notice(notice.release, False)
            self.notice = notice
            self.app.display_release(notice)
            if notice and notice.automatic and self.app.auto_updates.get():
                self.install_id = self.root.after(NOTICE_MS, self.auto_prepare)

        self.background(self.root, lambda: latest(self.current, self.started), done)

    def auto_prepare(self):
        self.install_id = None
        if self.manual or not self.notice or not self.notice.automatic or not self.app.auto_updates.get():
            return
        self.prepare()

    def request(self, manual):
        self.manual = manual
        self.generation += 1
        if self.install_id is not None:
            self.root.after_cancel(self.install_id)
            self.install_id = None
        if self.pending:
            self.install()
        elif not self.preparing:
            self.prepare()

    def cancel(self):
        self.manual = self.pending = None
        if self.install_id is not None:
            self.root.after_cancel(self.install_id)
            self.install_id = None
        # An already running probe has to finish. Its result can only be used
        # if the user explicitly requests installation again.
        if self.notice:
            self.cancelled_release = self.notice.release
            self.notice = Notice(self.notice.release, False)

    def prepare(self):
        self.preparing = True
        self.background(self.root, lambda: desktop_update.prepare(self.current), self.checked)

    def checked(self, prepared, error):
        self.preparing = False
        if isinstance(error, subprocess.CalledProcessError) and error.returncode == 42:
            self.finish("Файлы этой версии уже есть в папке SDK и отличаются от подписанного выпуска. "
                        "Обновление остановлено. Сохраните свои правки и используйте отдельную папку для выпуска.")
        elif error:
            self.finish("Не удалось получить выпуск. Проверьте сеть и доступ к папке программы."
                        if isinstance(error, (OSError, TimeoutError)) else "Выпуск не прошёл проверку.")
        elif prepared is None:
            self.notice = None
            self.app.display_release(None)
            self.finish("У вас последняя версия.")
        elif not self.manual and (not self.notice or prepared[0] != self.notice.release):
            # The latest release changed between metadata and signed download.
            if not self.notice:
                self.cancelled_release = prepared[0]
            self.notice = Notice(prepared[0], False)
            self.app.display_release(self.notice)
        else:
            self.pending = prepared
            self.install()

    def finish(self, message):
        self.pending = None
        if self.manual:
            self.manual(message, True)
            self.manual = None

    def install(self):
        self.install_id = None
        if not self.manual and not (self.notice and self.notice.automatic and self.app.auto_updates.get()):
            self.pending = None
            return
        if self.app.update_busy():
            if self.manual and self.app.state == "paused":
                self.finish("Задание на паузе. Закройте окно, продолжите задание и повторите обновление.")
                return
            if self.manual:
                self.manual("Ждём завершения текущего задания…", False)
            self.install_id = self.root.after(1000, self.install)
            return
        try:
            desktop_update.activate(self.pending, self.current)
        except (OSError, ValueError):
            self.finish("Не удалось сохранить обновление. Текущая версия продолжает работать.")
            return
        self.app.restart = True
        self.app.quit()
