"""Exercise the same probe as the desktop, including the Windows wrapper in CI."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import launch


class FirstRun(unittest.TestCase):
    def test_refusal_does_not_load_application_or_create_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, HOME=tmp, LOCALAPPDATA=tmp, PYTHONUTF8="1", PYTHONPATH="")
            for name in ("launch.py", "wordbricks.py", "install.py", "first_run.py"):
                if Path(name).is_file():
                    (root/name).write_bytes(Path(name).read_bytes())
            for module in ("diagnostics","http_body","instance","developer","desktop_update"):
                (root/(module+".py")).write_text('raise RuntimeError("unexpected import")')
            for args in (["launch.py","doctor"],["install.py"],["wordbricks.py","doctor"],["launch.py"]):
                # The embedded runtime pins its own import path. Use the temporary
                # entrypoints and sentinel modules even in that configuration.
                run = "import sys,runpy;sys.path.insert(0,'.');sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')"
                completed = subprocess.run([sys.executable,"-B","-X","utf8","-c",run,*args],cwd=root,
                                           env=env,input="no\n",capture_output=True,encoding="utf-8",timeout=10)
                self.assertEqual(completed.returncode, 3, completed.stderr)
                self.assertIn("Ветка",completed.stdout)
                self.assertIn(launch.SDK,completed.stdout)
                self.assertIn("банковск",completed.stdout)
            self.assertFalse((root/".wordbricks").exists())
            self.assertFalse((root/"WordBricks").exists())

    def test_consent_is_versioned_and_an_unattended_launch_cannot_grant_it(self):
        import first_run, diagnostics
        self.assertEqual(first_run.RELEASE,diagnostics.SDK)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"profile"/"notice"
            with patch.object(first_run, "receipt", return_value=path), patch.object(first_run, "ask") as ask:
                self.assertFalse(first_run.accepted(unattended=True))
                ask.assert_not_called()
                ask.return_value=True
                self.assertTrue(first_run.accepted())
                self.assertTrue(first_run.accepted(unattended=True))
                ask.assert_called_once()
                path.write_bytes(b"0.22.0")
                self.assertFalse(first_run.accepted(unattended=True))


class HelpOnReopen(unittest.TestCase):
    def setUp(self):
        import developer
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "profile"
        self.cache = Path(temp.name) / "portable" / ".work"
        self.permission = self.home / "help.json"
        for patcher in (patch.object(developer.instance, "home", return_value=self.home),
                        patch.object(developer, "CACHE", self.cache)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.developer = developer
        registration = patch.object(developer.login_start,"configure")
        self.configure = registration.start()
        self.addCleanup(registration.stop)

    def open(self, *, login=False, only_help=False):
        # Exercise the real startup decision without starting a network worker or opening Tk.
        app = self.developer.Desktop.__new__(self.developer.Desktop)
        app.help_scope = None
        app.state = "off"
        app.session = 0
        app.render_ai = lambda: None
        app.only_help = only_help
        app.review_worker = None
        app.capacity = SimpleNamespace(turbo=False)
        app.ai_check = SimpleNamespace(cget=lambda key:"normal")
        def flag():
            obj = SimpleNamespace(value=False)
            obj.get = lambda: obj.value
            obj.set = lambda value: setattr(obj,"value",value)
            return obj
        app.turbo,app.ai_help = flag(),flag()
        app.render = lambda: None
        app.poll_release = lambda: setattr(app, "state", "loading")
        app.restore_help(at_login=login)
        return app

    def test_cloud_backoff_resumes_after_two_outages_and_cancels_on_pause(self):
        app=self.open()
        d=self.developer
        d.weekly.write_once(self.cache/"weekly"/"slot.json",d.weekly.CLOUD)
        timers=[]
        app.root=SimpleNamespace(after=lambda delay,fn:timers.append((delay,fn)) or fn,
                                 after_cancel=lambda fn:timers.pop())
        app.capacity=SimpleNamespace(stopped=False)
        app.week_busy=False
        app.timer=app.week_retry=None
        app.state="waiting"
        app.watch_load=lambda:None
        pending=iter([(None,OSError())]*5+[(d.cloud.Status("received",80),None)])
        with patch.object(d,"background",lambda root,task,done,**kw:done(*next(pending))),patch.object(d,"record"):
            app.run_week()
            for delay in (60,120,300,900,900):
                actual,fn=timers.pop()
                self.assertEqual(actual,delay*1000)
                fn()
            self.assertEqual(app.failures,0)
            self.assertEqual(timers[0][0],80000)
            app.pause_job()
            self.assertFalse(timers)

    def test_presence_only_during_active_help(self):
        app=self.open()
        d=self.developer
        app.root=SimpleNamespace(after=lambda *a:None)
        app.capacity=SimpleNamespace(stopped=False,busy=False)
        app.help_scope="scope"
        app.week_busy=False
        with patch.object(d,"background",lambda root,task,done,**kw:done(task(),None)),patch.object(d.cloud,"pulse") as send:
            for state in ("off","paused"):
                app.state=state
                app.report_presence()
            send.assert_not_called()
            app.state="waiting"
            app.report_presence()
            send.assert_called_once_with(self.cache/"weekly","scope","waiting")
            app.review_worker=SimpleNamespace(running=True)
            app.report_presence()
            self.assertEqual(send.call_args.args[-1],"reviewing")
            app.capacity.busy=True
            app.report_presence()
            self.assertEqual(send.call_args.args[-1],"load")

    def test_queue_timer_is_separate_from_release_check(self):
        app = self.open()
        folder = self.cache/"weekly"
        folder.mkdir(parents=True)
        (folder/"slot.json").write_bytes(b'"pool"')
        events = []
        app.root = SimpleNamespace(after=lambda delay,fn: events.append((delay,fn)) or fn,
                                   after_cancel=lambda fn: events.pop())
        app.state, app.capacity = "waiting", SimpleNamespace(stopped=False)
        app.watch_load = lambda: None
        app.week_busy, app.pool_idle = False, 0
        app.timer = app.week_retry = app.review_worker = app.next_check = None
        outcome = iter([self.developer.pool.Accepted("проверено"),self.developer.pool.IDLE,self.developer.pool.IDLE])
        with patch.object(self.developer, "background", lambda root, task, done, **kw: done(next(outcome),None)):
            app.run_week()
            for expected in [15,900]:
                delay, callback = events.pop()
                self.assertEqual(delay,expected*1000)
                callback()
            self.assertEqual(events[0][0],1800_000)
            app.pause_job()
            self.assertEqual(app.state,"paused")
            self.assertFalse(events)

    def test_effort_cycle_resumes_after_review_and_caps_last_wave(self):
        d=self.developer
        app=self.open()
        app.effort=100
        now=d.datetime.now()
        for batch in (10,20,20,20,20):
            self.assertEqual(app.collection_delay(d.cloud.Status("",900,batch),100,now),110)
        self.assertEqual(app.collection_delay(d.cloud.Status("",80),100,now),80)
        self.assertEqual(app.cycle_done,90)
        self.assertEqual(app.collection_delay(d.cloud.Status("",900,10),100,now+d.timedelta(seconds=440)),900)
        self.assertEqual(app.cycle_done,0)
        app.effort=1
        app.collection_delay(d.cloud.Status("",900,20),100,now)
        self.assertEqual(app.cycle_done,0)

    def test_only_explicit_opt_in_resumes(self):
        app = self.open()
        self.assertEqual(app.state, "off")
        self.configure.assert_not_called()
        app.help_scope = self.developer.weekly.resume_scope(self.cache/"weekly")
        app.state = "waiting"
        app.save_help(register=True)
        self.configure.assert_called_once_with(True,False)
        self.assertEqual(self.open().state, "loading")
        app.state = "paused"
        app.save_help()
        restarted = self.open()
        self.assertEqual(restarted.state, "paused")
        restarted.pause_job()
        self.assertEqual(restarted.state, "loading")
        restarted.state = "off"
        restarted.save_help()
        self.assertEqual(self.open().state, "off")
        restarted.save_help(register=True)
        self.configure.assert_called_with(False,False)
        self.assertFalse(self.permission.exists())

    def test_local_pending_removal_retains_receipts_budget_and_unrelated_files(self):
        d=self.developer
        base=self.cache/"weekly"
        device=d.cloud.device()
        from wordbricks import sha
        profile=sha(device.encode())[:16]
        where=base/"cloud"/"b001"/profile
        pending=[where/"collection.pending",where/"reviews"/("b"*32+".pending.json"),
                 base/"expressions"/"x001"/profile/"reviews"/"group.pending",
                 base/"outbox"/"2026-12-14"/("0"*64)/("c"*32+".pending.json")]
        unrelated=[where/"receipts"/"p0.json",where/"notes.pending.json",
                   base/"cloud"/"b001"/("f"*16)/"collection.pending",
                   self.home/"review-budget.json",self.cache/"project.json"]
        for path in pending+unrelated:
            d.save_result(path,b"{}")
        listing=d.participation.pending(base)
        self.assertEqual(len(listing),4)
        with self.assertRaises(ValueError):
            d.participation.forget_device(base)
        pending[0].write_bytes(b"new")
        with self.assertRaises(ValueError):
            d.participation.discard(base,listing)
        self.assertTrue(all(path.exists() for path in pending))
        d.participation.discard(base,d.participation.pending(base))
        self.assertTrue(all(not path.exists() for path in pending))
        d.participation.forget_device(base)
        self.assertFalse((self.home/"contributor.json").exists())
        self.assertEqual(d.participation.pending(base),())
        self.assertFalse((self.home/"contributor.json").exists())
        self.assertTrue(all(path.read_bytes()==b"{}" for path in unrelated))

    def test_pending_discard_refuses_symlink(self):
        d=self.developer
        from wordbricks import sha
        profile=sha(d.cloud.device().encode())[:16]
        base=self.cache/"weekly"
        page=base/"cloud"/"b001"
        page.mkdir(parents=True)
        item=self.home/"collection.pending"
        item.write_bytes(b"{}")
        try:
            (page/profile).symlink_to(self.home,target_is_directory=True)
        except OSError:
            self.skipTest("Cannot make symlinks")
        with self.assertRaises(ValueError):
            d.participation.pending(base)
        self.assertEqual(item.read_bytes(),b"{}")

    def test_one_time_help_and_registration_revocation(self):
        app=self.open()
        app.watch_load=app.stop_load=app.cancel_timer=lambda:None
        app.session=0
        app.toggle_job()
        self.assertEqual(app.state,"loading")
        self.configure.assert_not_called()
        self.assertFalse(self.permission.exists())
        self.assertEqual(self.open().state,"off")
        app.save_help(register=True)
        self.assertTrue(self.open(login=True).login_enabled)
        app.save_help(register=False)
        self.assertEqual(app.state,"loading")
        self.configure.assert_called_with(False,False)
        self.assertFalse(self.permission.exists())
        self.assertEqual(self.open().state,"off")
        self.assertEqual(self.open(login=True).state,"off")

    def test_registration_failure_never_grants_resume(self):
        app=self.open()
        app.help_scope=self.developer.weekly.resume_scope(self.cache/"weekly")
        app.state="waiting"
        self.configure.side_effect=OSError()
        app.save_help(register=True)
        self.assertFalse(app.login_enabled)
        self.assertTrue(app.login_warning)
        self.assertEqual(self.open().state,"off")

    def test_reopen_never_resumes_ai_even_with_legacy_stamp(self):
        d=self.developer
        folder=self.cache/"weekly"
        d.weekly.write_once(folder/"slot.json",d.weekly.CLOUD)
        app=self.open()
        app.help_scope=d.weekly.resume_scope(folder)
        app.state="waiting"
        app.effort=100
        app.turbo.set(True)
        agent=d.reviewer.Agent("Codex",self.home/"local-program")
        agent.binary.write_bytes(b"fixture")
        app.review_worker=d.reviewer.Reviewer(agent)
        app.save_help(register=True)
        self.assertIsNone(d.weekly.read(self.permission)["ai"])
        saved=d.weekly.read(self.permission)
        from wordbricks import sha
        old=sha(d.encode([agent.command(),[x.hex() for x in app.review_worker.identity],
                            agent.name,app.help_scope,True]))
        saved["ai"]=dict(name="Codex",stamp=old)
        d.save_result(self.permission,d.encode(saved))
        with patch.object(d.reviewer,"installed",side_effect=AssertionError("No CLI discovery before consent")):
            self.assertEqual(self.open(login=True,only_help=True).state,"off")
            restored=self.open(login=True)
            self.assertEqual(restored.state,"loading")
            self.assertTrue(restored.capacity.turbo)
            self.assertFalse(restored.ai_help.get())
            self.assertEqual(restored.effort,100)
            self.assertIsNone(d.weekly.read(self.permission)["ai"])
            self.assertIsNone(self.open().review_worker)
            self.assertIn("заново",restored.ai_hint)

    def update_from(self, mode):
        d = self.developer
        env = patch.dict(os.environ, {d.AI_REMINDER: ""})
        env.start()
        self.addCleanup(env.stop)
        folder = self.cache / "weekly"
        d.weekly.write_once(folder / "slot.json", d.weekly.CLOUD)
        app = self.open()
        app.root = SimpleNamespace(state=lambda: mode)
        app.state = "paused"
        app.help_scope = d.weekly.resume_scope(folder)
        agent = d.reviewer.Agent("Codex", self.home / "local-program")
        agent.binary.write_bytes(b"fixture")
        app.review_worker = d.reviewer.Reviewer(agent)
        app.ai_help.set(True)
        app.turbo.set(True)
        app.save_help(register=True)
        app.updates = SimpleNamespace(pending=(d.SDK, b"fixture"))
        app.restart = True
        return app, agent

    def test_update_reminder_is_ephemeral_and_only_for_a_live_choice(self):
        d = self.developer
        app, agent = self.update_from("iconic")
        for target, key, value in [(app, "restart", False), (app, "only_help", True),
                                   (app.updates, "pending", None), (app.ai_help, "value", False),
                                   (app.review_worker, "failed", True), (app.review_worker, "cancelled", True),
                                   (app.review_worker, "agent_changed", True), (app, "review_worker", None)]:
            with patch.object(target, key, value):
                app.pass_reminder()
                self.assertIsNone(d.take_reminder(False))
        app.pass_reminder()
        hint = os.environ[d.AI_REMINDER]
        self.assertNotIn(str(agent.binary), hint)
        self.assertEqual(d.take_reminder(False)[:2], ("hidden", agent.name))
        self.assertNotIn(d.AI_REMINDER, os.environ)
        self.assertIsNone(d.take_reminder(False))
        app.pass_reminder()
        self.assertIsNone(d.take_reminder(True))
        app.pass_reminder()
        with patch.object(sys, "argv", ["launch.py", "--recovered"]):
            self.assertIsNone(d.take_reminder(False))
        for raw in (hint.replace(d.SDK, "0.0.1"), hint.replace("Codex", "unexpected"),
                    hint + "|extra", "x"*5000, hint[:-1]):
            os.environ[d.AI_REMINDER] = raw
            self.assertIsNone(d.take_reminder(False))

    def test_update_asks_once_and_keeps_pause_quota_and_explicit_consent(self):
        d = self.developer
        app, agent = self.update_from("normal")
        before = self.permission.read_bytes()
        for accept in (False, True):
            app.pass_reminder()
            restored = self.open(login=True)
            restored.root = app.root
            restored.ai_reminder = d.take_reminder(False)
            self.assertEqual(restored.ai_reminder[0], "open")
            self.assertIsNone(restored.review_worker)
            with patch.object(d.reviewer, "installed", return_value=agent), \
                 patch.object(d.reviewer, "_request_answers", side_effect=AssertionError("No paid call")), \
                 patch.object(restored, "ask", return_value=accept) as ask:
                restored.remind_ai()
                restored.remind_ai()
            ask.assert_called_once()
            self.assertIn("Продолжить проверку с Codex", ask.call_args.args[2])
            self.assertIn(d.SDK, ask.call_args.args[2])
            self.assertEqual(ask.call_args.kwargs["default"], "cancel")
            self.assertEqual(restored.ai_help.get(), accept)
            self.assertEqual(bool(restored.review_worker), accept)
            self.assertEqual(restored.state, "paused")
            self.assertTrue(restored.turbo.get())
            self.assertEqual(self.permission.read_bytes(), before)
            self.assertFalse((self.home / "review-budget.json").exists())

    def test_update_refuses_changed_agent_or_profile_even_during_prompt(self):
        d = self.developer
        app, agent = self.update_from("normal")
        for scenario in ("missing", "changed", "scope", "during"):
            agent.binary.write_bytes(b"fixture")
            app.pass_reminder()
            restored = self.open(login=True)
            restored.root = app.root
            restored.ai_reminder = d.take_reminder(False)
            if scenario == "changed":
                agent.binary.write_bytes(b"changed")
            def approve(*args, **kwargs):
                agent.binary.write_bytes(b"replaced")
                return True
            with patch.object(d.reviewer, "installed", return_value=agent,
                              side_effect=ValueError if scenario == "missing" else None), \
                 patch.object(d.weekly, "resume_scope",
                              return_value="new" if scenario == "scope" else app.help_scope), \
                 patch.object(restored, "ask", side_effect=approve) as ask:
                restored.remind_ai()
            self.assertEqual(ask.call_count, int(scenario == "during"))
            self.assertFalse(restored.ai_help.get())
            self.assertIsNone(restored.review_worker)
            self.assertTrue(restored.ai_hint)

    def test_review_recovery_preserves_consent_and_never_repeats_paid_work(self):
        import cloud_stream
        d = self.developer
        folder = self.cache/"weekly"
        d.weekly.write_once(folder/"slot.json", d.weekly.CLOUD)
        agent = d.reviewer.Agent("Codex", self.home/"test-cli")
        self.home.mkdir(exist_ok=True)
        agent.binary.write_bytes(b"trusted")
        q = cloud_stream.Page("b001")
        timers = []
        clock = SimpleNamespace(now=1000)
        clock.time = lambda: clock.now

        def open_app():
            app = self.open(login=True)
            app.state, app.week_busy, app.week_retry, app.timer = "waiting", False, None, None
            app.root = SimpleNamespace(after=lambda ms, fn: timers.append((ms, fn)) or fn,
                                       after_cancel=lambda fn: timers.pop())
            app.watch_load = app.render_ai = lambda: None
            app.capacity = SimpleNamespace(stopped=False, checkpoint=lambda: None)
            return app

        def background(root, task, done, **kwargs):
            try:
                message = task()
            except Exception as error:
                done(None, error)
            else:
                done(message, None)

        def tick(*args, review, **kwargs):
            try:
                review.review_group(d.weekly.monday().isoformat(), q.plan, [q.packets[packet]["tasks"]])
            except d.reviewer.RepeatReview:
                return "skipped"
            return "ok"

        timeout = subprocess.TimeoutExpired(["fixture"], 180)
        with (patch.object(d, "background", background), patch.object(d, "time", clock),
              patch.object(d, "record") as report, patch.object(d.weekly, "tick", tick),
              patch.object(d.reviewer, "installed", return_value=agent),
              patch.object(d.reviewer, "_request_answers", side_effect=[timeout, [None]*4, timeout, timeout]) as model,
              patch("subprocess.run") as cli):
            app = open_app()
            app.help_scope = d.weekly.resume_scope(folder)
            app.review_worker = d.reviewer.Reviewer(agent)
            app.ai_help.set(True)
            app.save_help(register=True)
            packet = "p0"
            app.run_week()
            self.assertTrue(app.ai_help.get())
            self.assertEqual(report.call_args.args[1].code, "cli-timeout")
            self.assertEqual(app.review_worker.retry_at, 1120)
            self.assertEqual(len(timers), 1)
            app.pause_job()
            self.assertFalse(timers)
            self.assertEqual(self.open(login=True).state, "paused")
            app.pause_job()
            app.cancel_week()
            self.assertIsNone(open_app().review_worker)
            app.state = "waiting"
            app.run_week()
            self.assertEqual(model.call_count, 1)
            clock.now = 1120
            timers.pop()[1]()
            self.assertEqual(model.call_count, 1)  # Same positions, no second charge.
            self.assertEqual(app.review_worker.retry_at, 1120)
            packet = "p1"
            app.run_week()
            self.assertEqual(model.call_count, 2)
            self.assertEqual(app.review_worker.retry_at, 0)
            packet = "p2"
            app.run_week()
            self.assertTrue(app.ai_help.get())
            clock.now += 120
            packet = "p3"
            timers.pop()[1]()
            self.assertFalse(app.ai_help.get())
            self.assertIsNone(self.open(login=True).review_worker)
            self.assertEqual(model.call_count, 4)
            cli.assert_not_called()

    def test_review_refusal_and_pause_during_cli_failure(self):
        import cloud_stream
        d = self.developer
        folder = self.cache/"weekly"
        d.weekly.write_once(folder/"slot.json",d.weekly.CLOUD)
        app = self.open()
        app.help_scope = d.weekly.resume_scope(folder)
        app.state, app.effort = "waiting", 0
        app.turbo.set(True)
        agent = d.reviewer.Agent("Codex",self.home/"trusted")
        agent.binary.write_bytes(b"trusted")
        app.review_worker = d.reviewer.Reviewer(agent)
        app.save_help(register=True)
        q = cloud_stream.Page("b001")
        offers = [dict(packet="p0",lease="1"*32,assignment=q.spec[0])]
        calls = []
        def queue(msg, installation):
            calls.append(msg["op"])
            if msg["op"] == "route":
                return dict(page=q.week)
            if msg["op"] == "claim_group":
                return dict(offers=offers)
            self.fail("Unexpected submission")
        def background(root, task, done, **kwargs):
            try:
                value = task()
            except Exception as error:
                done(None,error)
            else:
                done(value,None)
        with patch.object(d.weekly,"monday",side_effect=lambda day=None: day or d.weekly.START), \
                patch.object(d.reviewer,"installed",return_value=agent), \
                patch.object(d.reviewer,"_request_answers",return_value=[None]*4) as translate, \
                patch.object(d.cloud,"post",side_effect=queue), patch.object(d,"background",background), \
                patch.object(d,"record"), patch("subprocess.run") as cli:
            app = self.open(login=True)
            self.assertEqual(app.effort,0)
            self.assertIsNone(app.review_worker)
            app.review_worker=d.reviewer.Reviewer(agent)
            app.ai_help.set(True)
            app.root = SimpleNamespace(after=lambda *args: None)
            app.render_ai = app.watch_load = lambda: None
            app.state, app.week_busy, app.week_retry, app.timer = "waiting", False, None, None
            app.capacity = SimpleNamespace(stopped=False,turbo=True,checkpoint=lambda:None,auto_effort=10)
            # Previous process spent one attempt, then crashed before persisting the response.
            app.review_worker(dict(week=d.weekly.monday().isoformat(),plan=q.plan,
                                   tasks=q.packets["p0"]["tasks"]),None)
            app.run_week()
            translate.assert_called_once()
            self.assertEqual(calls,["route","claim_group"])
            self.assertTrue(app.ai_help.get())
            self.assertFalse(app.review_worker.failed)
            self.assertIn("повтор",app.week_status.lower())
            app.pause_job()
            paused = self.open(login=True)
            self.assertEqual(paused.state,"paused")
            self.assertTrue(paused.capacity.turbo)
            self.assertIsNone(paused.review_worker)
            self.assertEqual(paused.effort,0)
            paused.pause_job()
            self.assertFalse(self.open().ai_help.get())

            # A real failure during a pause must not restore a failed CLI on restart.
            app.state = "waiting"
            q = cloud_stream.Page("b002")
            offers[0] = dict(packet="p1",lease="2"*32,assignment=q.spec[1])
            def fail(*args, profile):
                self.assertEqual(profile, d.reviewer.execution_profile())
                app.pause_job()
                raise TimeoutError()
            translate.side_effect = fail
            app.run_week()
            self.assertEqual(translate.call_count,2)
            self.assertEqual(app.state,"paused")
            self.assertFalse(app.ai_help.get())
            restored = self.open(login=True)
            self.assertEqual(restored.state,"paused")
            self.assertIsNone(restored.review_worker)
            self.assertTrue(restored.turbo.get())
            self.assertEqual(restored.effort,0)
            cli.assert_not_called()

    def test_no_silent_login_upgrade_or_turbo_grant(self):
        d=self.developer
        folder=self.cache/"weekly"
        d.weekly.write_once(folder/"slot.json",d.weekly.CLOUD)
        scope=d.weekly.resume_scope(folder)
        d.weekly.write_once(self.permission,dict(mode="on",scope=scope))
        self.assertEqual(self.open(login=True).state,"off")
        active=self.open()
        self.assertEqual(active.state,"loading")
        self.configure.assert_not_called()
        active.state = "off"
        active.save_help()
        self.assertFalse(self.permission.exists())
        active.state = "loading"
        agent=d.reviewer.Agent("Codex",self.home/"local-program")
        agent.binary.write_bytes(b"fixture")
        active.review_worker=d.reviewer.Reviewer(agent)
        active.save_help(register=True)
        saved=d.weekly.read(self.permission)
        del saved["effort"]
        d.save_result(self.permission,d.encode(saved))
        with patch.object(d.reviewer,"installed",return_value=agent):
            old=self.open(login=True)
            self.assertIsNone(old.review_worker)
            self.assertEqual(old.effort,1)
        for invalid in (False,True,-1,101,"2",2.0):
            d.save_result(self.permission,d.encode(dict(saved,effort=invalid)))
            self.assertEqual(self.open(login=True).state,"off")
        saved["turbo"]=True
        d.save_result(self.permission,d.encode(saved))
        with patch.object(d.reviewer,"installed",return_value=agent):
            self.assertIsNone(self.open(login=True).review_worker)

    def test_changed_profile_exchange_or_role_cannot_inherit_consent(self):
        app = self.open()
        weekly = self.cache / "weekly"
        weekly.mkdir(parents=True)
        slot = weekly / "slot.json"
        slot.write_bytes(b'"1"')
        app.help_scope = self.developer.weekly.resume_scope(weekly)
        app.state = "running"
        app.save_help(register=True)
        self.assertEqual(self.open().state, "loading")
        with patch.object(self.developer, "CACHE", self.cache.parent / "elsewhere"):
            self.assertEqual(self.open().state, "off")
        slot.write_bytes(b'"2"')
        self.assertEqual(self.open().state, "off")
        slot.write_bytes(b'"1"')
        (weekly / "exchange.json").write_bytes(b'"shared"')
        self.assertEqual(self.open().state, "off")
        self.permission.write_bytes(b'{"mode":"on"')
        self.assertEqual(self.open().state, "off")


@unittest.skipUnless(sys.platform == "darwin", "macOS launchd process lifetime")
class MacUpdate(unittest.TestCase):
    def test_finder_shortcut_waits_for_a_distinct_python_process(self):
        import tkinter as tk
        from tools import mac_app
        with tempfile.TemporaryDirectory(prefix="Проверка 'SDK' ") as tmp:
            root = Path(tmp).resolve()
            (root / "brand").mkdir()
            (root / "brand/sdk.png").write_bytes(Path("brand/sdk.png").read_bytes())
            (root / "launch.py").write_text(
                "import os, sys\n"
                "print(os.getpid(), os.getppid(), sys.flags.ignore_environment, "
                "sys.flags.no_user_site, *sys.argv[1:])\n"
                "sys.exit(3)\n")
            with patch.object(mac_app, "__file__", str(root / "tools/mac_app.py")), \
                    patch.object(tk, "TkVersion", 9), patch("builtins.print"):
                mac_app.create()
            entry = root / "WordBricks SDK.app/Contents/MacOS/WordBricks"
            with subprocess.Popen([str(entry)], stdout=subprocess.PIPE, text=True) as launcher:
                out, _ = launcher.communicate(timeout=10)
                self.assertEqual(launcher.returncode, 3)
                pid, parent, *flags = out.split()
                self.assertNotEqual(int(pid), launcher.pid)
                self.assertEqual(int(parent), launcher.pid)
                self.assertEqual(flags, ["1", "1", "--finder"])

    def test_old_finder_handoff_releases_lock_and_only_runs_once(self):
        import developer
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(developer.instance, "home", return_value=Path(tmp)), \
                patch.dict(os.environ, XPC_SERVICE_NAME="application.uz.vetka.wordbricks.sdk.123"), \
                patch.object(developer, "run") as window, patch.object(subprocess, "Popen") as spawn:
            def check_unlocked(*args, **kwargs):
                with developer.instance.exclusive(Path(tmp)/"desktop.lock") as acquired:
                    self.assertTrue(acquired)
            spawn.side_effect = check_unlocked
            for flags in ([], ["--finder"]):
                spawn.reset_mock()
                window.reset_mock()
                with patch.object(sys, "argv", ["launch.py", *flags]):
                    developer.main()
                window.assert_not_called()
                command = developer.desktop_update.command(*flags, "--mac-ui")
                spawn.assert_called_once_with(command, start_new_session=True)
                with patch.object(sys, "argv", command):
                    developer.main()
                window.assert_called_once()
                self.assertEqual(spawn.call_count, 1)
            with developer.instance.exclusive(Path(tmp)/"desktop.lock"):
                developer.main()
            self.assertTrue((Path(tmp)/"show").is_file())
            self.assertEqual(spawn.call_count, 1)

    def test_mac_login_reuses_parent_and_passes_reminder_only_once(self):
        # No GUI or launchd registration. Each child executes the actual
        # handoff protocol and finishes before the next one can start.
        script = """
import os, sys
from pathlib import Path
import developer, mac_tray
log = Path.home() / 'launches'
assert not mac_tray.needs_fresh_process()
assert mac_tray._PARENT not in os.environ
step = len(log.read_text().splitlines()) if log.is_file() else 0
assert step < 3
hint = os.environ.pop(developer.AI_REMINDER, None)
assert hint == ('one-use-test' if step == 1 else None)
with log.open('a') as output:
    print(os.getpid(), os.getppid(), *sys.argv[1:], file=output)
if step < 2:
    assert mac_tray.request_restart(['--at-login', '--after-update'] if step == 0 else [],
                                    'one-use-test' if step == 0 else None)
"""
        import developer, mac_tray
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp), \
                patch.object(mac_tray, "_hide_parent") as hide_parent, \
                patch.object(sys, "argv", ["launch.py", "--at-login", "--after-update"]):
            os.environ.pop(developer.AI_REMINDER, None)
            mac_tray.start_fresh(lambda *args: [sys.executable, "-E", "-s", "-B", "-c", script, *args],
                                 developer.AI_REMINDER)
            hide_parent.assert_called_once_with()
            rows = [line.split() for line in (Path(tmp) / "launches").read_text().splitlines()]
            self.assertEqual([row[1] for row in rows], [str(os.getpid())] * 3)
            self.assertEqual(len({row[0] for row in rows}), 3)
            self.assertEqual([row[2:] for row in rows], [["--at-login", "--after-update"]] * 2 + [[]])

    def check_restart(self, scenario, flags=()):
        # launchd kills children left in a login item's group when the leader
        # exits. Observe the actual replacement interpreter, not a Popen mock.
        script = """
import os, sys, tempfile, subprocess
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import developer, launch, desktop_update as update
folder, scenario = Path(sys.argv[1]), sys.argv[2]
os.chdir(folder)
update.ENTRY = folder / 'launch.py'
sys.argv = [str(update.ENTRY), *sys.argv[3:]]
print(os.getpid(), flush=True)

@contextmanager
def selected(*args):
    with tempfile.TemporaryDirectory(dir=folder, prefix='wb-app-') as stage:
        yield Path(stage)

update.selected = selected
update.rollback = lambda failed: scenario == 'rollback'
if scenario == 'rollback':
    launch.main = lambda **kwargs: 1
else:
    class Window(developer.Desktop):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.root.after(30, self.quit)
            self.restart = scenario != 'quit'
            if scenario == 'ai':
                self.updates.pending = ('1.2.3', b'fixture')
                self.help_scope = 'test-scope'
                self.ai_help.set(True)
                self.review_worker = developer.reviewer.Reviewer(
                    developer.reviewer.Agent('Codex', update.ENTRY))
        def restore_help(self, **kwargs):
            self.login_enabled = scenario != 'disabled'
            return True
    developer.Desktop = Window

if scenario.startswith('legacy'):
    # .wbu replaces developer.py but older bootstraps keep their boolean
    # launch contract and do not have the deferred restart facility.
    vars(update).pop('Relaunch', None)
    if scenario == 'legacy-unavailable':
        update.command = lambda *args: [str(folder/'missing-python')]
    with selected():
        if developer.main(at_login=True, only_help=True):
            subprocess.Popen(update.command('--contribute-only'))
else:
    sys.exit(launch.desktop())
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / ".wordbricks").mkdir()
            (root / "launch.py").write_text("""
from pathlib import Path
import fcntl, os, sys
assert Path.cwd() == Path(__file__).parent
assert not list(Path.cwd().glob('wb-app-*'))
with open('.wordbricks/desktop.lock', 'a+b') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
if os.environ.pop('WB_TEST_AI', ''):
    value = os.environ.pop('WORDBRICKS_UPDATE_AI_REMINDER')
    assert value.startswith('1.2.3|open|Codex|') and str(Path.cwd()) not in value
print('restarted', os.getpid(), *sys.argv[1:])
""")
            env = dict(os.environ, HOME=str(root), PYTHONPATH="", WB_TEST_AI="yes" if scenario=="ai" else "")
            run = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", script,
                                  str(root), scenario, *flags], env=env,
                                 capture_output=True, text=True, timeout=20)
            self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
            pid, *after = run.stdout.splitlines()
            if scenario in ("quit", "legacy-unavailable"):
                self.assertEqual(after, [])
                if scenario == "legacy-unavailable":
                    self.assertNotIn(str(root), run.stderr)
                    report = root / ".work/last-error.json"
                    self.assertTrue(report.is_file(), run.stderr)
                    self.assertIn('"startup"', report.read_text())
                    self.assertNotIn(str(root), report.read_text())
                return
            self.assertEqual(len(after), 1, run.stderr)
            name, replacement, *args = after[0].split()
            self.assertEqual((name, replacement), ("restarted", pid))
            return args

    def test_mac_update_passes_only_a_reminder_to_replacement(self):
        self.assertEqual(self.check_restart("ai"), [])

    def test_mac_update_retains_login_process_and_help_only(self):
        self.assertEqual(self.check_restart("update", ["--at-login", "--contribute-only"]),
                         ["--at-login", "--after-update", "--contribute-only"])

    def test_mac_signed_app_can_restart_with_an_older_bootstrap(self):
        self.assertEqual(self.check_restart("legacy"), ["--at-login", "--after-update", "--contribute-only"])

    def test_missing_interpreter_records_a_local_error_without_a_retry(self):
        self.check_restart("legacy-unavailable")

    def test_mac_disabling_login_does_not_lose_the_updated_window(self):
        self.assertEqual(self.check_restart("disabled", ["--at-login"]), [])

    def test_mac_failed_launch_recovers_once_in_the_same_process(self):
        self.assertEqual(self.check_restart("rollback", ["--at-login"]), ["--recovered", "--at-login"])

    def test_mac_quit_stays_quit(self):
        self.check_restart("quit")

    def test_changed_help_scope_only_keeps_the_desktop_on_update(self):
        # A release can change the dictionary digest. A stale help grant must
        # never start jobs or a login session, or kill an existing desktop.
        script = """
import os, sys, json
import developer
from pathlib import Path
os.chdir(Path.home())
profile = developer.instance.home()
profile.mkdir(exist_ok=True)
grant = dict(mode='on', scope='old', login=True, onlyHelp=False, turbo=True, ai=None)
(profile/'help.json').write_text(json.dumps(grant))
def ready(app):
    print(app.state, app.ai_help.get(), app.tray or app.root.state() == 'normal')
    app.quit()
developer.main(ready, at_login=True)
"""
        with tempfile.TemporaryDirectory() as tmp:
            for args, expected in (([], ""), (["--after-update"], "off False True")):
                with self.subTest(args=args):
                    run = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", script, "--at-login", *args],
                                         env=dict(os.environ, HOME=tmp), capture_output=True, text=True, timeout=15)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(run.stdout.strip(), expected)


class Launcher(unittest.TestCase):
    def test_standalone_contribution_entrypoints(self):
        import xml.etree.ElementTree as ET
        sandbox = ET.parse("WordBricks.wsb").getroot()
        self.assertEqual(sandbox.tag,"Configuration")
        self.assertEqual({e.tag:e.text for e in sandbox},dict(
            VGpu="Disable",Networking="Default",ProtectedClient="Enable",AudioInput="Disable",
            VideoInput="Disable",PrinterRedirection="Disable",ClipboardRedirection="Disable"))
        self.assertEqual(len(sandbox),7)
        self.assertIn("call Windows.cmd --contribute-only",Path("HelpOnly.cmd").read_text())
        self.assertIn("launch.py %WB_HELP%",Path("Windows.cmd").read_text())
        with patch.object(sys,"argv",["launch.py","--contribute-only"]), patch("subprocess.run") as run:
            launch.retry_local({},False)
            self.assertEqual(run.call_args.args[0][-1],"--contribute-only")

    def test_copy_only_installed_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "Python проба"
            tk = SimpleNamespace(TclVersion=8.6, TkVersion=8.6)
            for directory, script in (("tcl8.6", "init.tcl"), ("tk8.6", "tk.tcl")):
                self.assertEqual(launch.libraries(tk, root), {})
                target = root / "tcl" / directory
                target.mkdir(parents=True)
                (target/script).write_text("test")
            installed = launch.libraries(tk, root)
            self.assertEqual(set(installed), {"TCL_LIBRARY", "TK_LIBRARY"})
            seen = []

            def child(command, env):
                self.assertEqual(command[0], sys.executable)
                self.assertEqual(command[-2:], ["--local-tk", "doctor"])
                for var, original in installed.items():
                    duplicate = Path(env[var])
                    self.assertNotEqual(original, duplicate)
                    self.assertEqual(next(duplicate.iterdir()).read_text(), "test")
                    seen.append(duplicate)
                return SimpleNamespace(returncode=2)

            previous = os.environ.copy()
            with patch.object(launch.subprocess, "run", side_effect=child):
                self.assertEqual(launch.retry_local(installed, True), 2)
            self.assertTrue(seen and not any(path.exists() for path in seen))
            self.assertEqual(previous, dict(os.environ))

    def test_missing_tk_explains_the_current_python_and_platform_without_a_home_path(self):
        for platform,command in (("darwin","python3 -E -s -m tkinter"),
                                 ("win32", "Windows.cmd doctor"), ("linux","python3-tk")):
            with self.subTest(platform=platform), patch.dict(sys.modules, {"tkinter":None}), \
                    patch.object(sys,"platform",platform), patch.object(launch,"record",return_value={}), \
                    patch.object(launch,"draft",return_value=""), patch("sys.stdout",new_callable=io.StringIO) as out:
                self.assertEqual(launch.main(doctor=True),2)
                message=out.getvalue()
                self.assertIn("Tkinter",message)
                self.assertIn(command,message)
                self.assertIn(sys.version.split()[0],message)
                self.assertNotIn(str(Path.home()),message)
                if platform=="darwin":
                    self.assertNotIn("Windows",message)

    def test_retry_only_once_and_only_on_windows(self):
        class TclError(Exception):
            pass

        def fail():
            raise TclError("init.tcl")

        tk = SimpleNamespace(Tk=fail, TclError=TclError)
        with patch.dict(sys.modules, {"tkinter": tk}), patch.object(launch, "record", return_value={}), \
                patch.object(launch, "draft"), patch.object(launch, "retry_local", return_value=0) as retry, \
                patch.object(launch, "libraries", return_value={"TCL_LIBRARY": "installed"}), \
                patch.dict(os.environ), patch("sys.stdout", new_callable=io.StringIO):
            with patch.object(sys,"platform","win32"):
                self.assertEqual(launch.main(True), 0)
                self.assertEqual(launch.main(True, local=True), 2)
            with patch.object(sys,"platform","linux"):
                self.assertEqual(launch.main(True), 2)
            retry.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_windows_cmd(self):
        def check(env):
            result = subprocess.run([os.environ["COMSPEC"],"/d","/c","Windows.cmd doctor"],
                                    env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=40)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(b"GUI ready", result.stdout)

        env = os.environ.copy()
        isolated = tempfile.TemporaryDirectory()
        self.addCleanup(isolated.cleanup)
        env["LOCALAPPDATA"] = isolated.name
        subprocess.run([sys.executable,"-B","-X","utf8","first_run.py"], env=env, input=b"yes\n",
                       capture_output=True,check=True,timeout=10)
        env.pop("WORDBRICKS_PYTHON", None)
        if Path("runtime/python314._pth").exists():
            # A portable build must run even with a broken system Python and Tk.
            env.update(PATH=os.environ["SystemRoot"] + r"\System32", WORDBRICKS_PYTHON="missing.exe",
                       PYTHONHOME="missing", TCL_LIBRARY="missing", TK_LIBRARY="missing")
            check(env)
            return
        check(dict(env, WORDBRICKS_PYTHON=sys.executable))
        with tempfile.TemporaryDirectory() as folder:
            alias = Path(folder) / "Microsoft" / "WindowsApps"
            alias.mkdir(parents=True)
            (alias / "python.exe").write_bytes(b"alias")
            runtime = alias / "PythonSoftwareFoundation.Python.3.12"
            # Preserve the venv root. Its Scripts/python.exe redirector needs
            # the original relative location of pyvenv.cfg.
            target = Path(sys.executable).parent
            if (target.parent / "pyvenv.cfg").is_file():
                target = target.parent
            bin_dir = runtime / Path(sys.executable).parent.relative_to(target)
            subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(runtime),
                            str(target)], check=True, capture_output=True)
            try:
                env["LOCALAPPDATA"] = folder
                subprocess.run([sys.executable,"-B","-X","utf8","first_run.py"], env=env, input=b"yes\n",
                               capture_output=True,check=True,timeout=10)
                env["PATH"] = os.pathsep.join([str(alias),str(bin_dir),os.environ["SystemRoot"] + r"\System32"])
                check(env)
            finally:
                os.rmdir(runtime)

    @unittest.skipUnless(os.name == "nt", "Windows Tcl/Tk layout")
    def test_real_tk_from_temporary_directory(self):
        import tkinter as tk
        paths = launch.libraries(tk, Path(sys.base_prefix))
        if tk.TclVersion >= 9 and not paths:
            # Modern CPython for Windows embeds Tcl/Tk scripts in the DLLs.
            self.assertEqual(launch.main(doctor=True), 0)
            return
        self.assertEqual(len(paths), 2)
        self.assertEqual(launch.retry_local(paths, True), 0)


    @unittest.skipUnless(sys.platform == "darwin", "Aqua application lifecycle")
    def test_mac_reopen_after_abrupt_exit(self):
        # Each launch uses a new interpreter. End only the disposable child
        # without running the usual shutdown callbacks, as after a power loss.
        script = """
import developer, os, sys
from pathlib import Path
base = Path(sys.argv[1])
step = sys.argv[2]
developer.instance.home = lambda: base / "profile"
developer.CACHE = base / "storage"
developer.login_start.configure = lambda *_: None
developer.project.LINK = developer.CACHE / "project.json"
started = []
developer.background = lambda *args, **kwargs: started.append(True)
if step == "session":
    game = base / "Моя игра"
    developer.project.remember(game, developer.project.connect(game, "ru", ["en"]))
def ready(app):
    assert app.folder == (base / "Моя игра").resolve()
    if step in ("session", "enable"):
        assert app.state == "off" and not started
        app.toggle.invoke()
        assert app.state == "loading" and started == [True]
        if step == "session":
            assert not app.login_enabled
            os._exit(30)
        app.login_check.invoke()
        assert app.login_enabled
        os._exit(31)
    elif step == "pause":
        assert app.state == "loading" and started == [True]
        app.pause.invoke()
        assert app.state == "paused"
        os._exit(32)
    elif step == "disable":
        assert app.state == "paused" and not started
        app.pause.invoke()
        assert app.state == "loading" and started == [True]
        app.toggle.invoke()
        assert app.state == "off"
    else:
        assert app.state == "off" and not started
    print("verified")
    app.quit()
developer.main(ready)
"""
        with tempfile.TemporaryDirectory() as tmp:
            for step, code in (("session", 30), ("enable", 31), ("pause", 32), ("disable", 0), ("reopen", 0)):
                result = subprocess.run([sys.executable, "-c", script, tmp, step],
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, code, (step, result.stderr))
                if not code:
                    self.assertIn(b"verified", result.stdout)

    @unittest.skipUnless(sys.platform == "darwin", "Aqua application lifecycle")
    def test_mac_termination(self):
        script = """
import developer, os, signal, tempfile
from pathlib import Path
tmp = tempfile.TemporaryDirectory()
developer.instance.home = lambda: Path(tmp.name)
def ready(app):
    app.close()
    app.root.after(120, os.kill, os.getpid(), signal.SIGTERM)
    app.root.after(4000, app.quit)
developer.main(ready)
tmp.cleanup()
print("exited cleanly")
"""
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"exited cleanly", result.stdout)
