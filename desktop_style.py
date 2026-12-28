"""Shared desktop styling. Use Tk controls with native focus and keyboard bindings."""
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk

# Shared with WordBricks PearlControlMaterial and sapphire background.
PAGE = "#15284d"
PAPER = "#ffffff"
INK = "#122d62"
MUTED = "#516784"
PRIMARY = "#2d57af"
SOFT = "#dcefff"
CLOUD = "#edf3fc"
BORDER = "#c7d6ed"
DIALOG_BORDER = "#748db5"
RED = "#a12136"
TEAL = "#096963"
AMBER = "#854709"
BRAND = Path(__file__).resolve().parent / "brand"


def blend(color, background, coverage):
    front, back = bytes.fromhex(color[1:]), bytes.fromhex(background[1:])
    return "#" + bytes(round(a*coverage + b*(1-coverage)) for a, b in zip(front, back)).hex()


def coverage(distance):
    """Smooth the last logical pixel on both 1x and Retina Tk surfaces."""
    return max(0, min(1, .5 + distance))


def vector(master, name, width, height, *, tile=False):
    path = BRAND / "ui" / (name + ".svg")
    if tk.TkVersion >= 9:
        # Aqua tiles an NSImage past the indicator bounds in ttk elements.
        if not tile and "nsimage" in master.tk.call("image", "types"):
            return tk.Image("nsimage", master=master, **{
                "as": "file", "source": str(path), "width": width, "height": height})
        return tk.PhotoImage(master=master, file=str(path), format=("svg", "-scaletowidth", width))
    return tk.PhotoImage(master=master, file=str(path.with_suffix(".png")))


def window_text(text):
    # Service and CLI summaries can still contain their own inline delimiters.
    text = str(text).replace("Облако · ждём задания", "Ждём задания из облака")
    return ", ".join(part.strip() for part in text.split("·"))


def compact_name(text, limit):
    if len(text) <= limit:
        return text
    end = limit // 2
    return text[:limit-end-1] + "…" + text[-end:]


class HomeViewport(tk.Canvas):
    """Keep the header and exit controls reachable on short or high-DPI desktops."""
    def __init__(self, root, ui, gap):
        super().__init__(root, bg=PAPER, highlightthickness=0, bd=0, width=1, height=1)
        self.ui = ui
        self.pack(fill="both", expand=True)
        self.body = tk.Frame(self, bg=PAPER, padx=ui.px(24), pady=ui.px(gap))
        self.frame = self.create_window(0, 0, window=self.body, anchor="nw")
        for direction in ("Vertical", "Horizontal"):
            base = direction + ".Scrollbar."
            name = "Body." + direction + ".TScrollbar"
            ui.style.layout(name, [(base + "trough", {"sticky":"nswe", "children":[
                (base + "thumb", {"expand":True, "sticky":"nswe"})]})])
            ui.style.configure(name, troughcolor=PAPER, bordercolor=PAPER, lightcolor=BORDER,
                               darkcolor=BORDER, background=BORDER, arrowsize=ui.px(10), gripcount=0)
            ui.style.map(name, background=[("active", MUTED)])
        self.scroll = ttk.Scrollbar(self, command=self.yview, style="Body.Vertical.TScrollbar")
        self.across = ttk.Scrollbar(self, command=self.xview, orient="horizontal", style="Body.Horizontal.TScrollbar")
        self.configure(yscrollcommand=self.scroll.set, xscrollcommand=self.across.set)
        self.bind("<Configure>", self.layout)
        root.bind("<FocusIn>", lambda event: self.reveal(event.widget), add="+")
        root.bind("<MouseWheel>", self.wheel, add="+")
        if root.tk.call("tk", "windowingsystem") == "x11":
            root.bind("<Button-4>", self.wheel, add="+")
            root.bind("<Button-5>", self.wheel, add="+")

    def wheel(self, event):
        if not self.scroll.winfo_ismapped() or isinstance(event.widget, ttk.Combobox):
            return
        steps = (-1 if event.num == 4 else 1) if event.num in (4, 5) else -event.delta
        if sys.platform == "win32":
            steps = round(steps / 120)
        self.yview_scroll(max(-4, min(4, steps)), "units")

    def reveal(self, widget):
        if not str(widget).startswith(str(self.body) + "."):
            return
        margin = self.ui.px(8)

        def offset(start, extent, space):
            return min(0, start - margin) or max(0, start + extent + margin - space)

        if self.scroll.winfo_ismapped():
            y = offset(widget.winfo_rooty() - self.winfo_rooty(), widget.winfo_height(), self.winfo_height())
            if y:
                self.yview_moveto((self.canvasy(0) + y) / self.body.winfo_height())
        if self.across.winfo_ismapped():
            x = offset(widget.winfo_rootx() - self.winfo_rootx(), widget.winfo_width(), self.winfo_width())
            if x:
                self.xview_moveto((self.canvasx(0) + x) / self.body.winfo_width())

    def layout(self, event=None):
        width = max(self.body.winfo_reqwidth(), self.winfo_width())
        height = self.body.winfo_reqheight()
        self.itemconfigure(self.frame, width=width)
        self.configure(scrollregion=(0, 0, width, height))
        if height > self.winfo_height():
            self.scroll.place(relx=1, x=-self.ui.px(4), anchor="ne", relheight=1, width=self.ui.px(11))
        else:
            self.scroll.place_forget()
            self.yview_moveto(0)
        if width > self.winfo_width():
            self.across.place(rely=1, anchor="sw", relwidth=1, height=self.ui.px(9))
        else:
            self.across.place_forget()
            self.xview_moveto(0)

    def fit(self):
        root, p = self.ui.root, self.ui.px
        root.update_idletasks()
        chrome = root.winfo_reqheight() - self.winfo_reqheight()
        self.configure(width=min(max(p(924), self.body.winfo_reqwidth()), root.winfo_screenwidth() - p(32)),
                       height=min(max(p(574), self.body.winfo_reqheight()), max(p(140), root.winfo_screenheight() - p(96) - chrome)))
        self.layout()
        root.update_idletasks()


def install_cursors(root):
    """Use Echo's fingertip in the SDK, keeping the native text insertion cursor."""
    suffix = {"darwin": "-mac.cur", "win32": ".cur"}.get(sys.platform)
    if suffix:
        # Tk expects a Tcl list, even for a single path containing spaces.
        pointer = ("@" + (BRAND / ("echo" + suffix)).as_posix(),)
        select = ("@" + (BRAND / ("echo-select" + suffix)).as_posix(),)
        try:
            # Load both before assigning the selection cursor to child widgets.
            root.configure(cursor=select)
            root.configure(cursor=pointer)
            return pointer, select
        except tk.TclError:
            pass  # The window remains usable if native cursors cannot load.
    root.configure(cursor="arrow")
    return "arrow", "hand2"


class Theme:
    def __init__(self, root):
        self.root = root
        self.scale = max(1, float(root.tk.call("tk", "scaling")) / 1.3333) if sys.platform == "win32" else 1
        self.compact = root.winfo_screenheight() < self.px(680)
        self.compact_home = root.winfo_screenheight() < self.px(820)
        self.face = {"darwin": "Helvetica Neue", "win32": "Segoe UI"}.get(sys.platform, "DejaVu Sans")
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.images = []
        if sys.platform == "darwin":
            self.dialog_corner = self.tile(PAPER, 11, DIALOG_BORDER, DIALOG_BORDER)
        self.pointer, self.select = install_cursors(root)
        root.option_add("*Toplevel.cursor", self.pointer)
        root.option_add("*TCombobox.cursor", self.select)
        self.small = tk.PhotoImage(master=root, file=str(BRAND / "tray.png"))
        self.icon = tk.PhotoImage(master=root, file=str(BRAND / "wordbricks.png"))
        if tk.TkVersion >= 9 and "nsimage" in root.tk.call("image", "types"):
            self.logo = tk.Image("nsimage", master=root, **{
                "as": "file", "source": str(BRAND / "sdk.png"), "width": 54, "height": 54})
        elif self.scale > 1.2:
            # Tk's SVG renderer ignores the logo's clipping mask and gradients.
            self.logo = tk.PhotoImage(master=root, file=str(BRAND / "ui" / "sdk-64.png"))
        else:
            self.logo = self.icon
        if tk.TkVersion >= 9:
            off, on = [vector(root, name, self.px(20), self.px(16), tile=True) for name in ("box", "checked")]
            self.images.extend((off, on))
            purple = vector(root, "checked-content", self.px(20), self.px(16), tile=True)
            self.images.append(purple)
            self.style.element_create("Content.indicator", "image", off, ("selected", purple),
                                      width=self.px(20), height=self.px(16), sticky="")
            self.style.element_create("SDK.indicator", "image", off, ("selected", on),
                                      width=self.px(20), height=self.px(16), sticky="")
            self.style.layout("SDK.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("SDK.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"})]})]})])
        for name, background, color, hover, pressed in (
                ("Action", PRIMARY, PAPER, "#26488f", "#1f3674"),
                ("Outline", PAPER, PRIMARY, CLOUD, SOFT),
                ("Language", "#f1f6ff", PRIMARY, CLOUD, SOFT),
                ("Light", CLOUD, INK, "#dceaff", "#c8ddff"),
                ("Soft", SOFT, INK, BORDER, "#b4cff7"),
                ("Help", CLOUD, INK, SOFT, BORDER),
                ("Info", PAPER, INK, SOFT, BORDER),
                ("Update", PRIMARY, PAPER, "#26488f", "#1f3674"),
                ("Start", PRIMARY, PAPER, "#26488f", "#1f3674"),
                ("Link", PAPER, PRIMARY, CLOUD, SOFT),
                ("Quiet", "#223d6a", PAPER, "#304f84", "#365fae"),
                ("Credit", PAGE, "#cbdbf4", "#304f84", "#365fae"),
                ("Footer", CLOUD, INK, SOFT, BORDER)):
            self._button(name, background, color, hover, pressed)
        # Draw just the chevron over the shared surface. The native clam arrow
        # paints its own rectangular background, including on rounded corners.
        size = self.px(16)
        arrow = tk.PhotoImage(master=root, width=size, height=size)
        for x in range(size):
            for y in range(size):
                dx = abs((x + .5) * 16 / size - 8)
                if dx < 5 and abs((y + .5) * 16 / size - 10 + dx * .85) < 1.15:
                    arrow.put(PRIMARY, (x, y))
        self.images.append(arrow)
        self.style.element_create("W.downarrow", "image", arrow)
        for style, surround in (("W.TCombobox", PAPER), ("Effort.TCombobox", PAPER)):
            self._selector(style, surround)
        root.option_add("*TCombobox*Listbox.font", self.font(14))
        for option, value in (("background", PAPER), ("foreground", INK), ("selectBackground", SOFT),
                              ("selectForeground", INK), ("highlightThickness", 0), ("relief", "flat")):
            root.option_add("*TCombobox*Listbox." + option, value)

    def _selector(self, style, surround):
        element = style + ".selector"
        field = PAPER
        self.style.element_create(element, "image", self.tile(field, 9, surround, BORDER),
                                  ("disabled", self.tile("#e7edf5", 9, surround)),
                                  ("pressed", self.tile(BORDER, 9, surround)),
                                  ("focus", self.tile(SOFT, 9, surround, PRIMARY, 2)),
                                  ("active", self.tile(SOFT, 9, surround)),
                                  padding=self.px(9), **self.tile_options(9))
        self.style.layout(style, [(element, {"sticky": "nswe", "children": [
            ("W.downarrow", {"side": "right", "sticky": ""}),
            ("Combobox.textarea", {"sticky": "nswe"})]})])
        self.style.configure(style, foreground=INK, selectforeground=INK,
                             bordercolor=BORDER, padding=self.px(9))
        fill = [("disabled", "#e7edf5"), ("pressed", BORDER), ("active", SOFT),
                ("focus", SOFT), ("readonly", field)]
        self.style.map(style, fieldbackground=fill, selectbackground=fill, background=fill,
                       selectforeground=[("readonly", INK)], foreground=[("disabled", MUTED), ("readonly", INK)])

    def px(self, n):
        return round(n * self.scale)

    def font(self, size, bold=False):
        return (self.face, -self.px(size), "bold" if bold else "normal")

    def tile_options(self, radius):
        # Keep the original minimum geometry even when the source texture is larger.
        r = self.px(radius)
        return dict(border=r, width=2*r+1, height=2*r+1, sticky="nswe")

    def tile(self, fill, radius, surround, stroke=None, thickness=1):
        r = self.px(radius)
        # ttk tiles (rather than stretches) the center and edges on each expose.
        # A 1px center can require thousands of image draws for a single button.
        n = 2*r + 32
        pic = tk.PhotoImage(master=self.root, width=n, height=n)
        inset = self.px(thickness) if stroke else 0
        pic.put(stroke or fill, to=(0, 0, n, n))
        if inset:
            pic.put(fill, to=(inset, inset, n-inset, n-inset))
        # Use concentric arcs for the inner and outer edges. Painting separate
        # masks can overwrite the antialiasing on one-pixel outlines.
        for y in range(r):
            for x in range(r):
                distance = r - ((r-x-.5)**2 + (r-y-.5)**2)**.5
                if distance >= inset + .5:
                    continue
                shade = blend(stroke or fill, surround, coverage(distance))
                if inset:
                    shade = blend(fill, shade, coverage(distance-inset))
                for u in (x, n-1-x):
                    for v in (y, n-1-y):
                        pic.put(shade, (u, v))
        self.images.append(pic)
        return pic

    def _button(self, name, bg, fg, hover, pressed):
        style = self.style
        small = name in ("Quiet", "Link", "Credit")
        help_icon = name in ("Help", "Info")
        radius = 14 if help_icon else 10
        surround = {"Quiet": PAGE, "Credit": PAGE, "Update": PAGE, "Footer": CLOUD, "Start": CLOUD, "Info": CLOUD}.get(name, PAPER)
        edge = {"Quiet": "#8aabdb", "Light": BORDER, "Outline": BORDER, "Language": "#668ad6", "Footer": "#adbfdf"}.get(name)
        focus = "#94eeff" if name in ("Quiet", "Update", "Credit") else "#10285b" if name in ("Action", "Start") else PRIMARY
        style.element_create(name, "image", self.tile(bg, radius, surround, edge),
                             ("disabled", self.tile("#e7edf5", radius, surround)),
                             ("pressed", self.tile(pressed, radius, surround, edge)),
                             ("focus", self.tile(bg, radius, surround, focus, 2)),
                             ("active", self.tile(hover, radius, surround, edge)),
                             padding=0, **self.tile_options(radius))
        button = name + ".TButton"
        style.layout(button, [(name, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        space = (10, 8) if small else (10, 10)
        style.configure(button, foreground=fg, font=self.font(13 if small else 14, not small),
                        anchor="center", width=0, padding=0 if help_icon else tuple(map(self.px, space)))
        style.map(button, foreground=[("disabled", "#718399"), ("!disabled", fg)])

    def button(self, parent, text, command, kind="Light"):
        return ttk.Button(parent, text=text, command=command, style=kind+".TButton", cursor=self.select)

    def switch_style(self):
        """A native focusable checkbutton with a sliding indicator on all Tk versions."""
        p = self.px
        def thumb(enabled, track, focus=False):
            w, h = p(42), p(24)
            margin = p(3)
            image = tk.PhotoImage(master=self.root, width=w+2*margin, height=h+2*margin)
            center = w-h/2 if enabled else h/2
            rows = []
            for y in range(-margin, h+margin):
                dy = y+.5-h/2
                row = []
                for x in range(-margin, w+margin):
                    dx = max(h/2-x-.5, 0, x+.5-w+h/2)
                    dot = (x+.5-center)**2 + dy**2
                    # One pixel of coverage on both the capsule and the moving thumb.
                    outer = h/2 - (dx*dx + dy*dy)**.5
                    inner = dot**.5 - (h/2-p(3))
                    if focus and outer < -.5:
                        ring = min(outer + margin, -outer - p(1))
                        row.append(blend(PRIMARY, PAPER, coverage(ring)))
                    else:
                        row.append(blend(track, PAPER, coverage(min(outer, inner))))
                rows.append("{"+" ".join(row)+"}")
            image.put(" ".join(rows))
            self.images.append(image)
            return image
        self.style.element_create("Switch.track", "image", thumb(False, "#859bbc"),
                                  ("disabled", thumb(False, BORDER)),
                                  ("selected", "focus", thumb(True, PRIMARY, focus=True)),
                                  ("focus", thumb(False, "#859bbc", focus=True)),
                                  ("selected", "active", thumb(True, INK)),
                                  ("selected", thumb(True, PRIMARY)), ("active", thumb(False, MUTED)))
        self.style.layout("Row.SDK.TCheckbutton", [("Switch.track", {"sticky": ""})])

    def module_styles(self):
        """Whole-card checkboxes share native mouse, Space and tab behaviour."""
        p, style = self.px, self.style
        frame = "Module.surface"
        radius = 12
        style.element_create(frame, "image", self.tile(PAPER, radius, PAPER, BORDER),
                             ("pressed", self.tile("#d4e4ff", radius, PAPER, PRIMARY)),
                             ("selected", "focus", "active", self.tile("#dfebff", radius, PAPER, PRIMARY, 2)),
                             ("focus", "active", self.tile("#f5f8ff", radius, PAPER, PRIMARY, 2)),
                             ("selected", "focus", self.tile("#e8f0ff", radius, PAPER, PRIMARY, 2)),
                             ("focus", self.tile(PAPER, radius, PAPER, PRIMARY, 2)),
                             ("selected", "active", self.tile("#dfebff", radius, PAPER, PRIMARY)),
                             ("selected", self.tile("#edf3fc", radius, PAPER, "#6488cf")),
                             ("active", self.tile("#f5f8ff", radius, PAPER, "#88a6d8")),
                             padding=0, **self.tile_options(radius))
        indicator = "SDK.indicator" if tk.TkVersion >= 9 else "Checkbutton.indicator"
        self.module_marks = {name: vector(self.root, name, p(42), p(42)) for name in ("interface", "content")}
        style.layout("Option.SDK.TCheckbutton", [(frame, {"sticky":"nswe", "children":[
            ("Checkbutton.padding", {"sticky":"nswe", "children":[
                (indicator, {"side":"left", "sticky":""}),
                ("Checkbutton.label", {"sticky":"w"})]})]})])
        style.configure("Option.SDK.TCheckbutton", font=self.font(14, True), foreground=INK,
                        padding=(p(12), p(11)), width=0, anchor="w")
        style.layout("Card.TCheckbutton", [(frame, {"sticky":"nswe", "children":[
            ("Checkbutton.padding", {"sticky":"nswe", "children":[
                (indicator, {"side":"top", "sticky":"e"}),
                ("Checkbutton.label", {"sticky":""})]})]})])
        style.configure("Card.TCheckbutton", font=self.font(18, True), foreground=INK,
                        padding=(p(14), p(13), p(10), p(24)), width=0, anchor="center")

    def dialogue(self, parent, title):
        p = self.px
        edge = p(1)
        win = tk.Toplevel(parent, bg=DIALOG_BORDER)
        win.title("WordBricks SDK — " + title)
        win.transient(parent)
        body = tk.Frame(win, bg=PAPER, padx=p(22) - edge, pady=p(10 if self.compact else 18) - edge)
        body.pack(fill="both", expand=True, padx=edge, pady=edge)
        if sys.platform == "darwin":
            # Follow Aqua's rounded lower corners without moving the content.
            for anchor, x in (("sw", 0), ("se", 1)):
                corner = tk.Label(win, image=self.dialog_corner, anchor=anchor, padx=0, pady=0,
                                  bd=0, highlightthickness=0)
                corner.place(relx=x, rely=1, anchor=anchor, width=p(11), height=p(11))
        self.label(body, title, 20, INK, True).pack(anchor="w")
        self.divider(body, 9 if self.compact else 14)
        win.bind("<Escape>", lambda _: win.destroy())
        return win, body

    def update_notice(self, version, name, show, dismiss, t):
        p = self.px
        win = tk.Toplevel(self.root, bg=BORDER)
        win.withdraw()
        win.title("WordBricks SDK")
        win.overrideredirect(True)
        body = tk.Frame(win, bg=PAPER, padx=p(16), pady=p(14))
        body.pack(padx=p(1), pady=p(1))
        header = tk.Frame(body, bg=PAPER)
        header.pack(fill="x")
        self.label(header, image=self.small).pack(side="left", padx=(0, p(7)))
        self.label(header, f"WordBricks SDK {version}", 13, MUTED).pack(side="left")
        self.label(body, t("askAgent", name=name), 15, INK, True).pack(
            anchor="w", pady=(p(10), p(4)))
        self.label(body, t("reconfirm"), 13, MUTED).pack(anchor="w")
        row = tk.Frame(body, bg=PAPER)
        row.pack(fill="x", pady=(p(12), 0))
        self.button(row, t("openNow"), show, "Action").pack(side="right")
        self.button(row, t("later"), dismiss, "Soft").pack(side="right", padx=p(8))
        win.protocol("WM_DELETE_WINDOW", dismiss)
        win.bind("<Escape>", lambda _: dismiss())
        win.update_idletasks()
        x = max(0, win.winfo_screenwidth() - win.winfo_reqwidth() - p(18))
        y = p(48) if sys.platform == "darwin" else max(0, win.winfo_screenheight() - win.winfo_reqheight() - p(72))
        win.geometry(f"+{x}+{y}")
        win.attributes("-topmost", True)
        win.deiconify()
        return win

    def fit(self, win, width=0):
        win.update_idletasks()
        win.minsize(max(self.px(width), win.winfo_reqwidth()), win.winfo_reqheight())

    def cancel(self, row, win, gap=0, width=12):
        cancel = self.button(row, getattr(self, "cancel_title", "Отмена"), win.destroy)
        cancel.configure(width=width)
        cancel.pack(side="right", padx=(0, self.px(gap)))
        return cancel

    def form_actions(self, row, win, text, command):
        submit = self.button(row, text, command, "Action")
        width = max(12, len(text))
        submit.configure(width=width)
        submit.pack(side="right")
        self.cancel(row, win, 8, width)
        return submit

    def divider(self, parent, gap=14):
        line = tk.Frame(parent, height=self.px(1), bg=BORDER)
        line.pack(fill="x", pady=self.px(gap))
        return line

    def label(self, parent, text="", size=14, color=INK, bold=False, **kw):
        return tk.Label(parent, text=text, font=self.font(size, bold), fg=color, bg=parent["bg"],
                        padx=0, pady=0, bd=0, anchor="w", **kw)

    def card(self, parent, gap=14, *, fill=PAPER, inset=(22, 18), radius=17, expand=False, stroke=None):
        shell = tk.Frame(parent, bg=parent["bg"])
        shell.pack(fill="both" if expand else "x", expand=expand, pady=(0, self.px(gap)))
        # Share the button mask and its antialiasing across resizable panels.
        name = f"Card{radius}{fill}{stroke or ''}{parent['bg']}"
        style = name + ".TFrame"
        if name not in self.style.element_names():
            self.style.element_create(name, "image", self.tile(fill, radius, parent["bg"], stroke),
                                      padding=0, **self.tile_options(radius))
            self.style.layout(style, [(name, {"sticky": "nswe"})])
        ttk.Frame(shell, style=style).place(relwidth=1, relheight=1)
        body = tk.Frame(shell, bg=fill)
        body.pack(fill="both", expand=True, padx=self.px(inset[0]), pady=self.px(inset[1]))
        return body


def language_flag(parent, code, width):
    """Small inline language markers, including on Tk builds without emoji fonts."""
    height = round(width*2/3)
    if tk.TkVersion >= 9 and code in ("ru", "fr", "en", "de", "uz", "ja", "kk"):
        return vector(parent, code, width, height)
    image = tk.PhotoImage(master=parent, width=width, height=height)
    def pixel(x,y):
        if code == "zh-Hans":
            stars = ((.17,.25,.13),(.33,.08,.042),(.4,.19,.042),(.4,.33,.042),(.33,.45,.042))
            return "#ffde00" if any(((x-u)*1.5)**2+(y-v)**2 <= r*r for u,v,r in stars) else "#de2910"
        if code == "kk":
            sun = ((x-.54)*1.5)**2 + (y-.4)**2 < .042
            wings = abs(x-.54) < .29 and abs(y-.74+.56*abs(x-.54)) < .052
            return "#ffdd34" if sun or wings or .06<x<.14 else "#00aeca"
        if code == "ja":
            if min(x,1-x) < 1/24 or min(y,1-y) < 1/16:
                return "#bac9de"
            return "#bc002d" if ((x-.5)*1.5)**2+(y-.5)**2 <= .09 else "#ffffff"
        if code == "ru":
            return ("#ffffff","#164bad","#dd3344")[int(y*3)]
        if code == "fr":
            return ("#183e91","#ffffff","#ef374d")[int(x*3)]
        if code == "de":
            return ("#20222a","#de2137","#ffce00")[int(y*3)]
        if code == "en":
            u,v = abs(x-.5),abs(y-.5)
            if u < .065 or v < .1:
                return "#cb1537"
            if u < .11 or v < .16:
                return "#ffffff"
            return "#cb1537" if abs(u-v)<.042 else "#ffffff" if abs(u-v)<.095 else "#183e91"
        if code == "uz":
            if min(abs(y-1/3),abs(y-2/3)) < .024:
                return "#db2a3e"
            if y < 1/3:
                if ((x-.124)**2+((y-.165)*.67)**2 < .0064 and
                        (x-.159)**2+((y-.165)*.67)**2 > .005):
                    return "#ffffff"
                if .22 < x < .45 and int(21*x)%2 and int(17*y)%2:
                    return "#ffffff"
                return "#0099b5"
            return "#ffffff" if y < 2/3 else "#19a04c"
        return BORDER
    image.put(" ".join("{"+" ".join(pixel((x+.5)/width,(y+.5)/height)
                       for x in range(width))+"}" for y in range(height)))
    return image
