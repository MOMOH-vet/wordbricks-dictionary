"""Exercise real Tk controls and the tray bridge. No browser or external submission."""
import faulthandler
import gc
import threading
import json
from pathlib import Path
import sys
import subprocess
import time
import tempfile
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import developer
from desktop_style import vector
import wordbricks
import workload

if sys.stderr is not None:
    faulthandler.dump_traceback_later(180, exit=True)

finished = []
errors = []
temp = tempfile.TemporaryDirectory()
folder = Path(temp.name) / "project"
folder.mkdir()
developer.instance.home = lambda: Path(temp.name) / "profile"
developer.CACHE = folder
registrations = []
developer.login_start.configure = lambda enabled,only: registrations.append((enabled,only))
developer.weekly.write_once(folder/"weekly"/"slot.json",None)
developer.project.LINK = folder / "project.json"


class Host:
    busy = True
    total = idle = 0
    def read(self):
        self.total += 100
        self.idle += 5 if self.busy else 90
        return self.total, self.idle, False


class SimulatedCapacity(workload.Capacity):
    def __init__(self):
        self.seconds = 0
        super().__init__(host.read, lambda: self.seconds)

    def sample(self):
        self.seconds += super().sample() / 1000
        return 100


host = Host()
developer.Capacity = SimulatedCapacity
requests = []
collection_threads = []


class Cycle:
    def __init__(self):
        self.back = self

    def __del__(self):
        collection_threads.append(threading.current_thread())




def available(previous, *, checkpoint):
    checkpoint()
    requests.append(previous)
    if previous:
        return None
    if sys.platform == "darwin":
        Cycle()  # Must not be finalized by the worker expanding game rows.
    book = wordbricks.Dictionary()
    book.prepare()
    book.release = {"version":book.version, "manifest":"a" * 64}
    return book

developer.next_audit = available


def ready(app):
    root = app.root
    # The center of a ttk image is tiled on expose. Check the draw count
    # and minimum geometry without making the test depend on host speed.
    for radius in (9, 12):
        ui = app.ui
        options = ui.tile_options(radius)
        border = options["border"]
        tile = ui.tile("#426fc4", radius, "#feffff")
        dx, dy = tile.width()-2*border, tile.height()-2*border
        assert dx >= 16 and dy >= 16
        assert options["width"] == options["height"] == 2*border+1
        assert tile.get(border, border) == (66, 111, 196)
        assert tile.get(0, 0) == (254, 255, 255)
        outlined = ui.tile("#426fc4", radius, "#feffff", "#c7d6ed")
        assert outlined.get(1, 1) == tile.get(1, 1)
        assert outlined.get(border, 0) == (199, 214, 237)
    started = time.monotonic()
    def milestone(label):
        if sys.stderr is not None:
            print(f"Window {time.monotonic() - started:.1f}s {label} state={app.state} blocks={len(app.results)}",
                  file=sys.stderr, flush=True)

    def unexpected_problem(text):
        raise AssertionError(text)
    app.problem = unexpected_problem
    def background_error(message):
        errors.append(str(message) or "Tk background error")
        if sys.stderr is not None:
            print(str(message), file=sys.stderr, flush=True)
        app.quit()
    root.createcommand("bgerror", background_error)
    # Start each bounded wait when the asynchronous operation starts. Rendering
    # all platforms and project dialogs must not consume the audit's timeout.
    def wait_for(condition, then, deadline=None):
        if deadline is None:
            milestone("waiting for " + then.__name__)
            deadline = time.monotonic() + 35
        if time.monotonic() > deadline:
            raise TimeoutError((then.__name__, app.state, len(app.results)))
        if condition():
            then()
        else:
            root.after(50, wait_for, condition, then, deadline)

    def opened():
        assert app.local.instate(["!disabled"]), app.note.cget("text")
        assert app.state == "off"
        app.local.invoke()
        children = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert len(children) == 1
        win = children[0]

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)

        picker, filters = [w for w in widgets(win) if isinstance(w, ttk.Combobox)]
        table = next(w for w in widgets(win) if isinstance(w, ttk.Treeview))
        search = next(w for w in widgets(win) if type(w) is tk.Entry)

        def change():
            gc.collect()
            root.update_idletasks()
            assert picker.current() == 0 and picker.get() == "English", picker.get()
            search.insert(0, "рейтинг")
            assert len(table.get_children()) == 1
            assert table.set(table.selection()[0], "value") == "Leaderboard"
            visible(button(win, "Изменить"))
            button(win, "Изменить").invoke()
            form = root.grab_current()
            original, target = [w for w in widgets(form) if isinstance(w, tk.Text)]
            assert original.get("1.0", "end-1c") == "Рейтинг"
            target.delete("1.0", "end")
            target.insert("1.0", "High scores")
            visible(button(form, "Сохранить"))
            button(form, "Сохранить").invoke()
            assert table.set(table.selection()[0], "value") == "High scores"
            filters.current(2)
            filters.event_generate("<<ComboboxSelected>>")
            assert len(table.get_children()) == 1
            button(win, "Изменить").invoke()
            button(root.grab_current(), "Удалить правку").invoke()
            assert not table.get_children()
            filters.current(0)
            filters.event_generate("<<ComboboxSelected>>")
            assert table.set(table.selection()[0], "value") == "Leaderboard"
            with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as write:
                button(win, "Скопировать промпт").invoke()
                command = json.loads(write.call_args.args[0].splitlines()[-1])
                assert command[-3:] == [str(app.folder), "--arb", str(app.source)]
            picker.current(1)
            picker.event_generate("<<ComboboxSelected>>")
            wait_for(lambda: picker.instate(["!disabled"]), checked)

        def checked():
            assert table.set(table.selection()[0], "value") == "Classement"
            win.destroy()
            app.select_page("help")
            app.toggle.invoke()
            wait_for(lambda: app.capacity.busy, auto_paused)

        wait_for(lambda: picker.instate(["!disabled"]), change)

    def auto_paused():
        assert app.login_check.winfo_ismapped() and app.effort_picker.winfo_ismapped()
        assert "Автопауза" in app.badge.cget("text") and "·" not in app.status.cget("text")
        assert app.book is None and not app.results and not requests
        app.pause.invoke()
        host.busy = False
        assert app.state == "paused" and app.load_timer is None
        root.after(600, manual)

    def manual():
        assert app.state == "paused" and app.book is None and not app.results and not requests
        app.pause.invoke()
        wait_for(lambda: len(app.results) >= 1, running)

    def running():
        host.busy = True
        wait_for(lambda: app.capacity.busy, interrupted)

    def interrupted():
        assert "Автопауза" in app.badge.cget("text") and "·" not in app.status.cget("text")
        progress = len(app.results)
        assert 0 < progress < wordbricks.BLOCKS and app.progress.find_all()
        root.after(520, lambda: paused(progress))

    def paused(progress):
        assert len(app.results) == progress and app.timer is None
        host.busy = False
        wait_for(lambda: len(app.results) > progress, resumed)

    def resumed():
        # No button press was needed after the second overload.
        assert not app.capacity.busy and len(requests) == 1
        assert [item["block"] for item in app.results] == list(range(len(app.results)))
        progress = len(app.results)
        tray_command("Пауза")
        assert app.state == "paused" and app.load_timer is None
        if app.tray:
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
            assert root.state() == "withdrawn"
        tray_command("Продолжить")
        wait_for(lambda: len(app.results) > progress, restore)

    def restore():
        if app.tray:
            assert root.state() == "withdrawn"
            root.tk.call(root.tk.call("tk", "systray", "configure", "-button1"))
            assert root.state() != "withdrawn"
        app.toggle.invoke()
        assert app.state == "off" and app.timer is None and app.load_timer is None and not app.results
        app.toggle.invoke()
        wait_for(lambda: app.state == "waiting", done)

    def done():
        assert len(app.results) == wordbricks.BLOCKS
        assert json.loads((folder/"latest-audit.json").read_bytes())["audit"] == wordbricks.audit_summary(app.results)
        assert app.previous_audit() == app.saved
        damaged = app.previous_audit()
        damaged["release"]["version"] = damaged["audit"]["version"] = "damaged"
        with patch.object(developer.weekly, "read", return_value=damaged):
            assert app.previous_audit() is None
        assert app.timer is not None and app.load_timer is None
        app.pause.invoke()
        assert app.state == "paused" and app.timer is None
        app.pause.invoke()
        assert app.state == "waiting" and app.timer is not None
        app.toggle.invoke()
        app.toggle.invoke()
        wait_for(lambda: app.state == "waiting", unchanged)

    def unchanged():
        assert "на ПК" in app.status.cget("text") and "Следующая проверка" in app.status.cget("text")
        assert not app.progress.find_all() and app.next_check is not None
        assert (app.pause.winfo_width(), app.pause.winfo_height()) == (app.toggle.winfo_width(), app.toggle.winfo_height())
        assert developer.window_text("Облако · ждём задания") == "Ждём задания из облака"
        with patch.object(developer, "record") as recorded, patch.object(
                developer, "background", lambda root, task, done, **kw: done(None, TimeoutError())):
            app.check_now()
            recorded.assert_called_once()
        assert app.state == "retry" and app.timer is not None
        assert app.week_note.cget("text") == app.t("network")
        assert app.badge.cget("text") != app.t("error")
        assert app.status.cget("text") == app.t("auditRetry", time=app.next_check.strftime("%H:%M:%S"))
        root.update_idletasks()
        assert app.reconnect.winfo_ismapped() and app.reconnect.instate(["!disabled"])
        assert app.reconnect.winfo_width() >= app.reconnect.winfo_reqwidth()
        app.pause.invoke()
        assert app.state == "paused" and not app.reconnect.winfo_manager()
        with patch.object(developer, "record"), patch.object(
                developer, "background", lambda root, task, done, **kw: done(None, ConnectionResetError())):
            app.pause.invoke()
            assert app.state == "retry" and app.audit_disconnects == 2
        with patch.object(developer, "record"), patch.object(
                developer, "background", lambda root, task, done, **kw: done(None, ValueError())):
            app.reconnect.invoke()
            assert app.state == "retry" and not app.reconnect.winfo_manager()
            assert app.badge.cget("text") == app.t("error") and app.week_note.cget("text") == app.t("auditFailed")
        old = app.last_check
        app.guide("audit")
        info = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        button(info, "Проверить сейчас").invoke()
        info.destroy()
        assert app.state == "loading"
        wait_for(lambda: app.state == "waiting" and app.last_check != old, checked_again)

    def checked_again():
        milestone("settings and consent")
        assert not app.reconnect.winfo_manager() and not app.audit_disconnects
        app.queue_issue = ("missingCatalog", "11:11:11")
        app.render()
        assert app.week_note.cget("text") == app.t("missingCatalog")
        assert app.status.cget("text") == app.t("restartDesktop")
        assert app.badge.cget("text") == app.t("error")
        app.queue_issue = ("network", "11:11:11")
        app.render()
        assert app.week_note.cget("text") == app.t("network")
        assert app.status.cget("text") == app.t("retry", time="11:11:11")
        assert not app.reconnect.winfo_manager()
        app.queue_issue = None
        app.render()
        assert not app.results
        assert not app.login_enabled and not registrations
        app.login_check.invoke()
        assert app.login_enabled and registrations[-1]==(True,False)
        app.guide("audit")
        info = dialog()
        assert not any(isinstance(w, tk.Checkbutton) for w in descendants(info))
        info.destroy()
        preference = developer.instance.home() / "help.json"
        assert json.loads(preference.read_bytes())["mode"] == "on"
        app.pause.invoke()
        assert json.loads(preference.read_bytes())["mode"] == "paused"
        tray_command("Выключить помощь")
        assert not preference.exists() and registrations[-1]==(False,False)
        visible(app.close_button)
        check_frame()
        if app.tray:
            app.close_button.invoke()
            assert app.state == "off" and app.timer is None and root.state() == "withdrawn"
            root.tk.call(root.tk.call("tk", "systray", "configure", "-button1"))
            assert root.state() != "withdrawn"
        app.guide("audit")
        guide = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        slot = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
        assert slot.cget("values")[-1] == "Облачная очередь"
        assert len(slot.cget("values")) == len(developer.weekly.TEAM) + 2
        slot.current(2)
        slot.event_generate("<<ComboboxSelected>>")
        assert developer.weekly.enabled(folder/"weekly") == "2"
        before = set(root.tk.call("after", "info"))
        guide.destroy()
        assert before - set(root.tk.call("after", "info")), "Guide polling must stop on close"
        invite = developer.weekly.invitation(folder/"weekly")
        developer.weekly.write_once(invite, dict(week=developer.weekly.monday().isoformat(),
                                                port=18460, secret="a"*64, review=True))
        app.guide("audit")
        guide = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        mode = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
        assert mode.current() == 2 and mode.cget("values")[3] == "Локальный координатор"
        mode.current(3)
        mode.event_generate("<<ComboboxSelected>>")
        assert developer.weekly.enabled(folder/"weekly") == developer.weekly.POOL
        guide.destroy()
        app.guide("audit")
        guide = dialog()
        mode = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
        ai = app.ai_check
        assert not app.ai_help.get() and ai.instate(["readonly", "!disabled"])
        app.ai_help.set(True)
        assert app.ai_help.get()
        mode.current(0)
        mode.event_generate("<<ComboboxSelected>>")
        assert developer.weekly.enabled(folder/"weekly") is None
        assert not app.ai_help.get()
        assert mode.cget("values")[4] == "Облачная очередь"
        mode.current(4)
        mode.event_generate("<<ComboboxSelected>>")
        assert developer.weekly.enabled(folder/"weekly") == developer.weekly.CLOUD
        guide.destroy()
        app.display_release(developer.desktop_releases.Notice("0.20.1", False))
        update = button(root, "Обновить до 0.20.1")
        assert str(update.cget("style")) == "Update.TButton"
        assert update.winfo_width() >= update.winfo_reqwidth()
        assert app.auto_check.cget("text") == "Автообновление"
        assert app.auto_check.winfo_width() >= app.auto_check.winfo_reqwidth()
        assert not app.auto_updates.get()
        app.auto_check.invoke()
        assert app.auto_updates.get() and app.update_consent.is_file() and app.updates.poll_id
        app.auto_check.invoke()
        assert not app.auto_updates.get() and not app.update_consent.exists()
        assert app.updates.poll_id is None
        app.display_release(None)
        assert str(update.cget("style")) == "Quiet.TButton"
        for err, expected in ((None, "последняя версия"), (ValueError(), "не прошёл"), (TimeoutError(), "Проверьте сеть")):
            with patch.object(developer, "background", lambda root, task, done, **kw: done(None,err)):
                button(root,"Обновить").invoke()
                popup=dialog()
                assert any(expected in str(w.cget("text")) for w in descendants(popup) if "text" in w.keys())
                labels = [str(w.cget("text")) for w in descendants(popup) if "text" in w.keys()]
                assert any("Python " + sys.version.split()[0] in label for label in labels)
                visible(button(popup,"Проверить ZIP"))
                with patch.object(developer.filedialog,"askopenfilename",return_value="test.zip"), \
                     patch.object(developer.publisher,"check_zip",side_effect=ValueError("example")):
                    button(popup,"Проверить ZIP").invoke()
                    assert any("Не запускайте" in str(w.cget("text")) for w in descendants(popup) if "text" in w.keys())
                button(popup,"Закрыть").invoke()
                assert not app.restart
        if not app.disclosure_open:
            app.disclosure.invoke()
        app.ai_info.invoke()
        popup = dialog()
        assert popup.title() == "WordBricks SDK — Проверка с ИИ"
        button(popup,"Закрыть").invoke()
        agents = [developer.reviewer.Agent(name,folder/name) for name in developer.reviewer.NAMES]
        for agent in agents:
            agent.binary.write_bytes(b"fixture")
        with patch.object(app,"confirm_agent",return_value=False) as confirm, \
             patch.object(developer.reviewer, "discover",return_value=[]) as find, \
             patch.object(developer.reviewer, "installed",side_effect=lambda n:next(a for a in agents if a.name==n)), \
             patch.object(app,"poll_release",lambda:setattr(app,"state","loading")):
            def select_agent(index):
                app.refresh_agents()
                assert tuple(ai.cget("values")) == ("Выключено", *(a.name for a in find.return_value))
                ai.current(index)
                ai.event_generate("<<ComboboxSelected>>")

            app.refresh_agents()
            assert not app.ai_help.get() and not app.review_worker and app.state=="off"
            assert tuple(ai.cget("values")) == ("Выключено",)
            assert "Нет доступных" in app.ai_status.cget("text")
            find.return_value = agents[:1]
            select_agent(1)
            confirm.assert_called_once_with(agents[0])
            assert not app.ai_help.get() and app.review_worker is None and app.state=="off"
            milestone("AI update notice")
            stamp = developer.review_stamp(developer.reviewer.Reviewer(agents[0]),
                                            developer.weekly.resume_scope(folder/"weekly"))
            for action in ("Не сейчас", "Открыть", "timeout"):
                confirm.reset_mock()
                root.withdraw()
                app.ai_reminder = ("hidden", agents[0].name, stamp)
                app.remind_ai()
                root.update()
                notice = dialog()
                assert root.state() == "withdrawn" and notice.winfo_ismapped()
                assert button(notice, "Открыть").winfo_ismapped() and not notice.grab_current()
                assert not app.ai_help.get() and app.review_worker is None
                confirm.assert_not_called()
                if action == "timeout":
                    app.hide_ai_notice()
                    assert not notice.winfo_exists() and app.ai_reminder
                    app.show()
                else:
                    button(notice, action).invoke()
                root.update()
                assert not notice.winfo_exists() and app.ai_reminder is None
                app.show()
                root.update()
                if action == "Не сейчас":
                    confirm.assert_not_called()
                else:
                    confirm.assert_called_once_with(agents[0], after_update=True)
                assert not app.ai_help.get() and app.review_worker is None and app.state=="off"
            find.return_value = agents
            select_agent(2)
            assert not app.ai_help.get() and app.state=="off" and ai.current() == 0
            confirm.return_value = True
            select_agent(2)
            worker = app.review_worker
            assert app.ai_help.get() and worker.agent==agents[1]
            worker.retry_at = int(time.time()) + 120
            app.render_ai()
            visible(app.ai_status)
            assert "Повтор после" in app.ai_status.cget("text") and app.ai_help.get()
            worker.retry_at = 0
            app.render_ai()
            milestone("effort controls")
            for index,effort in enumerate((1,2,10,20,100,0,1)):
                app.effort_picker.current(index%6)
                app.effort_picker.event_generate("<<ComboboxSelected>>")
                # Selection is synchronous. Drain layout only: a nested event loop
                # also runs the simulated load sampler and can starve this test.
                app.root.update_idletasks()
                assert app.effort==effort
                assert app.review_worker is worker and not app.turbo.get()
                assert app.effort_picker.winfo_width() >= app.effort_picker.winfo_reqwidth()
            app.turbo_check.invoke()
            assert app.capacity.turbo and "40" in app.ai_status.cget("text")
            app.turbo_check.invoke()
            assert not app.capacity.turbo
            worker.running = True
            app.render_ai()
            assert "Идёт сверка" in app.ai_status.cget("text")
            assert "1280" in app.ai_status.cget("text")
            select_agent(0)
            assert not app.ai_help.get() and worker.cancelled
            find.return_value = []
            app.refresh_agents()
            assert not app.ai_help.get() and app.state=="loading"
            app.toggle_job()
            find.return_value = agents[-1:]
            select_agent(1)
            worker = app.review_worker
            assert app.ai_help.get() and worker.agent==agents[-1]
            assert app.state == "loading"
            find.return_value = agents[:1]
            app.refresh_agents()
            assert worker.cancelled and app.review_worker is None and ai.current() == 0
            assert "недоступен" in app.ai_status.cget("text")
            select_agent(1)
            worker = app.review_worker
            app.toggle_job()
            assert app.state == "off" and not app.ai_help.get() and worker.cancelled
        app.stop_ai("Агент изменился или недоступен. Подтвердите разрешение заново.")
        visible(app.close_button)
        visible(app.ai_status)
        print("Tray", app.tray, "Tk", tk.TkVersion, "linked, paused, stopped, resumed, idle, exited")
        app.remove_tray()
        app.close()
        finished.append(True)

    def fail(*args):
        errors.append(repr(args[1]))
        sys.excepthook(*args)
        app.quit()

    root.report_callback_exception = fail
    # Hosted desktops can take over a minute just to render the setup guides.
    # Keep each asynchronous deadline independent of this suite-wide watchdog.
    def expire():
        milestone("overall timeout")
        raise TimeoutError("The full desktop scenario exceeded 150 seconds")
    root.after(150000, expire)
    milestone("start")
    assert app.state == "off"
    for image in (app.ui.small, app.ui.icon):
        n = image.width()
        assert all(image.transparency_get(x, y) for x in (0, n-1) for y in (0, n-1))
        assert not image.transparency_get(n//2, n//2)
    if tk.TkVersion >= 9 and sys.platform in ("win32", "darwin"):
        assert app.tray
        if sys.platform == "darwin":
            assert app.tray_template, "The macOS status button fell back to the 1x PNG"
    # Check the actual controls independently of the theme. A system cursor is
    # a runtime fallback, not a successful desktop build on Mac or Windows.
    def check_cursor(widget, *, select=False):
        expected = "hand2" if select else "arrow"
        if sys.platform in ("darwin", "win32"):
            brand = Path(__file__).resolve().parents[1] / "brand"
            name = "echo-select" if select else "echo"
            file = brand / (name + ("-mac.cur" if sys.platform == "darwin" else ".cur"))
            expected = "@" + file.as_posix()
        actual = root.tk.splitlist(str(widget.cget("cursor")))
        assert actual == (expected,), (widget, actual, expected)

    check_cursor(root)
    for control in (app.change, app.project_list, app.auto_check, app.toggle):
        check_cursor(control, select=True)
    assert str(app.quick_word.cget("cursor")) in ("xterm", "ibeam")

    def descendants(parent):
        for w in parent.winfo_children():
            yield w
            yield from descendants(w)

    def button(parent, text):
        return next(w for w in descendants(parent)
                    if isinstance(w, (ttk.Button, ttk.Checkbutton)) and w.cget("text") == text)

    def check_actions(form, label):
        cancel, submit = button(form, "Отмена"), button(form, label)
        check_cursor(form)
        check_cursor(cancel, select=True)
        check_cursor(submit, select=True)
        visible(submit)
        visible(cancel)
        body, = form.pack_slaves()
        edge = app.ui.px(1)
        assert body.cget("bg") != form.cget("bg")
        assert body.winfo_x() == body.winfo_y() == edge
        assert body.winfo_width() + 2*edge == form.winfo_width()
        assert body.winfo_height() + 2*edge == form.winfo_height()
        assert cancel.winfo_y() == submit.winfo_y()
        assert cancel.winfo_width() == submit.winfo_width()
        assert cancel.winfo_x() + cancel.winfo_width() + app.ui.px(8) == submit.winfo_x()
        assert all("·" not in str(w.cget("text")) for w in descendants(form) if "text" in w.keys())

    def tray_command(label):
        with patch.object(app.menu, "tk_popup"):
            if app.tray:
                root.tk.call(root.tk.call("tk", "systray", "configure", "-button3"))
            else:
                app.popup()
            app.menu.invoke(label)

    def dialog():
        children = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert len(children) == 1, [w.title() for w in children]
        return children[0]

    def visible(widget):
        # Windows must deliver the native toplevel resize before its child
        # geometry can be compared. Idle callbacks alone skip those events.
        root.update()
        assert widget.winfo_ismapped(), widget
        app.viewport.reveal(widget)
        root.update_idletasks()
        if str(widget).startswith(str(app.viewport.body) + "."):
            offset = widget.winfo_rooty() - app.viewport.winfo_rooty()
            assert 0 <= offset <= app.viewport.winfo_height() - widget.winfo_height(), (widget, offset)
        assert widget.winfo_height() >= widget.winfo_reqheight(), (widget, widget.winfo_height(), widget.winfo_reqheight())
        while not isinstance(widget, (tk.Toplevel, tk.Tk)):
            if widget is app.viewport.body:  # Scrollable content can extend past the viewport.
                widget = app.viewport
            assert widget.winfo_y() + widget.winfo_height() <= widget.master.winfo_height(), (
                widget, widget.winfo_geometry(), widget.master.winfo_geometry())
            widget = widget.master

    def check_frame():
        # Cocoa and pythonw dispatch native resize events outside the idle queue.
        deadline = time.monotonic() + 2
        while root.winfo_height() < root.winfo_reqheight() and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        assert root.winfo_height() >= root.winfo_reqheight(), (
            root.geometry(), root.winfo_reqheight(), root.minsize(), root.maxsize(), tk.TkVersion)
        assert app.close_button.winfo_ismapped() and app.auto_check.winfo_ismapped()

    assert app.folder is None
    assert app.page == "local" and tuple(app.tabs) == ("local", "dictionary", "help")
    visible(app.update_button)
    visible(app.auto_check)
    assert app.auto_check.winfo_rooty() >= app.update_button.winfo_rooty() + app.update_button.winfo_height()
    assert not any(w.cget("text") == "?" for w in descendants(root) if isinstance(w, ttk.Button))
    assert app.locale.cget("text").strip() == "RU" and app.locale.cget("image")
    app.tabs["help"][0].invoke()
    visible(app.ai_check)
    assert app.ai_check.winfo_width() == app.effort_picker.winfo_width()
    for key, (tab, line) in app.tabs.items():
        assert tab.cget("image")
        assert app.ui.style.layout(tab.cget("style"))[0][0] == "Button.padding"
        assert (line["bg"] == developer.PRIMARY) == (key == "help")
    assert not app.downloads
    assert tuple(app.rows) == ("ai", "effort", "turbo", "login")
    assert all(a.winfo_rooty() < b.winfo_rooty() for a,b in zip(
        (app.ai_check, app.effort_picker, app.turbo_check), (app.effort_picker, app.turbo_check, app.login_check)))
    assert "тариф" in app.ai_status.cget("text") and app.login_check.instate(["disabled"])
    assert app.ai_check.current() == 0 and not app.review_worker
    with patch.object(root, "minsize"), patch.object(root, "geometry"):
        app.disclosure.invoke()
        visible(app.close_button)
    app.resize()
    visible(app.limits)
    assert "40" in app.limits.cget("text") and "1280" in app.limits.cget("text")
    app.disclosure.invoke()
    # A short display with magnification must still have an accessible footer.
    with patch.object(root, "winfo_screenheight", return_value=app.ui.px(600)):
        app.resize()
        root.update()
        assert root.winfo_height() <= app.ui.px(520), root.geometry()
        assert app.viewport.scroll.winfo_ismapped()
        visible(app.login_check)
        assert app.login_check.winfo_rooty() + app.login_check.winfo_height() <= app.close_button.winfo_rooty()
        app.select_page("local")
        visible(app.change)
        visible(app.close_button)
    app.resize()
    root.update()
    check_frame()
    assert not app.ai_check.winfo_ismapped()
    assert app.state == "off" and not app.review_worker and not registrations
    ui_choice, content_choice = button(root, "Интерфейс"), button(root, "Контент")
    assert ui_choice.instate(["selected"]) and content_choice.instate(["selected"])
    from desktop_reader import Comparison
    panel = tk.Frame(root)
    with patch.object(Comparison, "layer", side_effect=tk.TclError):
        fallback = Comparison(panel, app)
        fallback.draw()
        assert not fallback.ready and not fallback.frame.winfo_manager()
    panel.destroy()
    example = app.reader
    initial_width = app.root.winfo_width()
    assert example.target == "ru" and len(example.buttons) == 6
    assert example.key == ("ru", "ru")
    example.move(1)
    def pixels():
        return root.tk.call(str(example.visible), "data", "-format", "png")
    original = pixels()
    example.move(0)
    translated = pixels()
    assert original != translated
    ui_choice.invoke()
    assert example.key == ("ja", "ru")
    content_only = pixels()
    content_choice.invoke()
    assert pixels() == original
    assert app.change.instate(["disabled"])
    ui_choice.invoke()
    assert example.key == ("ru", "ja")
    assert len({original, translated, content_only, pixels()}) == 4
    ui_choice.invoke()
    content_choice.invoke()
    assert app.change.instate(["!disabled"])
    for code, control in example.buttons.items():
        control.invoke()
        assert example.key == ("ja", code)
        assert pixels() != original
    example.buttons["ru"].invoke()
    example.canvas.event_generate("<Button-1>", x=example.width//2, y=10)
    assert abs(example.position - .5) < .01
    for code in (*app.flags, "ru"):
        app.set_language(code)
        assert app.language == code and app.locale.cget("text").strip() == code.upper()
        assert app.tabs["local"][0].cget("text") == app.t("local") and app.ai_check.get() == app.t("aiOff")
        assert example.key == ("ja", "ru") and not app.review_worker and not app.auto_updates.get()
        visible(app.close_button)
    assert (developer.instance.home()/"desktop-language").read_bytes() == b"ru"
    assert not developer.project.LINK.exists()
    for choice in (ui_choice, content_choice):
        visible(choice)
    with patch("webbrowser.open") as browser:
        button(root, "Разработчик VETKA").invoke()
        browser.assert_called_once_with("https://project.vet-ka.uz/")
    app.select_page("help")
    app.data_action.invoke()
    data = dialog()
    with patch("webbrowser.open") as browser:
        button(data, "Связаться с поддержкой").invoke()
        browser.assert_called_once_with("https://wordbricks.vet-ka.uz/support")
    data.destroy()
    app.select_page("local")
    # Exercise the native Android path without a network, a project script or a real phone.
    saved_modes = app.ui_module.get(), app.content_module.get()
    android = folder / "Android проект"
    (android / "app").mkdir(parents=True)
    (android / "settings.gradle.kts").write_bytes(b'include(":app")\n')
    (android / "app/build.gradle.kts").write_bytes(b'plugins { id("com.android.application") }\n')
    def choose_android():
        with patch.object(developer.filedialog, "askdirectory", return_value=str(android)):
            app.change.invoke()
        return dialog()

    def prepare(pairs, preload, cancelled):
        assert preload and not cancelled.is_set()
        files = {path: b'{}' for path in ("build.gradle.kts", "assets.py", "models.json",
                                          "src/main/assets/wordbricks/routes.json")}
        files["wordbricks.lock.json"] = developer.encode(dict(
            format="wordbricks.android.v1", models=sorted(pairs),
            files={key:developer.sha(data) for key, data in files.items()}))
        return files

    def ready_now(win, task, callback):
        assert button(win, "Подключить").instate(["disabled"])
        callback(task(), None)

    for code in ("en", "de", "fr", "ja", "kk", "uz", "ru"):
        app.set_language(code)
        android_form = choose_android()
        visible(button(android_form, app.t("connect")))
        assert button(android_form, "EN → RU").instate(["selected"])
        assert android_form.winfo_reqwidth() < app.ui.px(670)
        assert android_form.winfo_reqheight() < app.ui.px(660)
        button(android_form, app.t("cancel")).invoke()
        assert not (android / "wordbricks").exists()
    with patch.object(developer, "background", ready_now):
        android_form = choose_android()
    check_actions(android_form, "Подключить")
    button(android_form, "EN → RU").invoke()
    assert button(android_form, "Подключить").instate(["disabled"])
    button(android_form, "EN → RU").invoke()
    button(android_form, "DE → EN").invoke()
    button(android_form, app.t("models")).invoke()
    with patch.object(developer.android_project, "prepare", prepare):
        button(android_form, "Подключить").invoke()
    example_code = dialog()
    assert example_code is not android_form
    with patch.object(example_code, "clipboard_clear"), patch.object(example_code, "clipboard_append") as write:
        button(example_code, "Скопировать код").invoke()
        assert "WordBricksTranslator" in write.call_args.args[0]
        assert '"en", "ru"' in write.call_args.args[0]
    example_code.destroy()
    assert app.folder == android.resolve() and "Android" in app.note.cget("text")
    app.settings.invoke()
    existing = dialog()
    check_actions(existing, "Обновить")
    assert button(existing, "DE → EN").instate(["selected"])
    assert button(existing, "EN → DE").instate(["!selected"])
    existing.destroy()
    app.snippets.invoke()
    visible(button(dialog(), "Скопировать код"))
    dialog().destroy()
    developer.project.forget(app.folder)
    app.restore_project()
    assert (android / "wordbricks/wordbricks.lock.json").is_file()
    app.ui_module.set(saved_modes[0])
    app.content_module.set(saved_modes[1])
    app.selection_changed()
    book = folder / "Reader"
    book.mkdir()
    with patch.object(developer.filedialog, "askdirectory", return_value=str(book)):
        app.change.invoke()
    form = dialog()
    assert not button(form, "Выбрать ARB или JSON").winfo_ismapped()
    picker = next(w for w in descendants(form) if isinstance(w, ttk.Combobox))
    picker.current(list(developer.project.UI_NAMES).index("ja"))
    picker.event_generate("<<ComboboxSelected>>")
    flag = vector(form,"ja",24,16,tile=True) if tk.TkVersion >= 9 else developer.language_flag(form,"ja",24)
    assert flag.get(0,0) != (255,255,255) and flag.get(12,8)[0] > flag.get(12,8)[1]
    flag = vector(form,"kk",24,16,tile=True) if tk.TkVersion >= 9 else developer.language_flag(form,"kk",24)
    assert flag.get(0,0)[2] > 160 and flag.get(13,6)[0] > 210
    button(form,"English").invoke()
    assert not any("Пилот" in str(w.cget("text")) for w in descendants(form) if isinstance(w,tk.Label))
    models = next(w for w in descendants(form) if isinstance(w, ttk.Checkbutton)
                  and w.cget("text").startswith("Скачать модели"))
    visible(models)
    assert models.instate(["!selected"]) and "МБ" in models.cget("text")
    models.invoke()
    check_actions(form, "Подключить")
    submit = button(form, "Подключить")
    def download(win, task, callback):
        assert win is form and models.instate(["disabled"]) and submit.instate(["disabled"])
        assert picker.instate(["disabled"]) and button(win, "Контент").instate(["disabled"])
        try:
            value = task()
        except OSError as exc:
            callback(None, exc)
        else:
            callback(value, None)
    with patch.object(developer, "background", download), patch.object(developer.offline_models, "install",
            side_effect=[OSError(), folder/"kit"]) as install_models:
        submit.invoke()
        assert not list(book.iterdir()) and submit.instate(["!disabled"])
        assert models.instate(["!disabled", "selected"]) and picker.instate(["readonly"])
        check_actions(form, "Подключить")
        submit.invoke()
        assert install_models.call_count == 2
        assert install_models.call_args.args[0] == developer.project.content_config("Web", "ja", ["en"])
    success = dialog()
    visible(button(success, "Скопировать путь"))
    visible(button(success, "Готово"))
    button(success, "Готово").invoke()
    assert not (book / "wordbricks.json").exists()
    assert developer.project.read_content(book)["source"] == "ja"
    assert not app.config and app.content and app.local.cget("text") == "Код для проекта"
    root.update_idletasks()
    assert initial_width == app.root.winfo_width(), (initial_width, app.root.winfo_width())
    assert example.key == ("ja", "ru")
    assert example.frame.winfo_manager() == "pack"
    initial = (book / "wordbricks.connect.json").read_bytes()
    ui_choice.invoke()
    assert example.key == ("ru", "ru")
    assert not (book / "wordbricks.json").exists()
    assert (book / "wordbricks.connect.json").read_bytes() == initial
    ui_choice.invoke()
    dialog().destroy()
    app.local.invoke()
    wizard = dialog()
    picker = next(w for w in descendants(wizard) if isinstance(w, ttk.Combobox))
    assert tuple(picker.cget("values")) == ("Connect для Web",)
    snippet = next(w for w in descendants(wizard) if isinstance(w, tk.Text))
    assert "こんにちは、世界！" in snippet.get("1.0","end")
    wizard.destroy()
    app.restore_project()
    assert not app.ui_module.get() and app.content_module.get()
    developer.project.forget(book.resolve())
    app.restore_project()
    assert not app.word_folders and app.ui_module.get() and not app.content_module.get()
    # Reopening another SDK folder must signal the first window, even in the tray.
    duplicate = []
    developer.main(lambda _: duplicate.append(True))
    assert not duplicate and (developer.instance.home() / "show").is_file()
    visible(app.change)
    assert abs(ui_choice.winfo_width() - content_choice.winfo_width()) <= 1
    assert ui_choice.winfo_rooty() == content_choice.winfo_rooty()
    assert app.change.winfo_rootx() > app.local.winfo_rootx()
    assert example.canvas.winfo_ismapped()
    assert app.change.winfo_rooty() == app.local.winfo_rooty()
    assert app.change.winfo_height() == app.local.winfo_height()
    app.local.invoke()
    catalog = dialog()
    assert "Играть" in next(w for w in descendants(catalog) if isinstance(w, tk.Text)).get("1.0", "end")
    catalog.destroy()
    app.tabs["dictionary"][0].invoke()
    visible(app.search)
    visible(app.add_words)
    assert not app.license.cget("text").endswith("↗")
    assert not app.downloads and not app.archive_panel.winfo_manager()
    visible(app.archive_button)
    with patch("desktop_home.archive_metadata", side_effect=FileNotFoundError), patch.object(app, "problem") as problem:
        app.archive_button.invoke()
        problem.assert_called_once_with(app.t("archiveError"))
        assert not app.downloads
    app.archive_button.invoke()
    assert set(app.downloads) == {"basic","detailed"}
    assert "МБ" in app.downloads["basic"].cget("text")
    with patch("webbrowser.open") as browser:
        for key, control in app.downloads.items():
            control.invoke()
            browser.assert_called_with(wordbricks.ORIGIN + wordbricks.VERSION + "/" + wordbricks.PUBLICATION[key]["file"])
    app.archive_button.invoke()
    assert not app.archive_panel.winfo_manager()
    assert root.tk.splitlist(app.word_language.cget("values"))[-4:] == (
        "Deutsch", "日本語", "Қазақша", "简体中文")
    assert app.word_note.cget("text") == app.t("coreInfo", search=len(developer.SEARCH_LANGUAGES),
                                               export=len(developer.core_library.LANGUAGES))
    exported = folder / "exported-core.json"
    with patch.object(developer.filedialog, "asksaveasfilename", return_value=str(exported)):
        button(root, "Сохранить Core (JSON)").invoke()
    assert json.loads(exported.read_bytes())["version"] == developer.core_library.bundled().version
    preview_book = wordbricks.Dictionary()
    with patch.object(developer, "background", lambda window, task, done: done(preview_book, None)):
        for code in ("en", "de", "fr", "ja", "kk", "uz", "ru"):
            app.set_language(code)
            visible(app.game_export)
            assert app.game_export.winfo_width() >= app.game_export.winfo_reqwidth()
            app.game_export.invoke()
            win = dialog()
            visible(button(win, app.t("save")))
            assert win.winfo_reqwidth() < app.ui.px(560)
            assert win.winfo_reqheight() < app.ui.px(580)
            button(win, app.t("cancel")).invoke()
    del preview_book
    resource = folder / "game-en-ru.json"
    with patch.object(developer.filedialog, "asksaveasfilename", side_effect=["", str(exported), str(resource)]):
        app.game_export.invoke()
        picker = dialog()
        check_actions(picker, app.t("save"))
        save = button(picker, app.t("save"))
        def wait_for_export():
            deadline = time.monotonic() + 8
            while picker.winfo_exists() and save.instate(["disabled"]):
                assert time.monotonic() < deadline, "Game export did not finish"
                root.update()
                time.sleep(0.01)
        wait_for_export()
        src, dst, length, level = [w for w in descendants(picker) if isinstance(w, ttk.Combobox)]
        for field in (src, dst, length, level):
            visible(field)
        def choose_game(field, value):
            values = root.tk.splitlist(field.cget("values"))
            field.current(values.index(value))
            field.event_generate("<<ComboboxSelected>>")
            root.update()
        choose_game(src, "English")
        assert src.get() not in root.tk.splitlist(dst.cget("values"))
        choose_game(dst, "Русский")
        choose_game(length, "5")
        choose_game(level, "1")
        assert any(w.cget("text") == app.t("gamePairs", count="232")
                   for w in descendants(picker) if isinstance(w, tk.Label))
        save.invoke()
        assert picker.winfo_exists() and not resource.exists()
        save.invoke()
        wait_for_export()
        assert picker.winfo_exists() and json.loads(exported.read_bytes())["version"]
        assert any(w.cget("text") == app.t("coreSaveError")
                   for w in descendants(picker) if isinstance(w, tk.Label))
        save.invoke()
        wait_for_export()
        assert not picker.winfo_exists()
        wordbricks.export_game(resource, "en", "ru", length=5, difficulty=1, check=True)
    app.quick_word.insert(0, " лодки ")
    fixture = [{"terms": {"en": "boats", "ru": "лодки"}, "sense": "boat"}]
    with patch.object(developer.FormReader, "lookup", return_value=(fixture, False)) as lookup, \
            patch.object(developer, "background", lambda window, task, done: done(task(), None)):
        app.search.invoke()
        lookup.assert_not_called()
        cells = app.translations.winfo_children()
        assert len(cells) == 8 and cells[0].cget("text") == app.t("coreLemma")
        assert any(w.cget("text") == "boat" for w in cells[1].winfo_children())
        assert any(w.cget("image") for w in cells[1].winfo_children())
        app.word_language.current(1)
        app.quick_word.delete(0, "end")
        assert not app.translations.winfo_children()
        app.quick_word.insert(0, "boat")
        app.search.invoke()
        lookup.assert_not_called()
        app.word_language.current(0)
    app.quick_word.delete(0, "end")
    app.search_more.invoke()
    search = dialog()
    assert not any(isinstance(w, ttk.Combobox) for w in descendants(search))
    button(search, "English").invoke()
    assert button(search, "English").cget("style") == "Action.TButton"
    query = next(w for w in descendants(search) if isinstance(w, tk.Entry))
    query.insert(0, "boat")
    result = next(w for w in descendants(search) if isinstance(w, tk.Text))
    fixture = [{"terms": {"en": "boat", "ru": "лодка"}, "sense": "boat"}]
    with patch.object(developer.FormReader, "lookup", return_value=(fixture, False)) as lookup, \
            patch.object(developer, "background", lambda window, task, done: done(task(), None)):
        button(search, "Найти").invoke()
        lookup.assert_not_called()
    assert "лодка" in result.get("1.0", "end")
    button(search, "Қазақша").invoke()
    query.delete(0,"end")
    query.insert(0,"Алма")
    with patch.object(developer.FormReader, "lookup", side_effect=AssertionError("Core is local")), \
            patch.object(developer, "background", lambda window, task, done: done(task(), None)):
        button(search, "Найти").invoke()
    assert "яблоко" in result.get("1.0","end") and "алма" in result.get("1.0","end").lower()
    long_row = max(developer.core_library.bundled().by_id.values(), key=lambda r:len(r["terms"]["fr"]))
    assert len(long_row["terms"]["fr"]) > 128
    button(search, "Français").invoke()
    query.delete(0, "end")
    query.insert(0, long_row["terms"]["fr"])
    with patch.object(developer.FormReader, "lookup", side_effect=AssertionError("No form for this headword")), \
            patch.object(developer, "background", lambda window, task, done: done(task(), None)):
        button(search, "Найти").invoke()
    assert long_row["terms"]["ru"] in result.get("1.0","end")
    query.insert("end", "a"*257)
    button(search, "Найти").invoke()
    assert app.t("length") in result.get("1.0","end")
    search.destroy()
    app.select_page("local")
    first = app.guide("phrases")
    with patch.object(developer.filedialog, "askdirectory", return_value=""):
        button(first, "Выбрать проект").invoke()
    assert first.state() != "withdrawn"
    first.destroy()
    main_buttons = [w.cget("text") for w in descendants(root) if isinstance(w,ttk.Button)]
    assert not set(main_buttons).intersection({"Отчёт","Демо с GitHub"})
    assert app.close_button.cget("text") == ("Скрыть" if app.tray else "Выйти")
    if app.tray:
        assert app.close_note.cget("text") == "Крестик скроет окно. SDK останется работать в фоне."
    assert app.close_note.winfo_width() >= app.close_note.winfo_reqwidth()
    assert bool(app.exit_button.winfo_ismapped()) == bool(app.tray)
    assert app.ai_check.get() == "Выключено" and "тариф" in app.ai_status.cget("text")
    with patch.object(developer.filedialog,"askdirectory",return_value=str(folder)):
        app.change.invoke()
    form = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
    form.geometry("350x200")
    check_actions(form, "Подключить")
    assert button(form, "Подключить").instate(["disabled"])
    for name in developer.project.UI_NAMES.values():
        assert button(form, name).cget("image")
    picker = next(w for w in descendants(form) if isinstance(w, ttk.Combobox))
    for i, name in enumerate(developer.project.UI_NAMES.values()):
        picker.current(i)
        picker.event_generate("<<ComboboxSelected>>")
        root.update_idletasks()
        choices = [button(form, lang) for lang in developer.project.UI_NAMES.values() if lang != name]
        assert not button(form, name).winfo_ismapped() and all(b.winfo_ismapped() for b in choices)
        sizes = [b.winfo_width() for b in choices]
        assert max(sizes) - min(sizes) <= 1, sizes
    picker.current(0)
    picker.event_generate("<<ComboboxSelected>>")
    words = button(form, "Слова из словаря")
    assert words.instate(["selected"])
    words.invoke()
    assert words.instate(["!selected"])
    words.invoke()
    button(form, "English").invoke()
    button(form,"Français").invoke()
    all_languages = button(form, "Использовать все языки")
    assert all_languages.instate(["!selected"])
    all_languages.invoke()
    root.update_idletasks()
    for code, name in developer.project.UI_NAMES.items():
        if code != "ru":
            assert button(form, name).instate(["disabled", "selected"]), name
    all_languages.invoke()
    assert button(form, "简体中文").instate(["!disabled", "!selected"])
    assert button(form, "English").instate(["selected"])
    assert button(form, "Français").instate(["selected"])
    content = button(form, "Контент")
    assert content.instate(["!selected"])
    content.invoke()
    button(form,"Подключить").invoke()
    assert app.source is None and (folder/"wordbricks.json").is_file()
    assert app.config["catalog"] == developer.project.COMMIT
    wizard = dialog()
    button(wizard, "Скопировать код")
    assert (folder/"wordbricks-connect/local.mjs").is_file()
    assert app.note.cget("text").count("→")==1, app.note.cget("text")
    ui_choice.invoke()
    assert app.local.cget("text") == "Код для проекта"
    assert "Оба модуля" not in app.note.cget("text")
    ui_choice.invoke()
    assert app.local.cget("text") == "Переводы"
    stored_content=folder/"wordbricks.connect.json"
    backup=stored_content.read_bytes()
    stored_content.unlink()
    app.restore_project()
    assert "Проверьте контент" in app.note.cget("text")
    stored_content.write_bytes(backup)
    app.restore_project()
    assert any(isinstance(w,tk.Text) and "localTranslator" in w.get("1.0","end") for w in descendants(wizard))
    wizard.destroy()
    saved = (folder / "wordbricks.json").read_bytes()
    app.settings.invoke()
    form = dialog()
    button(form, "Использовать все языки").invoke()
    button(form, "Сохранить").invoke()
    assert developer.project.manual_targets(app.config) == ["en", "fr"]
    assert {row["locale"] for row in app.config["languages"]} == set(developer.project.UI_NAMES) - {"ru"}
    app.settings.invoke()
    form = dialog()
    assert button(form, "Использовать все языки").instate(["selected"])
    assert button(form, "简体中文").instate(["disabled", "selected"])
    button(form, "Использовать все языки").invoke()
    button(form, "Сохранить").invoke()
    assert (folder / "wordbricks.json").read_bytes() == saved
    assert stored_content.read_bytes() == backup
    assert "automatic" not in developer.project.connections()[0]
    app.settings.invoke()
    form = dialog()
    button(form, "English").invoke()
    button(form, "Отмена").invoke()
    assert (folder / "wordbricks.json").read_bytes() == saved
    app.local.invoke()
    editor = dialog()
    button(editor, "Добавить").invoke()
    form = root.grab_current()
    check_actions(form, "Сохранить")
    button(form, "Отмена").invoke()
    assert (folder / "wordbricks.json").read_bytes() == saved
    button(editor, "Добавить").invoke()
    form = root.grab_current()
    key = next(w for w in descendants(form) if isinstance(w, tk.Entry))
    key.insert(0, "doorLock")
    base, dest = [w for w in descendants(form) if isinstance(w, tk.Text)]
    base.insert("1.0", "Замок")
    dest.insert("1.0", "Lock")
    button(form, "Сохранить").invoke()
    assert app.config["overrides"][0]["value"] == "Lock"
    editor.destroy()
    strings_file = folder / "game_ru.json"
    strings_file.write_bytes(wordbricks.encode(dict(chest="Открыть сундук", hint="Неизвестная подсказка")))
    app.settings.invoke()
    form = dialog()
    with patch.object(developer.filedialog, "askopenfilename", return_value=str(strings_file)):
        button(form, "Выбрать ARB или JSON").invoke()
    button(form, "Сохранить").invoke()
    app.restore_project()
    assert app.source == strings_file.resolve()
    def immediate(owner, task, done):
        done(task(), None)
    with patch.object(developer, "background", immediate):
        app.local.invoke()
    editor = dialog()
    export = button(editor, "Экспорт JSON")
    visible(export)
    assert export.winfo_width() >= export.winfo_reqwidth()
    queue_box = button(editor, "Локальная очередь")
    visible(queue_box)
    assert not queue_box.instate(["selected"])
    import translation_queue
    dest = translation_queue.location(folder, strings_file)
    with patch.object(app, "ask", return_value=False):
        queue_box.invoke()
        assert not dest.exists() and not queue_box.instate(["selected"])
    with patch.object(app, "ask", return_value=True):
        queue_box.invoke()
        assert "hint" in translation_queue.load(dest)["items"]
        stamp = dest.stat().st_mtime_ns
        button(editor, "Обновить").invoke()
        assert stamp == dest.stat().st_mtime_ns
        queue_box.invoke()
        assert not dest.exists()
    prepare = button(editor, "Перевести")
    visible(prepare)
    assert prepare.winfo_width() >= prepare.winfo_reqwidth()
    before_drafts = (folder / "wordbricks.json").read_bytes()
    local_drafts = dict(revision=developer.project.review(folder, strings_file)["revision"],
                        changes=[dict(id="hint", original="Неизвестная подсказка", locale="en", value="New hint")])
    with patch.object(developer.offline_models, "node_binary", return_value=Path("/tools/node")), \
         patch.object(developer.offline_models, "draft_ui", return_value=local_drafts) as infer:
        prepare.invoke()
        form = root.grab_current()
        check_actions(form, "Подготовить")
        button(form, "Отмена").invoke()
        infer.assert_not_called()
        prepare.invoke()
        form = root.grab_current()
        button(form, "Подготовить").invoke()
        infer.assert_called_once()
        assert infer.call_args.kwargs["fetch"] is None
    grid = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
    assert len(grid.get_children()) == 1
    assert tuple(grid.item(grid.get_children()[0], "values"))[-2:] == ("New hint", "Черновик")
    button(editor, "Изменить").invoke()
    form = root.grab_current()
    _, translation = [w for w in descendants(form) if isinstance(w, tk.Text)]
    assert translation.get("1.0", "end-1c") == "New hint"
    button(form, "Отмена").invoke()
    button(editor, "Принять").invoke()
    form = root.grab_current()
    check_actions(form, "Сохранить")
    review = next(w for w in descendants(form) if isinstance(w, tk.Text))
    assert "Неизвестная подсказка\nNew hint" in review.get("1.0", "end-1c")
    button(form, "Отмена").invoke()
    assert (folder / "wordbricks.json").read_bytes() == before_drafts
    with patch.object(developer.filedialog, "asksaveasfilename") as save:
        export.invoke()
        save.assert_not_called()
        assert any("Первый ключ — hint" in w.cget("text") for w in descendants(editor) if "text" in w.keys())
        strings_file.write_bytes(wordbricks.encode(dict(chest="Открыть сундук", balance="У вас {count} монет")))
        export.invoke()
        save.assert_not_called()
        button(editor, "Обновить").invoke()
        target = folder / "ui.json"
        save.return_value = str(target)
        export.invoke()
        save.assert_called_once()
        data = target.read_bytes()
        ui_pack = json.loads(data)
        assert developer.project.lookup(ui_pack,"en")("chest","Открыть сундук")==("Open chest","key")
        assert all("bundled" in row for row in ui_pack["languages"])
        export.invoke()
        assert target.read_bytes()==data
    with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as write:
        button(editor, "Скопировать промпт").invoke()
        assert json.loads(write.call_args.args[0].splitlines()[-1])[-2:] == ["--json", str(app.source)]
    editor.destroy()
    # Core suggestions are local and independent from machine drafts. Picking a
    # meaning cannot change the same text on a different screen.
    demo = folder / "Два значения"
    demo.mkdir()
    config_file = developer.project.connect(demo, "ru", ["en"])
    before = config_file.read_bytes()
    arb = demo / "context_ru.arb"
    arb.write_bytes(Path("examples/context_ru.arb").read_bytes())
    editor = developer.preview.edit_project(app, demo, arb, background=immediate)
    grid = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
    mode = next(w for w in descendants(editor) if isinstance(w, ttk.Combobox)
                and "Варианты Core" in root.tk.splitlist(w.cget("values")))
    choose_game(mode, "Варианты Core")
    for action in ("Отмена", "Сохранить"):
        entries = {grid.item(i, "values")[0]:i for i in grid.get_children()}
        assert set(entries) == {"doorLock", "mapCastle"}
        grid.selection_set(entries["doorLock"])
        button(editor, "Изменить").invoke()
        form = root.grab_current()
        check_actions(form, "Сохранить")
        choice = next(w for w in descendants(form) if isinstance(w, ttk.Combobox))
        apply = button(form, "Подставить")
        visible(apply)
        assert apply.instate(["disabled"])
        choose_game(choice, "2. lock")
        assert any("запирающее" in w.cget("text") for w in descendants(form) if "text" in w.keys())
        _, target = [w for w in descendants(form) if isinstance(w,tk.Text)]
        assert not target.get("1.0", "end-1c")
        button(form, "Для всего проекта").invoke()
        apply.invoke()
        assert target.get("1.0", "end-1c") == "lock"
        assert button(form, "Для всего проекта").instate(["disabled"])
        assert config_file.read_bytes() == before
        button(form, action).invoke()
    assert [grid.item(i,"values")[0] for i in grid.get_children()] == ["mapCastle"]
    checked = developer.project.translated(arb, developer.project.read_config(demo), "en")
    assert (checked["doorLock"], checked["mapCastle"]) == ("lock", "Замок")
    editor.destroy()
    app.settings.invoke()
    form = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
    button(form, "Отвязать").invoke()
    source = folder / "Мои строки.arb"
    original = Path("examples/ru.arb").read_bytes()
    source.write_bytes(original)
    with patch.object(developer.filedialog,"askopenfilename",return_value=str(source)):
        button(form,"Выбрать ARB или JSON").invoke()
    button(form,"Сохранить").invoke()
    app.restore_project()
    assert app.source == source.resolve()
    guide = app.guide("phrases")
    button(guide, "Для поддержки").invoke()
    report = root.grab_current()
    preview = next(w for w in descendants(report) if isinstance(w, tk.Text)).get("1.0","end-1c")
    assert json.loads(preview) == developer.project.support_report(folder,source)
    assert str(folder) not in preview
    with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as write:
        button(report, "Скопировать").invoke()
        write.assert_called_once_with(preview)
    report.destroy()
    guide.destroy()
    before = app.note.cget("text")
    strings = json.loads(original)
    strings["questHint"] = "Неопубликованная подсказка"
    source.write_bytes(wordbricks.encode(strings))
    root.event_generate("<FocusIn>")
    assert app.note.cget("text") != before and app.note.cget("text").startswith("Переводы ")
    source.unlink()
    root.event_generate("<FocusIn>")
    assert app.note.cget("text") == "Проверьте файл строк"
    assert app.local.instate(["disabled"])
    app.settings.invoke()
    form = dialog()
    button(form, "Сохранить").invoke()
    assert form.winfo_exists() and app.source == source.resolve()
    saved_project = (folder / "wordbricks.json").read_bytes()
    button(form, "Отвязать").invoke()
    button(form, "Сохранить").invoke()
    assert app.source is None and app.local.instate(["!disabled"])
    assert (folder / "wordbricks.json").read_bytes() == saved_project
    source.write_bytes(original)
    app.settings.invoke()
    form = dialog()
    with patch.object(developer.filedialog, "askopenfilename", return_value=str(source)):
        button(form, "Выбрать ARB или JSON").invoke()
    button(form, "Сохранить").invoke()
    assert app.note.cget("text") == before
    for topic in ("words", "phrases"):
        milestone("guide " + topic)
        guide = app.guide(topic)
        agent = button(guide, "Скопировать промпт для агента")
        assert agent.cget("style") == "Link.TButton"
        with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as write:
            agent.invoke()
            assert "wordbricks.json" in write.call_args.args[0]
            button(guide, "Далее").invoke()
            picker = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
            for i, name in enumerate(picker.cget("values")):
                picker.current(i)
                picker.event_generate("<<ComboboxSelected>>")
                visible(button(guide, "Далее"))
                if name == "Python" or topic == "words":
                    cmd = button(guide, "Команда запуска")
                    visible(cmd)
                    cmd.invoke()
                    assert write.call_args.args[0] == developer.setup_guide.python_command()
                if name == "Python":
                    with patch.object(developer.filedialog, "askdirectory", return_value=str(folder)):
                        button(guide, "Сохранить файл SDK").invoke()
                        adapter = folder / "wordbricks_game.py"
                        assert adapter.read_bytes() == Path("python/wordbricks_game.py").read_bytes()
                        adapter.write_text("user work")
                        button(guide, "Сохранить файл SDK").invoke()
                        assert adapter.read_text() == "user work"
                button(guide, "Скопировать код").invoke()
                assert write.call_args.args[0] == developer.setup_guide.example(name, app.config)[1]
        button(guide, "Далее").invoke()
        visible(button(guide, "Готово"))
        button(guide, "Назад").invoke()
        visible(button(guide, "Скопировать код"))
        picker = next(w for w in descendants(guide) if isinstance(w, ttk.Combobox))
        assert picker.current() == i
        guide.destroy()
    other = folder / "Second"
    other.mkdir()
    def finish_game_link():
        form = root.grab_current()
        save = button(form, app.t("save"))
        def wait_until(done):
            deadline = time.monotonic() + 10
            while not done():
                assert time.monotonic() < deadline, "Linking the Core game pack stalled"
                root.update()
                time.sleep(0.01)
        wait_until(lambda: not save.instate(["disabled"]))
        fields = [w for w in descendants(form) if isinstance(w, ttk.Combobox)]
        for field, value in zip(fields, ("English","Русский","5","1"), strict=True):
            choose_game(field, value)
        save.invoke()
        wait_until(lambda: not form.winfo_exists())
        root.update()
    with patch.object(developer.filedialog, "askdirectory",return_value=str(other)):
        app.add_words.invoke()
        button(dialog(), app.t("cancel")).invoke()
        assert not list(other.iterdir())
        app.add_words.invoke()
        finish_game_link()
        assert not (other / "wordbricks.json").exists()
        assert (other / "wordbricks-en-ru-l5-d1.json").read_bytes() == resource.read_bytes()
        assert developer.game_project.inspect(other)["packs"][0]["pairCount"] == 232
        linked = dialog()
        selector, pack = [w for w in descendants(linked) if isinstance(w, ttk.Combobox)]
        assert "en-ru-l5-d1" in pack.get()
        with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as write:
            for i, name in enumerate(developer.setup_guide.GAME_CLIENTS):
                selector.current(i)
                selector.event_generate("<<ComboboxSelected>>")
                visible(button(linked, "Сохранить файл SDK"))
                button(linked, "Скопировать код").invoke()
                assert "en-ru-l5-d1" in write.call_args.args[0]
                assert "wordbricks.game" in write.call_args.args[0]
                root.update()
        button(linked, "Далее").invoke()
        probe = button(linked, "Проверить наборы")
        visible(probe)
        probe.invoke()
        deadline = time.monotonic()+10
        while probe.instate(["disabled"]):
            assert time.monotonic() < deadline
            root.update()
            time.sleep(0.01)
        assert any("Все данные совпадают с Core" in str(w.cget("text"))
                   for w in descendants(linked) if isinstance(w, tk.Label))
        linked.destroy()
        guide = app.guide("phrases")
        button(guide, "Другой проект").invoke()
    form = root.grab_current()
    button(form,"Français").invoke()
    button(form,"Подключить").invoke()
    visible(button(guide, "Скопировать код"))
    guide.destroy()
    assert len(app.projects) == 2 and app.folder == other.resolve()
    assert "dictionary" not in app.config and other.resolve() in app.game_packs
    with patch.object(developer.filedialog, "askdirectory",return_value=str(folder)):
        guide = app.guide("words")
        button(guide, "Другой проект").invoke()
        finish_game_link()
        visible(button(guide, "Скопировать код"))
        guide.destroy()
    app.restore_project()
    assert len(app.word_folders) == 2 and app.folder == other.resolve()
    moved = other.rename(folder / "Moved")
    root.event_generate("<FocusIn>")
    root.update()
    assert app.note.cget("text") == "Проверьте проект"
    assert app.local.instate(["disabled"])
    guide = app.guide("phrases")
    original_config = (moved / "wordbricks.json").read_bytes()
    with patch.object(developer.setup_guide.messagebox, "askyesno", return_value=False):
        button(guide, "Убрать из списка").invoke()
    assert len(app.projects) == 2
    with patch.object(developer.setup_guide.messagebox, "askyesno", return_value=True):
        button(guide, "Убрать из списка").invoke()
    guide.destroy()
    assert (moved / "wordbricks.json").read_bytes() == original_config and not other.exists()
    assert len(app.projects) == len(app.word_folders) == 1
    app.project_list.current(next(i for i,r in enumerate(app.projects) if r[0] == folder.resolve()))
    app.display_project()
    assert app.source == source.resolve()
    assert app.config["languages"][0]["locale"] == "en"
    root.update_idletasks()
    assert app.local.winfo_ismapped() and app.settings.winfo_ismapped()
    assert app.note.winfo_width() >= app.note.winfo_reqwidth()
    milestone("projects ready")
    opened()



def help_only(app):
    app.root.after(9000,app.quit)
    assert app.only_help and not app.projects and not app.word_folders
    assert not hasattr(app, "reader") and not hasattr(app, "quick_word")
    app.root.update_idletasks()
    assert app.effort_picker.winfo_ismapped() and not app.ai_check.winfo_ismapped()
    assert app.state == "off" and app.ai_check.instate(["disabled"])
    app.refresh_agents()
    app.change_ai()
    app.start_ai(None)
    assert not app.review_worker
    with patch.object(app,"poll_release",side_effect=lambda:setattr(app,"state","loading")) as start:
        (folder/"weekly"/"slot.json").write_bytes(b'"cloud"')
        app.toggle.invoke()
        start.assert_called_once()
        assert app.help_scope and not app.login_enabled
        app.login_check.invoke()
        assert registrations[-1]==(True,True)
    finished.append(True)
    app.quit()

if "--only-help-test" in sys.argv:
    with patch.object(developer.project,"connections") as projects, \
         patch.object(developer.reviewer,"discover") as agents:
        developer.main(help_only,only_help=True)
        projects.assert_not_called()
        agents.assert_not_called()
else:
    enabled = gc.isenabled()
    developer.main(ready)
    assert gc.isenabled() == enabled
    if sys.platform == "darwin" and enabled:
        assert collection_threads and all(t is threading.main_thread() for t in collection_threads)
    assert not errors, errors
    assert finished
    subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),"--only-help-test"],
                   check=True,timeout=30)
temp.cleanup()
assert finished
if sys.stderr is not None:
    faulthandler.cancel_dump_traceback_later()
