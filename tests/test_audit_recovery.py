"""Interrupt public dictionary checks without a live service, profile or AI provider."""
import errno
from http.client import IncompleteRead
from pathlib import Path
import socket
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import developer as d
import diagnostics
from http_body import checked_body
import wordbricks


class AuditRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        cache = root / ".work"
        d.weekly.write_once(cache / "weekly" / "slot.json", d.weekly.CLOUD)
        self.timers = {}
        self.pending = []

        def after(ms, callback):
            token = object()
            self.timers[token] = ms, callback
            return token

        def background(root, task, done, **kwargs):
            self.pending.append((task, done))

        def replace(module, name, **kwargs):
            handle = patch.object(module, name, **kwargs)
            self.addCleanup(handle.stop)
            return handle.start()

        replace(d, "CACHE", new=cache)
        replace(d.instance, "home", return_value=root / "profile")
        replace(d.login_start, "configure")
        replace(d, "background", new=background)
        self.record = replace(d, "record")
        self.tick = replace(d.weekly, "tick", return_value=d.cloud.Status("idle", 180))
        self.pulse = replace(d.cloud, "pulse", return_value=True)
        self.fetch = Mock()
        replace(d, "next_audit", side_effect=lambda previous, **kw:
                wordbricks.next_audit(previous, fetch=self.fetch, **kw))
        app = self.app = d.Desktop.__new__(d.Desktop)
        app.root = SimpleNamespace(after=after, after_cancel=self.timers.pop)
        app.capacity = d.Capacity()
        app.capacity.ready.set()
        app.help_scope = "test"
        app.state, app.session = "waiting", 1
        app.timer = app.week_retry = app.load_timer = app.last_check = None
        app.review_worker = None
        app.week_busy = False
        app.watch_load, app.render, app.render_ai = Mock(), Mock(), Mock()
        app.turbo = Mock()
        app.turbo.get.return_value = False
        app.ai_help = Mock()
        app.saved = {"release": {"version": wordbricks.VERSION, "manifest": "a" * 64}}
        self.latest = wordbricks.encode(dict(schemaVersion=1, version=wordbricks.VERSION, manifestSha256="a"*64))

    def finish(self, index=0):
        task, done = self.pending.pop(index)
        try:
            result = task()
        except Exception as error:
            done(None, error)
        else:
            done(result, None)

    def fire(self, token, seconds):
        ms, callback = self.timers.pop(token)
        self.assertEqual(ms, seconds * 1000)
        callback()

    def test_outage_then_one_recovery_preserves_verified_release_and_resets_delay(self):
        app = self.app
        saved = app.saved
        self.fetch.side_effect = [URLError(socket.gaierror()), TimeoutError(), ConnectionResetError(),
                                  OSError(errno.ENETDOWN, "offline"), IncompleteRead(b""),
                                  URLError(ssl.SSLEOFError()), self.latest, TimeoutError()]
        app.poll_release()
        for seconds in (15, 30, 60, 120, 300, 300):
            self.finish()
            self.assertEqual(app.state, "retry")
            self.assertIs(app.saved, saved)
            self.assertIsNone(app.last_check)
            self.assertEqual(self.record.call_args.args[0], "audit")
            self.assertEqual(len(self.timers), 1)
            self.tick.assert_not_called()
            self.fire(app.timer, seconds)
        self.finish()
        self.assertEqual((app.state, app.audit_disconnects), ("waiting", 0))
        self.assertIsNotNone(app.last_check)
        app.check_now()  # The normal queue task is already running.
        self.assertEqual(len(self.pending), 1)
        self.finish()
        self.tick.assert_called_once()
        self.assertIsNone(self.tick.call_args.kwargs["review"])
        self.assertEqual(self.timers[app.week_retry][0], 180_000)
        self.fire(app.timer, 6 * 3600)
        self.finish()
        self.assertEqual(self.timers[app.timer][0], 15_000)
        self.assertTrue(all(call.args == (wordbricks.ORIGIN+"latest.json", 8192)
                            for call in self.fetch.call_args_list))

    def test_http_certificate_manifest_and_disk_failures_keep_normal_retry(self):
        app = self.app
        cases = [(HTTPError("private", status, "ignored", {}, None), "http") for status in (403, 429, 503)]
        cases.extend([(URLError(ssl.SSLCertVerificationError("private")), "tls"),
                      (PermissionError("private"), "access"), (b'{"schemaVersion":2}', "input")])
        self.fetch.side_effect = [TimeoutError(), *(value for value, _ in cases)]
        app.poll_release()
        self.finish()
        for _, code in cases:
            app.check_now()
            self.finish()
            error = self.record.call_args.args[1]
            report = diagnostics.record("audit", error, d.CACHE)
            self.assertEqual((report["stage"], report["code"]), ("audit", code))
            self.assertNotIn("private", str(report))
            self.assertEqual(app.audit_disconnects, 0)
            timer = app.timer
            self.assertEqual(self.timers[timer][0], 1_800_000)
            app.report_presence()
            self.finish()
            self.assertIs(app.timer, timer)
            self.assertFalse(self.pending)
            app.root.after_cancel(app.pulse_timer)
        self.tick.assert_not_called()

    def test_checks_never_pull_a_queue_deadline_forward_or_freeze_an_active_job(self):
        app = self.app
        self.fetch.side_effect = [TimeoutError(), self.latest, self.latest]
        app.resume("waiting")
        self.fire(app.timer, 6 * 3600)
        self.assertEqual(app.state, "waiting")
        self.assertTrue(app.week_busy)
        self.assertEqual(self.timers[app.timer][0], 15_000)
        self.assertEqual(len(self.pending), 1)
        self.finish()
        queued = app.week_retry
        self.fire(app.timer, 15)
        self.finish()
        app.check_now()
        self.finish()
        self.assertEqual(app.state, "waiting")
        self.assertIs(app.week_retry, queued)
        self.assertFalse(self.pending)
        self.tick.assert_called_once()
        app.check_now()
        self.fire(queued, 180)  # Due during a public check. Wait for it to succeed.
        self.assertFalse(app.week_busy)
        self.assertEqual(len(self.pending), 1)
        self.finish()
        self.assertEqual(len(self.pending), 1)
        self.finish()
        self.assertEqual(self.tick.call_count, 2)
        app.pause_job()
        self.assertFalse(self.timers)

    def test_lost_body_is_not_an_invalid_manifest_or_a_reason_to_resend_posts(self):
        app = self.app
        response = SimpleNamespace(headers={"Content-Length": str(len(self.latest))},
                                   read=lambda limit: self.latest[:-1])
        self.fetch.side_effect = lambda url, limit: checked_body(response, limit)
        app.poll_release()
        self.finish()
        self.assertIsInstance(self.record.call_args.args[1], ValueError)
        self.assertEqual(self.timers[app.timer][0], 15_000)
        self.assertIsNone(app.last_check)
        self.tick.assert_not_called()
        # An extra byte is a protocol violation, not a lost connection.
        response.read = lambda limit: self.latest + b" "
        self.fire(app.timer, 15)
        self.finish()
        self.assertEqual(self.timers[app.timer][0], 1_800_000)
        self.tick.assert_not_called()

    def test_acknowledged_presence_wakes_only_the_same_wait_and_honors_ai_backoff(self):
        app = self.app
        app.review_worker = SimpleNamespace(running=False, retry_at=1120)
        self.fetch.side_effect = [TimeoutError(), self.latest]
        app.poll_release()
        self.finish()
        timer = app.timer
        expired = self.timers[timer][1]
        self.pulse.side_effect = [False, ConnectionResetError(), True]
        for _ in range(3):
            app.report_presence()
            self.finish()
            app.root.after_cancel(app.pulse_timer)
        self.assertNotIn(timer, self.timers)
        expired()
        app.check_now()
        self.assertEqual(len(self.pending), 1)
        with patch.object(d, "time", SimpleNamespace(time=lambda: 1000)):
            self.finish()
        self.assertEqual(app.state, "waiting")
        self.assertEqual(self.timers[app.week_retry][0], 120_000)
        self.assertEqual(app.review_worker.retry_at, 1120)
        self.assertEqual(self.fetch.call_count, 2)
        self.tick.assert_not_called()

    def test_missing_bundled_catalog_is_distinct_from_a_transport_or_local_task_error(self):
        app = self.app
        self.tick.side_effect = [
            FileNotFoundError(errno.ENOENT, "private", str(d.weekly.SCHEDULE.with_name("discovery-v1.json"))),
            FileNotFoundError(errno.ENOENT, "private", "private-task.json"),
            URLError(socket.gaierror()),
            d.cloud.Status("done", 180),
        ]
        app.run_week()
        for issue, stage, seconds in (("missingCatalog", "catalog", 60),
                                      ("taskFailed", "contribute", 120), ("network", "contribute", 300)):
            self.finish()
            self.assertEqual(self.record.call_args.args[0], stage)
            self.assertEqual(app.queue_issue[0], issue)
            self.assertNotIn("private", app.week_status)
            self.assertEqual(app.audit_disconnects, 0)
            self.fire(app.week_retry, seconds)
        self.finish()
        self.assertIsNone(app.queue_issue)
        self.assertEqual(app.failures, 0)
        self.fetch.assert_not_called()

    def test_pause_late_heartbeat_manual_retry_and_stop(self):
        app = self.app
        self.fetch.side_effect = [TimeoutError(), TimeoutError(), TimeoutError(), self.latest]
        app.poll_release()
        app.pause_job()
        self.finish()  # A network error arrives after the pause.
        self.assertEqual((app.state, app.resume_state), ("paused", "retry"))
        self.assertFalse(self.timers)
        app.check_now()
        self.assertFalse(self.pending)
        app.pause_job()
        self.finish()
        app.report_presence()
        old = self.timers[app.timer][1]
        app.check_now()
        app.check_now()
        self.finish(1)
        current = app.timer
        self.finish()  # A success for the previous wait must not cancel the current one.
        old()
        self.assertIs(app.timer, current)
        self.assertFalse(self.pending)
        app.pause_job()
        self.assertNotIn(current, self.timers)
        app.pause_job()
        app.toggle_job()
        self.finish()
        self.assertEqual((app.state, app.audit_disconnects), ("off", 0))
        self.assertIsNone(app.timer)
        self.tick.assert_not_called()
        self.assertFalse(self.pending)
