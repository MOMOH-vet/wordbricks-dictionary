import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

import pool
import pool_link
import reviewer
import weekly
from tools.coordinator import pair
from wordbricks import encode


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = weekly.Dictionary()
        cls.q = pool.Queue(cls.book, weekly.START)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = reviewer.Agent(reviewer.CODEX, self.root/"codex")
        self.agent.binary.write_bytes(b"fixture")
        for item in (patch("instance.home",return_value=self.root),
                     patch("weekly.monday",return_value=weekly.START),
                     patch("reviewer.installed",return_value=self.agent)):
            item.start()
            self.addCleanup(item.stop)
        self.batch = self.q.packets["1-de-0"]

    def test_cli_data_and_recovery(self):
        answers = ["Boot", None, None, None]
        def fake(args, **kw):
            self.assertEqual(args[1], "exec")
            for option in ("--sandbox","read-only","--ephemeral","--ignore-user-config","--output-schema",
                           "features.multi_agent=false","features.view_image=false","features.goals=false"):
                self.assertIn(option,args)
            self.assertFalse(kw.get("shell"))
            self.assertNotIn("OPENAI_API_KEY",kw["env"])
            self.assertEqual(kw["env"]["TMP"],kw["cwd"])
            self.assertNotIn("NODE_OPTIONS",kw["env"])
            self.assertNotIn("untrusted-path",kw["env"]["PATH"])
            self.assertNotIn(b"lease-secret",kw["input"])
            self.assertNotIn(b"Boot",kw["input"])
            self.assertIn(b"boat",kw["input"])
            self.assertLess(kw["timeout"],pool.REVIEW_TTL)
            self.assertEqual(len(list(Path(kw["cwd"]).iterdir())),1)
            Path(args[args.index("--output-last-message")+1]).write_bytes(encode(dict(answers=answers)))
        with patch.dict(os.environ, {"OPENAI_API_KEY":"test","PATH":"untrusted-path","NODE_OPTIONS":"test"}), patch("subprocess.run",side_effect=fake) as run:
            self.assertEqual(reviewer.Reviewer()(self.batch,"lease-secret"),answers)
            with self.assertRaises(ValueError):
                reviewer.Reviewer()(self.batch,"other-lease")
            run.assert_called_once()

    def test_permission_does_not_follow_a_different_execution_profile(self):
        for variable in ("APPDATA","USERPROFILE","HOME","LOCALAPPDATA"):
            worker=reviewer.Reviewer()
            with patch.dict(os.environ,{variable:str(self.root/"different")}), \
                    patch("reviewer.translate") as model, self.assertRaises(reviewer.ReviewError) as caught:
                worker(self.batch,None)
            self.assertEqual(caught.exception.code, "agent-changed")
            self.assertEqual(worker.attempts,0)
            model.assert_not_called()

    def test_daily_rollover_turbo_and_upgrade(self):
        old = dict(week=self.q.week,used=["%064x"%i for i in range(8)])
        weekly.write_once(self.root/"review-budget.json",old)
        epoch = weekly.datetime(2026,12,14,12,tzinfo=weekly.ZONE).timestamp()
        os.utime(self.root/"review-budget.json",(epoch,epoch))
        with patch("reviewer.translate",return_value=[None]*4) as model, patch("reviewer.today",return_value=self.q.week) as day:
            worker = reviewer.Reviewer()
            self.assertEqual(worker.attempts,8)
            for i in range(8,40):
                worker(dict(self.batch,slot=str(i)),None)
            self.assertFalse(reviewer.Reviewer().available(self.q.week))
            worker.turbo=True
            self.assertFalse(worker.available(self.q.week))
            with self.assertRaises(reviewer.ReviewDeferred):
                worker(dict(self.batch,slot="extra"),None)
            self.assertEqual(model.call_count,32)
            worker.turbo=False
            self.assertFalse(worker.available(self.q.week))
            day.return_value="2026-12-15"
            self.assertTrue(worker.available(self.q.week))
            self.assertEqual(worker.attempts,0)
            with self.assertRaises(ValueError):
                worker(dict(self.batch,slot="39"),None)
            worker(dict(self.batch,slot="extra"),None)
            self.assertEqual(model.call_count,33)

    def test_effort_budget_is_shared_and_changing_effort_never_resets_usage(self):
        self.assertEqual([reviewer.limits(n) for n in [0,1,2,10,20,100]],
                         [(40,1280),(40,1280),(60,1920),(80,2560),(100,3200),(160,4000)])
        for invalid in [True,"1",3,0.0,None]:
            with self.assertRaises(ValueError):
                reviewer.Reviewer(effort=invalid)
        with patch("reviewer.translate",return_value=[None]*4) as model, \
                patch("reviewer.today",return_value=self.q.week) as day:
            worker = reviewer.Reviewer(effort=0)
            worker.turbo = True
            for i in range(40):
                worker(dict(self.batch,slot=str(i)), "fixture")
            self.assertFalse(worker.available(self.q.week))
            worker.effort = 2
            self.assertEqual(worker.remaining(), (20,1760))
            worker(dict(self.batch,slot="next"),"fixture")
            low = reviewer.Reviewer(effort=1)
            self.assertFalse(low.available(self.q.week))
            self.assertEqual(reviewer.Reviewer(effort=100).remaining(), (119,3836))
            day.return_value = "2026-12-15"
            self.assertTrue(low.available(self.q.week))
            self.assertEqual(low.remaining(), (40,1280))
            with self.assertRaises(reviewer.RepeatReview):
                low(dict(self.batch,slot="next"),"fixture")
            self.assertEqual(model.call_count,41)

    def test_shared_lock_held_until_exit_and_failure_reserves_positions(self):
        a, b = reviewer.Reviewer(), reviewer.Reviewer()
        def during_cli(*args, **kwargs):
            with self.assertRaises(reviewer.ReviewDeferred):
                b(dict(self.batch,slot="other"),"lease")
            self.assertFalse(b.failed)
            raise subprocess.TimeoutExpired(["fixture"],180)
        with patch("reviewer.translate",side_effect=during_cli) as model, self.assertRaises(reviewer.ReviewError):
            a(self.batch,"lease")
        self.assertEqual(model.call_count,1)
        self.assertTrue(b.available(self.q.week))
        self.assertEqual(b.remaining(), (39,1276))
        # A rollback still reads the v0.25 ledger. An incomplete counter
        # transaction must only reduce the available budget.
        self.assertEqual(set(weekly.read(b.path)), {"day","week","today","used","items"})
        b.counter.write_bytes(encode(dict(budget="0"*64,positions=1)))
        self.assertEqual(reviewer.Reviewer().remaining(), (39,1248))

    def test_increasing_paid_effort_is_explicit_and_cancellable(self):
        import developer
        app = developer.Desktop.__new__(developer.Desktop)
        app.state = "paused"
        app.effort = 1
        worker = app.review_worker = reviewer.Reviewer()
        app.root = Mock()
        app.ask = Mock(return_value=False)
        app.save_help = Mock()
        app.effort_picker = Mock()
        app.effort_picker.current.return_value = app.efforts.index(100)
        app.change_effort(None)
        self.assertEqual((app.effort,worker.effort),(1,1))
        self.assertEqual(app.ask.call_args.kwargs["default"],"cancel")
        self.assertIn("4000",app.ask.call_args.args[2])
        app.save_help.assert_not_called()
        app.ask.return_value = True
        app.change_effort(None)
        self.assertEqual((app.effort,worker.effort),(100,100))
        app.effort_picker.current.return_value = app.efforts.index(0)
        app.change_effort(None)
        self.assertEqual(worker.remaining(), (40,1280))
        self.assertEqual(app.ask.call_count,2)

    def test_review_diagnostics_omit_cli_arguments_and_replies(self):
        from diagnostics import record
        cases = [(subprocess.TimeoutExpired(["private"], 180), "cli-timeout"),
                 (subprocess.CalledProcessError(1, ["private"], stderr=b"private"), "cli-exit"),
                 (ValueError("private"), "cli-reply"),
                 (PermissionError("private"), "cli-local")]
        for index, (error, code) in enumerate(cases):
            with self.subTest(code=code), patch("reviewer.translate", side_effect=error):
                worker = reviewer.Reviewer()
                with self.assertRaises(reviewer.ReviewError) as caught:
                    worker(dict(self.batch, slot=str(index)), "lease")
                report = record("review", caught.exception, self.root)
                self.assertEqual(report["code"], code)
                self.assertNotIn(b"private", (self.root/"last-error.json").read_bytes())
        with patch("reviewer.translate") as run, self.assertRaises(reviewer.ReviewError) as caught:
            worker = reviewer.Reviewer()
            self.agent.binary.write_bytes(b"changed")
            worker(self.batch, "lease")
        self.assertEqual(caught.exception.code, "agent-changed")
        self.assertNotIn(caught.exception.code, reviewer.RETRYABLE)
        run.assert_not_called()

    def test_limits_and_failed_model(self):
        worker = reviewer.Reviewer()
        with patch("reviewer.translate",side_effect=subprocess.TimeoutExpired(["codex"],180)) as model:
            with self.assertRaises(ValueError):
                worker(self.batch,"lease")
            self.assertTrue(worker.failed)
            self.assertFalse(worker.available(self.q.week))
            with self.assertRaises(ValueError):
                reviewer.Reviewer()(self.batch,"lease")
            model.assert_called_once()
        with patch.object(reviewer,"LIMIT",1):
            self.assertFalse(reviewer.Reviewer().available(self.q.week))

    def test_reject_unpinned_content_before_spending(self):
        import cloud_stream
        for queue in (cloud_stream.queue(self.book,weekly.START),cloud_stream.Page("b001")):
            for batch in queue.packets.values():
                self.assertTrue(reviewer.approved_tasks(batch))
        for field in ("en","ru","sense","lang","id"):
            bad = dict(self.batch,tasks=[dict(self.batch["tasks"][0],**{field:"unverified text"})])
            worker = reviewer.Reviewer()
            with patch("subprocess.run") as run, self.assertRaises(ValueError):
                worker(bad,"lease")
            run.assert_not_called()
            self.assertFalse(worker.path.exists())

    def test_changed_binary_or_script_stops(self):
        script = self.root/"cli.js"
        script.write_bytes(b"fixture")
        for entry in (self.agent.binary, script):
            agent = reviewer.Agent(reviewer.GEMINI,self.agent.binary,script)
            worker = reviewer.Reviewer(agent)
            entry.write_bytes(b"updated")
            with patch("reviewer.installed",return_value=agent), patch("subprocess.run") as run, self.assertRaises(ValueError):
                worker(self.batch,"lease")
            run.assert_not_called()
            self.assertFalse(worker.path.exists())

    def test_partial_repeat_not_billable_in_turbo(self):
        group = {k:self.batch[k] for k in ("week","plan","tasks")}
        worker = reviewer.Reviewer()
        worker.turbo = True
        with patch("reviewer.translate",return_value=[None]*4) as run:
            worker(group,None)
            with self.assertRaises(ValueError):
                worker(dict(group,tasks=group["tasks"][1:]),None)
            run.assert_called_once()
            self.assertTrue(worker.available(self.q.week))
            worker(dict(group,tasks=self.q.packets["1-de-1"]["tasks"]),None)
            self.assertEqual(run.call_count,2)

    def test_busy_budget_does_not_revoke_consent_or_spend(self):
        worker = reviewer.Reviewer()
        with reviewer.instance.exclusive(worker.path.with_suffix(".lock")) as acquired, \
                patch("reviewer.translate") as run:
            self.assertTrue(acquired)
            with self.assertRaises(reviewer.ReviewDeferred):
                worker(self.batch,None)
            self.assertFalse(worker.failed)
            self.assertFalse(worker.path.exists())
            run.assert_not_called()

    def test_mixed_packet_is_indivisible_and_spent_subset_stays_blocked(self):
        worker = reviewer.Reviewer()
        first = self.batch["tasks"]
        fresh = self.q.packets["1-de-1"]["tasks"]
        group = dict(week=self.q.week,plan=self.q.plan,tasks=first[:1])
        with patch("reviewer._request_answers",side_effect=[["Boot"],["A"]*4]) as model:
            worker(group,None)
            indices,answers = worker.review_group(self.q.week,self.q.plan,[first,fresh])
            self.assertEqual((indices,answers),([1],["A"]*4))
            self.assertEqual(model.call_args.args[1]["tasks"],fresh)
            state = weekly.read(worker.path)
            self.assertEqual((state["today"],len(state["items"])),(2,5))
            # Even a journal without individual tickets for the second attempt
            # must keep blocking the key of the filtered subset.
            state["items"] = [reviewer.sha(weekly.ticket(first[0]).encode())]
            weekly.save_result(worker.path,encode(state))
            with self.assertRaises(reviewer.RepeatReview):
                worker.review_group(self.q.week,self.q.plan,[fresh,first])
            self.assertEqual(model.call_count,2)
            self.assertFalse(worker.failed)

    def test_full_group_utf8_reply_and_strict_schema(self):
        import cloud_stream
        q = cloud_stream.Page("b002")
        tasks = [t for i in range(8) for t in q.packets[f"p{i}"]["tasks"]]
        batch = dict(week=self.q.week,plan=q.plan,tasks=tasks)
        answers = ["Ж"*64]*32
        valid = encode(dict(answers=answers))
        self.assertGreater(len(valid),pool.MAX_BODY)
        for name,field in ((reviewer.CODEX,None),(reviewer.CLAUDE,"result"),(reviewer.GEMINI,"response")):
            agent = reviewer.Agent(name,self.agent.binary)
            def fake(args,**kwargs):
                if field:
                    kwargs["stdout"].write(encode({field:value.decode()}))
                else:
                    Path(args[args.index("--output-last-message")+1]).write_bytes(value)
            with patch("subprocess.run",side_effect=fake):
                value = valid
                self.assertEqual(reviewer.translate(agent,batch),answers)
                for value in (valid[:-1]+b',"answers":[]}',encode(dict(answers=answers[:-1])),
                              encode(dict(answers=answers[:-1]+["Ж"*65])),b"{"+b" "*8192+valid[1:]):
                    with self.assertRaises(ValueError):
                        reviewer.translate(agent,batch)

    def test_cli_equivalent_typography_only(self):
        values = ["Северо\u2011западный", "Новыи\u0306", "Морская\xa0соль", None]
        def fake(args, **kw):
            Path(args[args.index("--output-last-message")+1]).write_bytes(encode({"answers":values}))
        with patch("reviewer.subprocess.run", side_effect=fake) as run:
            self.assertEqual(reviewer.translate(self.agent, self.batch),
                             ["Северо-западный", "Новый", "Морская соль", None])
        prompt = run.call_args.kwargs["input"].decode()
        self.assertIn("exactly 4 answers", prompt)
        self.assertIn("64 characters", prompt)
        self.assertIn("JSON null", prompt)

    def test_group_rejects_ambiguous_replies_and_keeps_diagnostics_private(self):
        from diagnostics import record
        import cloud_stream
        page = cloud_stream.Page("b162")
        cases = [(b'{"answers":[],"answers":[]}', "cli-format"),
                 (b'{"answers":["private"]}', "cli-count"),
                 (encode({"answers":["private",None,False,None]*2}), "cli-format"),
                 (encode({"answers":["private" * 10]*8}), "cli-length"),
                 (encode({"answers":["<private>"]*8}), "cli-text")]
        for i, (data, code) in enumerate(cases):
            packets = [page.packets[f"p{2*i+j}"]["tasks"] for j in range(2)]
            worker = reviewer.Reviewer(self.agent)
            def fake(args, **kw):
                Path(args[args.index("--output-last-message")+1]).write_bytes(data)
            with self.subTest(code=code), patch("reviewer.subprocess.run", side_effect=fake) as run:
                with self.assertRaises(reviewer.ReviewError) as caught:
                    worker.review_group(worker.week, page.plan, packets)
                self.assertTrue(worker.failed)
                self.assertEqual(caught.exception.code, code)
                self.assertIn(code, reviewer.RETRYABLE)
                report = record("review", caught.exception, self.root)
                self.assertEqual(report["code"], code)
                self.assertNotIn(b"private", (self.root/"last-error.json").read_bytes())
                with self.assertRaises(reviewer.RepeatReview):
                    reviewer.Reviewer(self.agent).review_group(worker.week, page.plan, packets)
                run.assert_called_once()

    def test_group_boundaries_do_not_assume_four_or_include_spent_items(self):
        import cloud_stream
        page = cloud_stream.Page("b148")
        packets = [page.packets[f"p{i}"]["tasks"][:count] for i,count in enumerate((3, 2, 4, 1))]
        worker = reviewer.Reviewer(self.agent)
        with patch("reviewer._reply", side_effect=[
                {"answers":["А", "Б"]},
                {"answers":["В", "Г", None, "Д", "Неверно!", "Е", "Ж", "З"]}]), \
                patch("reviewer.subprocess.run") as run:
            worker.review_group(worker.week, page.plan, [packets[1]])
            self.assertEqual(worker.review_group(worker.week, page.plan, packets),
                             ([0, 3], ["В", "Г", None, "З"]))
            self.assertEqual(worker.positions, 10)
            self.assertEqual(run.call_count, 2)

    def test_invalid_or_partial_output(self):
        for value in ({"answers":[]},{"answers":["x"]*4,"cmd":"bad"},{"answers":["http://bad"]*4}):
            def fake(args, **kwargs):
                Path(args[args.index("--output-last-message")+1]).write_bytes(encode(value))
            with patch("subprocess.run",side_effect=fake), self.assertRaises(ValueError):
                reviewer.translate(self.agent,self.batch)

    def test_other_agents(self):
        for name, field in ((reviewer.CLAUDE,"result"),(reviewer.GEMINI,"response")):
            agent = reviewer.Agent(name,self.root/name)
            def fake(args, **kw):
                folder = Path(kw["cwd"])
                self.assertFalse(kw.get("shell"))
                self.assertNotIn("GEMINI_API_KEY",kw["env"])
                self.assertNotIn("ANTHROPIC_API_KEY",kw["env"])
                self.assertIn(b"boat",kw["input"])
                self.assertNotIn(b"Boot",kw["input"])
                self.assertIn("--output-format",args)
                if name == reviewer.CLAUDE:
                    for flag in ("--safe-mode","--no-session-persistence","--strict-mcp-config"):
                        self.assertIn(flag,args)
                    self.assertEqual(args[args.index("--tools")+1],"")
                else:
                    self.assertIn('decision = "deny"',(folder/"no-tools.toml").read_text())
                    self.assertEqual(args[args.index("--extensions")+1],"none")
                kw["stdout"].write(encode(envelope))
            answers = ["Boot",None,None,None]
            envelope = {field:"```json\n"+encode({"answers":answers}).decode()+"\n```"}
            with patch.dict(os.environ, {"GEMINI_API_KEY":"test", "ANTHROPIC_API_KEY":"test"}), \
                    patch("subprocess.run",side_effect=fake) as run:
                self.assertEqual(reviewer.translate(agent,self.batch),answers)
                self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
                for envelope in ({field:'{"answers":[]}'},{field:'{}',"is_error":True},{field:None}):
                    with self.assertRaises(ValueError):
                        reviewer.translate(agent,self.batch)

    def test_no_switch_and_shared_budget(self):
        worker = reviewer.Reviewer()
        other = reviewer.Agent(reviewer.CLAUDE,self.root/"claude")
        other.binary.write_bytes(b"fixture")
        with patch("reviewer.installed",return_value=other), patch("reviewer.translate") as run:
            with self.assertRaises(ValueError):
                worker(self.batch,"lease")
            run.assert_not_called()
            self.assertFalse(worker.path.exists())
            reviewer.Reviewer(other)(self.batch,"lease")
            run.assert_called_once_with(other,self.batch,profile=reviewer.execution_profile())
        with patch.object(reviewer,"LIMIT",1):
            self.assertFalse(reviewer.Reviewer().available(self.q.week))

    def test_invitation_and_explicit_opt_in(self):
        program = weekly.schedule(self.root)
        pair(self.q,self.root,18460,False)
        other = self.root/"other"
        pair(self.q,other,18460,True)
        worker = Mock()
        worker.available.return_value = True
        calls = []
        def send(port,secret,msg):
            calls.append(msg["op"])
            return {"idle":True}
        with patch("pool_link.post",side_effect=send), patch("weekly.Dictionary",return_value=self.book):
            for folder,callback,expected in [(self.root,worker,["claim"]),(other,None,["claim"]),
                                             (other,worker,["claim_review","claim"])]:
                calls.clear()
                self.assertEqual(pool_link.tick(folder,lambda:False,lambda:None,program,review=callback),pool.IDLE)
                self.assertEqual(calls,expected)
            worker.assert_not_called()
        with self.assertRaises(ValueError):
            pair(self.q,self.root,18460,True)


class Discovery(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows app packages")
    def test_execution_alias_does_not_hide_packaged_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            alias = folder/"codex.exe"
            alias.touch()
            binary = folder/"app/resources/codex.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            original = Path.lstat

            def attributes(path):
                if path == alias:
                    return Mock(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return original(path)

            with (patch("reviewer.folders", return_value=(folder,)),
                  patch("reviewer._codex_package_roots", return_value=[folder]),
                  patch.object(Path, "lstat", attributes)):
                self.assertEqual(reviewer.installed().binary, binary)

    @unittest.skipUnless(os.name == "nt", "Windows app packages")
    def test_unavailable_package_api_and_registration_change(self):
        with (patch("reviewer.folders", return_value=()),
              patch("ctypes.WinDLL", side_effect=OSError("unavailable"))):
            self.assertEqual(reviewer.discover(), [])

        def packages(family, count, names, length, buffer):
            self.assertEqual(family, "OpenAI.Codex_2p2nqsd0c76g0")
            count.value, length.value = 1, 64
            return 122 if names is None else 5  # Access denied after the size query.

        with patch("ctypes.WinDLL") as dll, patch("reviewer.folders", return_value=()):
            kernel = dll.return_value
            kernel.GetPackagesByPackageFamily.side_effect = packages
            self.assertEqual(reviewer.discover(), [])
            self.assertEqual(kernel.GetPackagesByPackageFamily.call_count, 2)
            kernel.GetPackagePathByFullName.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows app packages")
    def test_codex_desktop_rejects_redirected_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with (patch("reviewer.folders", return_value=()),
                  patch("reviewer._codex_package_roots", return_value=[root]),
                  patch("reviewer._file", return_value=root/"outside.exe")):
                self.assertEqual(reviewer.discover(), [])

    @unittest.skipUnless(os.name == "nt", "Windows app packages")
    def test_codex_desktop_fallback_and_update(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            roots = [base/"old install", base/"new install"]
            binaries = [root/"app/resources/codex.exe" for root in roots]
            for binary in binaries:
                binary.parent.mkdir(parents=True)
                binary.write_bytes(b"fixture")
            with (patch("reviewer.folders", return_value=()),
                  patch("reviewer._codex_package_roots", side_effect=[
                      [base/"missing", roots[0]], [roots[1]], []]),
                  patch("subprocess.Popen") as launch):
                self.assertEqual(reviewer.discover(), [reviewer.Agent(reviewer.CODEX, binaries[0])])
                self.assertEqual(reviewer.installed().binary, binaries[1])
                self.assertEqual(reviewer.discover(), [])
                launch.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows app packages")
    def test_codex_desktop_preserves_native_and_npm_priority(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            native = folder/"codex.exe"
            npm = folder/("node_modules/@openai/codex-win32-x64/"
                          "vendor/x86_64-pc-windows-msvc/codex/codex.exe")
            npm.parent.mkdir(parents=True)
            native.touch()
            npm.touch()
            with (patch("reviewer.folders", return_value=(folder,)),
                  patch("reviewer._codex_package_roots") as packages):
                self.assertEqual(reviewer.installed().binary, native)
                native.unlink()
                self.assertEqual(reviewer.installed().binary, npm)
                packages.assert_not_called()

    def test_find_native_and_npm_without_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp).resolve()/"bin with spaces"
            path.mkdir()
            suffix = ".exe" if os.name == "nt" else ""
            js = path/("node_modules" if os.name == "nt" else "../lib/node_modules")/"@google/gemini-cli/bundle/gemini.js"
            js.parent.mkdir(parents=True)
            for binary in [path/(n+suffix) for n in ("codex","claude","node")]+[js,path/"gemini.cmd"]:
                binary.touch()
                binary.chmod(0o755)
            with patch("reviewer.folders",return_value=(path,)), patch("subprocess.run") as run:
                agents = reviewer.discover()
                self.assertEqual([a.name for a in agents],list(reviewer.NAMES))
                self.assertEqual(agents[-1].command(),[str(path/("node"+suffix)),str(js.resolve())])
                js.unlink()
                self.assertNotIn(reviewer.GEMINI,[a.name for a in reviewer.discover()])
                run.assert_not_called()
