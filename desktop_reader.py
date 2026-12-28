"""Local two-layer comparison. Only copy the strip crossed by the slider."""
from hashlib import sha256
import tkinter as tk

from desktop_style import BRAND, INK, MUTED, PAGE, PAPER, PRIMARY, language_flag
from project import NAMES


def _verified_layers(read):
    """Do not mix layers from different editions or decode a partial set."""
    images = {}
    digest = sha256()
    for name in sorted((*NAMES, "scene")):
        images[name] = read(name + "-hd.png")
        digest.update(sha256(images[name]).digest())
    if digest.hexdigest() != "ba70163a97021629e9c7077064790d269db54e1bf7d462c1d9f883f1e7f41bd9":
        return {}
    return images


def hd_layers(folder):
    def read(name):
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("Missing or invalid HD layer")
        with path.open("rb") as stream:
            return stream.read(2 * 1024 * 1024 + 1)
    try:
        return _verified_layers(read)
    except (OSError, ValueError):
        return {}


def previous_hd_layers():
    """An older bootstrap may have received HD only in its signed 0.30/0.31 update."""
    from io import BytesIO
    from zipfile import ZipFile, BadZipFile
    import desktop_update as update
    try:
        _, archive = update.package(update.read(update.folder() / update.PREVIOUS))
        with ZipFile(BytesIO(archive)) as package:
            def read(name):
                with package.open("brand/reader/" + name) as stream:
                    return stream.read(2 * 1024 * 1024 + 1)
            return _verified_layers(read)
    except (OSError, ValueError, KeyError, BadZipFile):
        return {}


class Comparison:
    def __init__(self, parent, app):
        self.app, self.ui = app, app.ui
        self.target = app.language if app.language != "ja" else "en"
        self.position = .5
        self.frame = tk.Frame(parent, bg=PAPER)
        self.frame.pack(fill="x")
        p = self.ui.px
        hd = self.ui.scale >= 1.48 and parent.winfo_screenwidth() >= 1400
        self.hd = {}
        if hd:
            import desktop_update
            self.hd = hd_layers(desktop_update.ENTRY.parent / "brand" / "reader") or previous_hd_layers()
        self.layers = {}
        self.ready = False
        try:
            self.base = self.layer("scene")
            self.layer("ja")
            self.layer(self.target)
        except tk.TclError:
            self.unavailable()
            return
        self.ready = True
        self.width, self.height = self.base.width(), self.base.height()
        self.canvas = canvas = tk.Canvas(self.frame, width=self.width, height=self.height+p(17),
                                        bg=PAPER, bd=0, highlightthickness=0, takefocus=1,
                                        cursor="sb_h_double_arrow")
        canvas.pack()
        self.original = self.base.copy()
        self.copy(self.original, self.layer("ja"), 0, self.width, overlay=True)
        self.visible = self.original.copy()
        canvas.create_image(0, 0, anchor="nw", image=self.visible)
        self.key = None
        self.boundary = self.width
        canvas.bind("<Button-1>", self.drag)
        canvas.bind("<B1-Motion>", self.drag)
        canvas.bind("<FocusIn>", lambda _: self.handle())
        canvas.bind("<FocusOut>", lambda _: self.handle())
        for key, step in (("Left", -.025), ("Right", .025), ("Home", -1), ("End", 1)):
            canvas.bind("<"+key+">", lambda _, s=step: self.move(self.position+s))

        languages = tk.Frame(self.frame, bg=PAPER)
        languages.pack(fill="x", pady=(p(3), p(11)))
        app.caption(languages, "sample", 13, MUTED).pack(side="left", padx=(0, p(6)))
        self.buttons = {}
        self.flags = {code: language_flag(parent, code, p(21)) for code in NAMES}
        for code, name in NAMES.items():
            if code == "ja":
                continue
            button = self.ui.button(languages, "  "+name, lambda c=code: self.translate(c), "Link")
            button.configure(image=self.flags[code], compound="left")
            button.pack(side="left", expand=True, fill="x", padx=p(1))
            self.buttons[code] = button
        self.draw()

    def unavailable(self):
        self.ready = False
        self.frame.pack_forget()
        label = self.ui.label(self.frame.master, self.app.t("sampleError"), 14, MUTED)
        label.pack(anchor="w", pady=self.ui.px(12))

    def layer(self, code):
        if code not in self.layers:
            if self.hd:
                self.layers[code] = tk.PhotoImage(master=self.frame, data=self.hd[code], format="png")
            else:
                path = BRAND / "reader" / (code + ".png")
                self.layers[code] = tk.PhotoImage(master=self.frame, file=str(path))
        return self.layers[code]

    def copy(self, dest, source, x1, x2, y1=0, y2=None, *, overlay=False):
        if x1 < x2:
            dest.tk.call(str(dest), "copy", str(source), "-from", x1, y1, x2, y2 or self.height,
                         "-to", x1, y1, "-compositingrule", "overlay" if overlay else "set")

    def translate(self, code):
        self.target = code
        self.draw()

    def draw(self):
        if not self.ready:
            return
        try:
            self.layer(self.target)
        except tk.TclError:
            self.unavailable()
            return
        ui = self.target if self.app.ui_module.get() else "ja"
        content = self.target if self.app.content_module.get() else "ja"
        if self.key != (ui, content):
            self.key = (ui, content)
            self.translation = self.base.copy()
            split = round(self.height * 230 / 296)
            self.copy(self.translation, self.layer(content), 0, self.width, 0, split, overlay=True)
            self.copy(self.translation, self.layer(ui), 0, self.width, split, overlay=True)
            self.copy(self.visible, self.translation, self.boundary, self.width)
        for code, button in self.buttons.items():
            button.configure(style="Selected.TButton" if code == self.target else "Choice.TButton")
        self.move(self.position)

    def drag(self, event):
        self.canvas.focus_set()
        self.move(event.x / self.width)

    def move(self, fraction):
        self.position = max(0, min(1, fraction))
        x = round(self.width * self.position)
        if x < self.boundary:
            self.copy(self.visible, self.translation, x, self.boundary)
        else:
            self.copy(self.visible, self.original, self.boundary, x)
        self.boundary = x
        self.handle()
        return "break"

    def handle(self):
        c, p, x, w, h = self.canvas, self.ui.px, self.boundary, self.width, self.height
        c.delete("handle")
        def line(*coords, color=PAPER, width=2):
            c.create_line(*coords, fill=color, width=p(width), capstyle="round", tags="handle")
        for left, title, code in ((True, "original", "ja"), (False, "translated", self.target)):
            if (x if left else w-x) < p(164):
                continue
            start = p(47) if left else w-p(47)
            title_id = c.create_text(start, p(26), text=self.app.t(title), fill=PAPER, tags="handle",
                                     anchor="w" if left else "e", font=self.ui.font(13, True))
            a, _, b, _ = c.bbox(title_id)
            a, b = (p(25), b) if left else (a, w-p(25))
            line(a, p(26), b, p(26), color=PAGE, width=27)
            c.tag_raise(title_id)
            c.create_image(p(29) if left else w-p(29), p(26), image=self.flags[code], tags="handle")
        if 0 < x < w:
            line(x, 0, x, h-p(3))
        inset, y = p(13), h-p(2)
        line(inset, y, w-inset, y, color="#bed1f7", width=3)
        if x > inset:
            line(inset, y, min(w-inset, x), y, color="#6394f6", width=3)
        for start, end, color in ((inset, 180, "#6394f6" if x else "#bed1f7"),
                                         (w-inset, 270, "#bed1f7" if x < w else "#6394f6")):
            r = inset-p(2)
            c.create_arc(start-r, y-2*r, start+r, y, start=end, extent=90, style="arc",
                         width=p(2), outline=color, tags="handle")
        center = min(w-p(23), max(p(23), x))
        line(center-p(8), y, center+p(8), y, width=30)
        line(center-p(8), y, center+p(8), y, color=INK if c.focus_get() == c else PRIMARY, width=26)
        for direction in (-1, 1):
            a, b = center + direction*p(4), center + direction*p(8)
            line(a, y-p(4), b, y, a, y+p(4))
