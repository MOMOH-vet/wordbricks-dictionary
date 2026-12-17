"""Simulated release times, metadata and Tk callbacks. No network or real installer."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
import subprocess
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

import desktop_releases as releases
import desktop_update
from developer import Desktop


CURRENT = "0.18.1"
NEW = "0.18.2"
START = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
NOW = START + timedelta(hours=1)


def metadata(**values):
    return dict(dict(tag_name="v"+NEW, prerelease=False, draft=False,
                     created_at="2026-01-01T12:15:00Z", published_at="2026-01-05T12:15:00Z",
                     assets=[dict(name=desktop_update.NAME, state="uploaded")]), **values)


class Publication(unittest.TestCase):
    def check(self, **kw):
        return releases.parse(metadata(**kw), CURRENT, 3600, NOW)

    def test_only_publication_during_session_can_auto_install(self):
        self.assertEqual(self.check(), releases.Notice(NEW, True))
        for value in ("2026-01-05T11:59:59Z", "2026-01-05T12:00:00Z",
                      "2026-01-05T14:01:00Z", None, "invalid"):
            self.assertEqual(self.check(published_at=value), releases.Notice(NEW, False))
        # A release missed by the first poll remains manual after later checks.
        later = NOW + timedelta(hours=12)
        self.assertFalse(releases.parse(metadata(), CURRENT, 12 * 3600, later).automatic)
        self.assertFalse(releases.parse(metadata(), CURRENT, 3600, None).automatic)

    def test_slow_pc_clock_and_cached_or_missing_server_date(self):
        server = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=2)
        with patch("urllib.request.build_opener") as build, patch.object(releases.time, "monotonic", return_value=600):
            response = build.return_value.open.return_value.__enter__.return_value
            response.headers = {"Date": format_datetime(server, usegmt=True)}
            def notice(age):
                published = (server - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")
                response.read.return_value = json.dumps(metadata(published_at=published)).encode()
                return releases.latest(CURRENT, 0)
            self.assertFalse(notice(660).automatic)
            self.assertFalse(notice(599).automatic)
            self.assertTrue(notice(120).automatic)
            response.headers["Age"] = "90"
            self.assertFalse(notice(120).automatic)
            response.headers.clear()
            self.assertFalse(notice(120).automatic)

    def test_stable_newer_and_complete_only(self):
        for values in (dict(tag_name="v"+CURRENT), dict(tag_name="v0.9.8"), dict(tag_name="v3.2"),
                       dict(tag_name="v1.0.1-rc2"), dict(tag_name=None), dict(prerelease=True),
                       dict(draft=True), dict(assets=[]), dict(assets=[None]),
                       dict(assets=[dict(name=desktop_update.NAME, state="open")])):
            with self.subTest(values=values):
                self.assertIsNone(self.check(**values))

    def test_reject_redirects_and_large_responses(self):
        with self.assertRaises(ValueError):
            releases.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org")
        with patch("urllib.request.build_opener") as build:
            response = build.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"x" * (releases.LIMIT+1)
            with self.assertRaises(ValueError):
                releases.latest(CURRENT, 0)
            response.read.assert_called_once_with(releases.LIMIT+1)


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.app = Mock(restart=False)
        self.app.auto_updates.get.return_value = True
        self.app.update_busy.return_value = False
        self.callbacks = {}
        self.tasks = []
        self.serial = 0

        def enqueue(delay, callback):
            self.serial += 1
            self.callbacks[self.serial] = (delay, callback)
            return self.serial

        self.app.root.after.side_effect = enqueue
        self.app.root.after_cancel.side_effect = self.callbacks.pop
        self.m = releases.Monitor(self.app, CURRENT, lambda root, work, done: self.tasks.append((work,done)))
        self.signed = (NEW, b"signed test fixture")
        self.latest = self.mock(releases, "latest", releases.Notice(NEW, True))
        self.prepare = self.mock(desktop_update, "prepare", self.signed)
        self.activate = self.mock(desktop_update, "activate", None)
        self.manual = Mock()

    def mock(self, obj, key, result):
        rule = patch.object(obj, key, return_value=result)
        self.addCleanup(rule.stop)
        return rule.start()

    def fire(self, timer, delay):
        actual, callback = self.callbacks.pop(timer)
        self.assertEqual(actual, delay)
        callback()

    def complete(self):
        work, done = self.tasks.pop(0)
        try:
            result = work()
        except Exception as error:
            done(None,error)
        else:
            done(result,None)

    def announce(self):
        self.m.start()
        self.fire(self.m.poll_id, 1500)
        self.complete()

    def test_fresh_install_and_opt_out_suppress_polling_but_not_manual_updates(self):
        self.app.auto_updates.get.return_value=False
        self.m.start()
        self.assertFalse(self.callbacks or self.tasks)
        self.app.auto_updates.get.return_value=True
        self.m.start()
        self.fire(self.m.poll_id,1500)
        self.app.auto_updates.get.return_value=False
        self.m.stop()
        self.complete()
        self.assertFalse(self.callbacks or self.tasks)
        self.m.request(self.manual)
        self.complete()
        self.activate.assert_called_once()

    def test_old_release_highlight_and_manual_click(self):
        self.latest.return_value = releases.Notice(NEW, False)
        self.announce()
        self.app.display_release.assert_called_once_with(self.latest.return_value)
        self.fire(self.m.poll_id, releases.CHECK_MS)
        self.complete()
        self.prepare.assert_not_called()
        self.assertIsNone(self.m.install_id)
        self.m.request(self.manual)
        self.complete()
        self.activate.assert_called_once_with(self.signed, CURRENT)
        self.assertTrue(self.app.restart)

    def test_new_release_visible_before_auto_install_and_waits_for_idle(self):
        self.announce()
        self.app.display_release.assert_called_once_with(releases.Notice(NEW, True))
        self.prepare.assert_not_called()
        self.fire(self.m.install_id, releases.NOTICE_MS)
        self.app.update_busy.return_value = True
        self.complete()
        self.activate.assert_not_called()
        self.app.update_busy.return_value = False
        self.fire(self.m.install_id, 1000)
        self.prepare.assert_called_once_with(CURRENT)
        self.activate.assert_called_once_with(self.signed, CURRENT)
        self.app.quit.assert_called_once()

    def test_manual_is_independent_of_metadata_and_takes_precedence(self):
        self.m.poll()
        self.m.request(self.manual)
        self.complete()
        self.app.display_release.assert_not_called()
        self.complete()
        self.activate.assert_called_once()
        self.assertIsNone(self.m.install_id)

    def test_join_automatic_probe_and_cancel(self):
        self.announce()
        self.fire(self.m.install_id, releases.NOTICE_MS)
        self.m.request(self.manual)
        self.assertEqual(len(self.tasks), 1)
        self.m.cancel()
        self.complete()
        self.activate.assert_not_called()
        self.manual.assert_not_called()
        self.fire(self.m.poll_id, releases.CHECK_MS)
        self.complete()
        self.assertIsNone(self.m.install_id)
        self.m.request(self.manual)
        self.complete()
        self.activate.assert_called_once()

    def test_paused_job_does_not_trap_manual_dialog(self):
        self.app.state = "paused"
        self.app.update_busy.return_value = True
        self.m.request(self.manual)
        self.complete()
        self.assertIn("на паузе", self.manual.call_args.args[0])
        self.assertTrue(self.manual.call_args.args[1])
        self.assertIsNone(self.m.install_id)
        self.activate.assert_not_called()

    def test_disable_or_cancel_during_wait(self):
        self.announce()
        self.fire(self.m.install_id, releases.NOTICE_MS)
        self.app.update_busy.return_value = True
        self.complete()
        self.m.cancel()
        self.assertIsNone(self.m.install_id)
        self.assertIsNone(self.m.pending)
        self.app.auto_updates.get.return_value = False
        self.fire(self.m.poll_id, releases.CHECK_MS)
        self.assertFalse(self.tasks)
        self.assertIsNone(self.m.install_id)
        self.m.stop()
        self.assertFalse(self.callbacks)
        self.activate.assert_not_called()

    def test_version_changed_between_requests(self):
        self.prepare.return_value = ("0.18.3", b"different release")
        self.announce()
        self.fire(self.m.install_id, releases.NOTICE_MS)
        self.complete()
        self.activate.assert_not_called()
        self.app.display_release.assert_called_with(releases.Notice("0.18.3", False))

    def test_network_failure_does_not_block_manual_check(self):
        self.latest.side_effect = URLError("offline")
        self.announce()
        self.assertEqual(self.callbacks[self.m.poll_id][0], releases.RETRY_MS)
        self.m.request(self.manual)
        self.complete()
        self.activate.assert_called_once()

    def test_local_difference_explained_without_restart_or_revealing_paths(self):
        self.prepare.side_effect = subprocess.CalledProcessError(42, ["private-path"])
        self.m.request(self.manual)
        self.complete()
        message, done = self.manual.call_args.args
        self.assertIn("отличаются от подписанного выпуска", message)
        self.assertNotIn("private-path", message)
        self.assertTrue(done)
        self.activate.assert_not_called()
        self.app.quit.assert_not_called()

    def test_failed_probe_and_failed_activation_never_restart(self):
        self.announce()
        self.fire(self.m.install_id, releases.NOTICE_MS)
        self.prepare.side_effect = ValueError("signature")
        self.complete()
        self.activate.assert_not_called()
        self.prepare.side_effect = None
        self.activate.side_effect = OSError("disk full")
        self.m.request(self.manual)
        self.complete()
        self.manual.assert_called_once()
        self.app.quit.assert_not_called()
        self.assertFalse(self.app.restart)

    def test_watch_dictionary_and_ai_state(self):
        a = self.app
        a.root.winfo_children.return_value = []
        a.native_dialog = a.week_busy = a.review_worker.running = False
        for state in ("loading", "running"):
            a.state = state
            self.assertTrue(Desktop.update_busy(a))
        a.state = "waiting"
        self.assertFalse(Desktop.update_busy(a))
        self.assertTrue(Desktop.ask(a, lambda: Desktop.update_busy(a)))
        self.assertFalse(a.native_dialog)
        a.week_busy = True
        self.assertTrue(Desktop.update_busy(a))
        a.week_busy = False
        a.review_worker.running = True
        self.assertTrue(Desktop.update_busy(a))
