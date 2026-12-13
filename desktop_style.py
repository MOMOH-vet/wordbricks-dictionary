"""Shared desktop styling. Use Tk controls with native focus and keyboard bindings."""
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk

# Shared with WordBricks PearlControlMaterial and sapphire background.
PAGE = "#14264b"
PAPER = "#feffff"
INK = "#122d62"
MUTED = "#425d8d"
PRIMARY = "#426fc4"
SOFT = "#dcefff"
CLOUD = "#edf4ff"
BORDER = "#c7d6ed"
RED = "#a12136"


def rounded_edges(n, radius):
    """Return the coverage of edge pixels for a rounded square control."""
    for y in range(radius):
        for x in range(radius):
            inside = sum((radius-x-(i+.5)/8)**2 + (radius-y-(j+.5)/8)**2 <= radius**2
                         for i in range(8) for j in range(8))
            if inside != 64:
                for u in (x, n-1-x):
                    for v in (y, n-1-y):
                        yield u, v, inside / 64


def rounded_icon(root, source):
    # Clip the display object only. The official square artwork stays intact.
    image = tk.PhotoImage(master=root, file=str(source))
    for x, y, coverage in rounded_edges(image.width(), round(image.width()*.23)):
        if tk.TkVersion >= 9:
            root.tk.call(image, "transparency", "set", x, y, round(255*coverage), "-alpha")
        else:
            image.transparency_set(x, y, coverage < .5)
    return image


class Theme:
    def __init__(self, root):
        self.root = root
        self.scale = max(1, float(root.tk.call("tk", "scaling")) / 1.3333) if sys.platform == "win32" else 1
        self.face = {"darwin": "Helvetica Neue", "win32": "Segoe UI"}.get(sys.platform, "DejaVu Sans")
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.images = []
        brand = Path(__file__).resolve().parent / "brand"
        # Native cursor files use Echo's fingertip as the click point. Leave
        # entry and text widgets on their platform text-insertion cursor.
        self.pointer = "arrow"
        self.select = "hand2"
        if sys.platform in ("darwin", "win32"):
            def cursor(name):
                suffix = "-mac.cur" if sys.platform == "darwin" else ".cur"
                path = "@" + (brand / (name + suffix)).as_posix()
                return (path,) if sys.platform == "win32" else path
            try:
                root.configure(cursor=cursor("echo-select"))
                root.configure(cursor=cursor("echo"))
                self.pointer, self.select = cursor("echo"), cursor("echo-select")
            except tk.TclError:
                root.configure(cursor=self.pointer)
        root.option_add("*Toplevel.cursor", self.pointer)
        root.option_add("*TCombobox.cursor", self.select)
        self.small = rounded_icon(root, brand / "tray.png")
        self.icon = rounded_icon(root, brand / "wordbricks.png")
        if tk.TkVersion >= 9 and "nsimage" in root.tk.call("image", "types"):
            # Let AppKit render the higher-resolution source at Retina density.
            self.logo = tk.Image("nsimage", master=root, **{
                "as": "file", "source": str(brand / "icon.png"), "width": 48, "height": 48, "radius": 11})
        else:
            self.logo = self.icon
        for name, background, color, hover, pressed in (
                ("Action", PRIMARY, PAPER, "#365fae", "#2a4187"),
                ("Light", CLOUD, INK, SOFT, BORDER),
                ("Soft", SOFT, INK, BORDER, "#b4cff7"),
                ("Quiet", PAGE, CLOUD, "#2a4187", "#365fae")):
            self._button(name, background, color, hover, pressed)
        self.style.element_create("selector", "image", self.tile(CLOUD, 8, PAPER),
                                  ("active", self.tile(SOFT, 8, PAPER)), border=self.px(8), sticky="nswe")
        self.style.layout("W.TCombobox", [("selector", {"sticky": "nswe", "children": [
            ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
            ("Combobox.padding", {"sticky": "nswe", "children": [
                ("Combobox.textarea", {"sticky": "nswe"})]})]})])
        self.style.configure("W.TCombobox", padding=self.px(4), foreground=INK, bordercolor=CLOUD,
                             arrowcolor=PRIMARY, background=CLOUD, lightcolor=CLOUD, darkcolor=CLOUD, arrowsize=self.px(13))
        self.style.map("W.TCombobox", fieldbackground=[("readonly", CLOUD)],
                       selectbackground=[("readonly", CLOUD)], selectforeground=[("readonly", INK)], background=[("active", SOFT), ("readonly", CLOUD)])
        root.option_add("*TCombobox*Listbox.font", self.font(13))

    def px(self, n):
        return round(n * self.scale)

    def font(self, size, bold=False):
        return (self.face, -self.px(size), "bold" if bold else "normal")

    def tile(self, fill, radius, surround):
        r = self.px(radius)
        n = 2*r + 1
        pic = tk.PhotoImage(master=self.root, width=n, height=n)
        # A stretched center leaves the four corners at native resolution.
        # Blend edge pixels with the actual parent instead of the gray OS theme.
        pic.put(fill, to=(0, 0, n, n))
        front = bytes.fromhex(fill[1:])
        back = bytes.fromhex(surround[1:])
        for x, y, coverage in rounded_edges(n, r):
            shade = bytes(round(a*coverage + b*(1-coverage)) for a, b in zip(front, back))
            pic.put("#" + shade.hex(), (x, y))
        self.images.append(pic)
        return pic

    def _button(self, name, bg, fg, hover, pressed):
        style = self.style
        small = name == "Quiet"
        def tile(fill):
            return self.tile(fill, 8, PAGE if small else PAPER)
        style.element_create(name, "image", tile(bg), ("disabled", tile("#e7edf5")),
                             ("pressed", tile(pressed)), ("active", tile(hover)),
                             ("focus", tile(pressed)), border=self.px(8), sticky="nswe")
        button = name + ".TButton"
        style.layout(button, [(name, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        style.configure(button, foreground=fg, font=self.font(13 if small else 14, not small),
                        anchor="center", width=0, padding=(self.px(5 if small else 10), self.px(1 if small else 4)))
        style.map(button, foreground=[("disabled", "#82919a"), ("!disabled", fg)])

    def button(self, parent, text, command, kind="Light"):
        return ttk.Button(parent, text=text, command=command, style=kind+".TButton", cursor=self.select)

    def label(self, parent, text="", size=14, color=INK, bold=False, **kw):
        return tk.Label(parent, text=text, font=self.font(size, bold), fg=color, bg=parent["bg"],
                        padx=0, pady=0, bd=0, anchor="w", **kw)

    def card(self, parent, gap=14):
        radius = self.px(18)
        shell = tk.Frame(parent, bg=PAGE)
        shell.pack(fill="x", pady=(0, self.px(gap)))
        background = tk.Canvas(shell, bg=PAGE, highlightthickness=0, bd=0)
        background.place(relwidth=1, relheight=1)

        def draw(event):
            w, h = event.width, event.height
            background.delete("all")
            for x in (0, w-2*radius):
                for y in (0, h-2*radius):
                    background.create_oval(x, y, x+2*radius, y+2*radius, outline="", fill=PAPER)
            background.create_rectangle(radius, 0, w-radius, h, outline="", fill=PAPER)
            background.create_rectangle(0, radius, w, h-radius, outline="", fill=PAPER)

        background.bind("<Configure>", draw)
        body = tk.Frame(shell, bg=PAPER)
        body.pack(fill="both", expand=True, padx=self.px(24), pady=self.px(20))
        return body


def language_flag(parent, code, width):
    """Small inline language markers, including on Tk builds without emoji fonts."""
    height = round(width*2/3)
    image = tk.PhotoImage(master=parent, width=width, height=height)
    def pixel(x,y):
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
