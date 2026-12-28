"""Only opted-in projects contribute private UI requests. Publishing is always separate."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import instance
import localizer
from local_catalog import encode, sha
import project
from shared_library import bind_key, bundled
import translation_queue as queue


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.a, self.b = self.base/"Пример A", self.base/"Example B"
        for app in (self.a,self.b):
            app.mkdir()
        home = patch.object(instance, "home", return_value=self.base/"profile")
        home.start()
        self.addCleanup(home.stop)
        for app in (self.a,self.b):
            project.connect(app, "ru", ["zh-Hans"])
        self.src = self.write(self.a, "app_ru.arb", {
            "choice":"Обновить", "step":"Далее на {page}", "@step":{"description":"internal note"},
            "fixed":"Уже готово", "name_person":"Личное имя", "account":"test@example.org",
            "secret_key":"Private value", "unsupported":"{n, plural, one{one} other{more}}"})
        self.out = self.base/"tasks.json"
        self.authored = self.write(self.a, "app_zh_Hans.arb", {"fixed":"已经完成"})

    def write(self, folder, name, values):
        path = folder/name
        path.write_bytes(encode(values))
        return path

    def test_off_by_default_local_only_and_refresh_is_idempotent(self):
        dest = queue.location(self.a,self.src)
        project.review(self.a,self.src,authored=[self.authored])
        self.assertFalse(dest.exists())
        before = (self.a/"wordbricks.json").read_bytes()
        with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network")):
            summary = queue.refresh(self.a,self.src,dest,authored=[self.authored])
            stamp = dest.stat().st_mtime_ns
            self.assertFalse(queue.refresh(self.a,self.src,dest,authored=[self.authored])["changed"])
        self.assertEqual(stamp,dest.stat().st_mtime_ns)
        self.assertEqual(summary["keys"],2)
        self.assertEqual((summary["missing"],summary["context"]), (1,1))
        output = queue.load(dest)
        self.assertEqual(set(output["items"]), {"choice","step"})
        self.assertEqual(set(output["items"]["choice"]["targets"]["zh-Hans"]["choices"]),
                         {"content.refresh","catalog.115"})
        self.assertNotIn("internal note",str(output))
        self.assertNotIn(str(self.base),str(output))
        self.assertNotIn("已经完成",str(output))
        self.assertEqual((self.a/"wordbricks.json").read_bytes(), before)
        self.write(self.a,"app_ru.arb",{"fixed":"Уже готово"})
        self.assertEqual(queue.refresh(self.a,self.src,dest,authored=[self.authored])["keys"],0)
        queue.disable(self.a,self.src)
        self.assertFalse(dest.exists())

    def test_proposal_requires_matching_context_then_reuses_approved_text_with_explicit_meaning(self):
        other = self.write(self.b,"other_ru.json",{"go":"Далее на {page}"})
        second = self.base/"second.json"
        queue.refresh(self.a,self.src,self.out,authored=[self.authored])
        queue.refresh(self.b,other,second)
        result = queue.pending([self.out,second])
        self.assertEqual(result["shared"],1)
        self.assertEqual(result["rows"][0]["resources"],2)
        self.assertEqual({x["key"] for x in result["rows"][0]["uses"]},{"go","step"})
        selection = {"step":{"id":"nav.jump_page","context":"Открыть страницу по номеру","kind":"ui"}}
        labels = self.write(self.a,"draft_zh_Hans.json",{"step":"前往第{page}页","unused":"私下"})
        base = bundled()
        unrelated = self.write(self.b,"copy_ru.arb",json.loads(self.src.read_bytes()))
        with self.assertRaisesRegex(ValueError, "original resource"):
            localizer.collect(base,unrelated,[labels],selection,queue=self.out)
        proposal = localizer.collect(base,self.src,[labels],selection,queue=self.out)
        self.assertNotIn("unused",str(proposal))
        self.assertNotIn("step",str(proposal))
        self.assertNotIn("internal note",str(proposal))
        approved = localizer.approve(base,proposal,sha(encode(proposal)))
        edition = self.base/"approved.json"
        localizer.save_new(edition,approved.document())
        mapping = self.write(self.b,"keys.json",{"go":bind_key("go","nav.jump_page",json.loads(other.read_bytes()))})
        opts = dict(library=edition,bindings=mapping)
        self.assertEqual(project.application_ui(self.b,other,**opts)["zh-Hans"]["go"],"前往第{page}页")
        self.assertEqual(queue.refresh(self.b,other,second,**opts)["keys"],0)
        self.assertEqual(queue.pending([self.out,second])["shared"],0)
        self.write(self.a,"app_ru.arb", {"step":"Далее на {page}","@step":{"description":"different"}})
        with self.assertRaises(ValueError):
            localizer.collect(base,self.src,[labels],selection,queue=self.out)

    def test_refuse_cross_project_overwrite_user_changes_and_changed_placeholder(self):
        queue.refresh(self.a,self.src,self.out)
        other = self.write(self.b,"other_ru.json",{"go":"Далее на {page}"})
        saved = self.out.read_bytes()
        with self.assertRaises(ValueError):
            queue.refresh(self.b,other,self.out)
        with self.assertRaises(ValueError):
            queue.refresh(self.a,self.src,self.a/"private.json")
        self.assertEqual(self.out.read_bytes(),saved)
        bad = self.write(self.a,"wrong_zh_Hans.json",{"step":"第{n}页"})
        with self.assertRaises(ValueError):
            localizer.collect(bundled(),self.src,[bad],{"step":dict(id="nav.next_page",kind="ui",context="Page")},
                              queue=self.out)
        self.out.write_bytes(b'{"not":"a queue"}')
        with self.assertRaises(ValueError):
            queue.refresh(self.a,self.src,self.out)
        self.assertEqual(self.out.read_bytes(), b'{"not":"a queue"}')

    def test_cli_check_updates_the_queue_even_when_a_release_is_not_ready(self):
        import os
        env = dict(os.environ, HOME=str(self.base),LOCALAPPDATA=str(self.base), USERPROFILE=str(self.base))
        def cli(module,*args):
            return subprocess.run([sys.executable,"-B","-X","utf8",module.__file__,*map(str,args)],
                                  cwd=self.base, capture_output=True, env=env, timeout=25)
        result = cli(project,self.a,"--arb",self.src,"--queue",self.out,"--check-ui","--authored",self.authored)
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertEqual(json.loads(result.stdout)["queue"]["missing"],1)
        pending = cli(localizer,"pending",self.out)
        self.assertEqual(pending.returncode,0,pending.stderr)
        self.assertEqual(json.loads(pending.stdout)["unique"],2)
        status = cli(project,self.a,"--updates","--arb",self.src)
        self.assertEqual(status.returncode,0,status.stderr)
        self.assertFalse(json.loads(status.stdout)["export"]["ready"])
