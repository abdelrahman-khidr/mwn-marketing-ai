"""Smooth shapes for the main window (2.9.70).

Tk draws rounded corners and circles with jagged edges. The shapes here are drawn
four times too large with Pillow and scaled down, so their edges are clean. The
same pictures dress the ttk controls: ttk stretches their middle and keeps their
corners. Every color comes from the theme.
"""

from __future__ import annotations

import math
from collections import OrderedDict

from PIL import Image, ImageChops, ImageDraw, ImageTk

FINE = 4  # drawn this many times too large


def _hollow(size, radius, inset=0):
    """A mask of a rounded box, ``inset`` pixels smaller on every side."""
    width, height = size[0] * FINE, size[1] * FINE
    mask = Image.new("L", (width, height), 0)
    edge = inset * FINE
    if min(width, height) - 1 - edge < edge:
        return Image.new("L", size, 0)  # nothing is left inside
    ImageDraw.Draw(mask).rounded_rectangle(
        (edge, edge, width - 1 - edge, height - 1 - edge),
        max(0, radius - inset) * FINE,
        fill=255,
    )
    return mask.resize(size, Image.Resampling.BOX)


def box_image(size, radius, fill, outline="", line=1):
    """A rounded box; see-through where ``fill`` is empty and outside its corners."""
    radius = min(radius, size[0] / 2, size[1] / 2)
    whole = _hollow(size, radius)
    if not outline:
        made = Image.new("RGBA", size, fill)
        made.putalpha(whole)
        return made
    inside = _hollow(size, radius, line)
    if fill:
        made = Image.new("RGBA", size, outline)
        made.paste(Image.new("RGBA", size, fill), (0, 0), inside)
        made.putalpha(whole)
        return made
    made = Image.new("RGBA", size, outline)
    made.putalpha(ImageChops.subtract(whole, inside))
    return made


def stroke_image(size, points, color, width):
    """Joined lines through ``points`` (0 to 1 across ``size``), with round ends."""
    big = Image.new("L", (size * FINE, size * FINE), 0)
    draw = ImageDraw.Draw(big)
    spots = [(x * size * FINE, y * size * FINE) for x, y in points]
    draw.line(spots, fill=255, width=int(width * FINE), joint="curve")
    half = width * FINE / 2
    for x, y in spots:
        draw.ellipse((x - half, y - half, x + half, y + half), fill=255)
    made = Image.new("RGBA", (size, size), color)
    made.putalpha(big.resize((size, size), Image.Resampling.BOX))
    return made


TICK = ((0.27, 0.52), (0.43, 0.68), (0.74, 0.34))
CHEVRON = ((0.25, 0.4), (0.5, 0.64), (0.75, 0.4))
CHEVRONS = {
    "▾": CHEVRON,
    "▴": tuple((x, 1 - y) for x, y in CHEVRON),
    "▸": tuple((y, x) for x, y in CHEVRON),
    "◂": tuple((1 - y, x) for x, y in CHEVRON),
}


def sky_image(name, size, color):
    """The outline of a "moon" or a "sun", for the Dark/Light switch."""
    big = size * 8
    line = big * 0.085
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)

    def disc(x, y, radius, value):
        x, y, radius = x * big, y * big, radius * big
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=value)

    if name == "moon":
        # A disc with a second one bitten out; the same again, smaller by the
        # line's width, leaves the outline.
        thick = line / big
        disc(0.47, 0.53, 0.40, 255)
        disc(0.70, 0.30, 0.33, 0)
        inner = Image.new("L", (big, big), 0)
        whole, draw = draw, ImageDraw.Draw(inner)
        disc(0.47, 0.53, 0.40 - thick, 255)
        disc(0.70, 0.30, 0.33 + thick, 0)
        draw = whole
        mask = ImageChops.subtract(mask, inner)
    else:
        disc(0.5, 0.5, 0.20, 255)
        disc(0.5, 0.5, 0.20 - line / big, 0)
        for step in range(8):
            x, y = math.cos(step * math.pi / 4), math.sin(step * math.pi / 4)
            ends = [(big * (0.5 + x * far), big * (0.5 + y * far)) for far in (0.33, 0.42)]
            draw.line(ends, fill=255, width=round(line))
            for end in ends:
                disc(end[0] / big, end[1] / big, line / big / 2, 255)
    made = Image.new("RGBA", (size, size), color)
    made.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return made


class Shapes:
    """Makes Tk pictures and keeps the ones used lately. Tk drops a picture that
    nothing refers to, so whoever shows one keeps it as well."""

    def __init__(self, keep=300):
        self.keep = keep
        self.made: OrderedDict = OrderedDict()
        self.always = []  # the ttk controls' pictures

    def _get(self, key, make):
        if key in self.made:
            self.made.move_to_end(key)
            return self.made[key]
        photo = self.made[key] = ImageTk.PhotoImage(make())
        while len(self.made) > self.keep:
            self.made.popitem(last=False)
        return photo

    def box(self, width, height, radius, fill="", outline="", line=1):
        size = (max(1, int(width)), max(1, int(height)))
        return self._get(
            ("box", size, radius, fill, outline, line),
            lambda: box_image(size, radius, fill, outline, line),
        )

    def dot(self, size, color):
        return self.box(size, size, size / 2, color)

    def tick(self, size, color, width):
        return self._get(
            ("tick", size, color, width), lambda: stroke_image(size, TICK, color, width)
        )

    def chevron(self, size, color, width, sign="▾"):
        return self._get(
            ("chevron", size, color, width, sign),
            lambda: stroke_image(size, CHEVRONS[sign], color, width),
        )

    def icon(self, path, size, color):
        """A one-color picture file in ``color``."""

        def make():
            with Image.open(path) as opened:
                mask = opened.convert("RGBA").getchannel("A")
            made = Image.new("RGBA", (size, size), color)
            made.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
            return made

        return self._get(("icon", str(path), size, color), make)

    def sky(self, name, size, color):
        return self._get(("sky", name, size, color), lambda: sky_image(name, size, color))

    def blank(self, size, radius, fill, path, icon, color):
        """A rounded box with a small icon in it, where there is no picture."""

        def make():
            made = box_image(size, radius, fill)
            with Image.open(path) as opened:
                mask = opened.convert("RGBA").getchannel("A")
            mask = mask.resize((icon, icon), Image.Resampling.LANCZOS)
            place = ((size[0] - icon) // 2, (size[1] - icon) // 2)
            made.paste(Image.new("RGBA", mask.size, color), place, mask)
            return made

        return self._get(("blank", size, radius, fill, str(path), icon, color), make)

    def picture(self, path, size, radius):
        """A picture file, ``size`` wide and high, with rounded corners."""
        with Image.open(path) as opened:
            made = opened.convert("RGBA")
        return self.rounded(made.resize((size, size), Image.Resampling.LANCZOS), radius)

    @staticmethod
    def rounded(picture, radius):
        """``picture`` with rounded corners, as a Tk picture."""
        made = picture.convert("RGBA")
        made.putalpha(ImageChops.multiply(made.getchannel("A"), _hollow(made.size, radius)))
        return ImageTk.PhotoImage(made)

    # ---------- ttk ----------
    def dress(self, style, t, px):
        """Create the rounded ttk styles, once per window."""

        def photo(image):
            made = ImageTk.PhotoImage(image)
            self.always.append(made)
            return made

        def nine(radius, fill, outline="", line=1):
            side = 2 * radius + px(40)
            return photo(box_image((side, side), radius, fill, outline, line))

        def steady(name, back):
            """Keep what shows behind the round corners the same in every state:
            ttk's own theme turns it pale under the mouse."""
            style.map(name, background=[("disabled", back), ("active", back)])

        def surface(name, back, radius, fill, outline="", *states):
            style.element_create(
                f"{name}.box",
                "image",
                nine(radius, fill, outline),
                *states,
                border=radius,
                sticky="nswe",
            )
            style.layout(f"{name}.TFrame", [(f"{name}.box", {"sticky": "nswe"})])
            style.configure(f"{name}.TFrame", background=back, borderwidth=0, padding=0)
            steady(f"{name}.TFrame", back)

        bg, surf, surf2 = t["bg"], t["surf"], t["surf2"]
        big, small = px(14), px(10)
        surface(
            "Card", bg, big, surf, t["card_border"], ("active", nine(big, surf, t["accent"]))
        )
        surface("Inset", surf, small, surf2)
        surface("Track", bg, small, surf2)
        surface("Notice", bg, small, t["notice_bg"], t["notice_border"])
        focused = nine(small, surf2, t["accent"], 2)
        surface("Field", surf, small, surf2, t["border"], ("focus", focused))

        style.element_create(
            "Field.combo",
            "image",
            nine(small, surf2, t["border"]),
            ("disabled", nine(small, t["btn_disabled_secondary"], t["card_border"])),
            ("focus", focused),
            ("active", nine(small, t["btn_secondary_hover"], t["dim"])),
            border=small,
            padding=(px(11), px(6), px(8), px(6)),
            width=px(40),
            height=px(34),
            sticky="nswe",
        )
        style.element_create(
            "Chevron.downarrow",
            "image",
            photo(stroke_image(px(16), CHEVRON, t["muted"], px(2) * 0.8)),
            ("disabled", photo(stroke_image(px(16), CHEVRON, t["disabled_fg"], px(2) * 0.8))),
            sticky="",
        )
        text = ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
            ("Combobox.textarea", {"sticky": "nswe"})]})  # fmt: skip
        style.layout(
            "Dark.TCombobox",
            [("Field.combo", {"sticky": "nswe", "children": [
                ("Chevron.downarrow", {"side": "right", "sticky": ""}), text]})],
        )  # fmt: skip

        side, gap = px(18), px(9)

        def tick_box(fill, outline, tick="", line=1):
            made = Image.new("RGBA", (side + gap, side), (0, 0, 0, 0))
            made.paste(box_image((side, side), px(5), fill, outline, line), (0, 0))
            if tick:
                mark = stroke_image(side, TICK, tick, px(2))
                made.paste(mark, (0, 0), mark)
            return photo(made)

        on = t["accent"]
        style.element_create(
            "Tick.indicator",
            "image",
            tick_box(surf2, t["dim"]),
            ("disabled selected", tick_box(t["btn_disabled_primary"], "", t["disabled_fg"])),
            ("disabled", tick_box(t["btn_disabled_secondary"], t["divider"])),
            ("focus selected", tick_box(on, t["fg"], t["on_accent"])),
            ("active selected", tick_box(t["accent_h"], "", t["on_accent"])),
            ("selected", tick_box(on, "", t["on_accent"])),
            ("focus", tick_box(surf2, on, line=2)),
            ("active", tick_box(t["btn_secondary_hover"], t["muted"])),
            sticky="",
        )
        style.layout(
            "Dark.TCheckbutton",
            [("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("Tick.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})],
        )  # fmt: skip
        style.configure(
            "Dark.TCheckbutton", background=surf, foreground=t["fg"], padding=(0, px(3))
        )
        style.map(
            "Dark.TCheckbutton",
            background=[("disabled", surf), ("active", surf)],
            foreground=[("disabled", t["disabled_fg"])],
        )

        # Scroll bars: a slim thumb on the surface behind it, gone when all fits.
        wide = px(12)

        def thumb(color):
            made = Image.new("RGBA", (wide, px(40)), (0, 0, 0, 0))
            if color:
                slim = px(6)
                part = box_image((slim, px(36)), slim / 2, color)
                made.paste(part, ((wide - slim) // 2, px(2)))
            return photo(made)

        style.element_create(
            "Slim.Vertical.Scrollbar.thumb",
            "image",
            thumb(t["border"]),
            ("disabled", thumb("")),
            ("pressed", thumb(t["muted"])),
            ("active", thumb(t["dim"])),
            border=(0, px(8)),
            height=px(32),
            sticky="nswe",
        )
        for name, back in (("Dark.", bg), ("Card.", surf), ("Inset.", surf2), ("", surf2)):
            bar = f"{name}Vertical.TScrollbar"
            style.layout(
                bar,
                [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                    ("Slim.Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
            )  # fmt: skip
            style.configure(
                bar, troughcolor=back, background=back, bordercolor=back, lightcolor=back,
                darkcolor=back, borderwidth=0, relief="flat", width=wide, arrowsize=wide,
            )  # fmt: skip
            steady(bar, back)

        # Progress bars.
        high = px(8)
        for part, color in (("trough", surf2), ("pbar", t["accent"])):
            style.element_create(
                f"Slim.Horizontal.Progressbar.{part}",
                "image",
                photo(box_image((px(60), high), high / 2, color)),
                border=(high // 2, 0),
                padding=0,
                width=high,
                height=high,
                sticky="we",
            )
        for name, back in (("Dark.", bg), ("Card.", surf)):
            bar = f"{name}Horizontal.TProgressbar"
            style.layout(
                bar,
                [("Slim.Horizontal.Progressbar.trough", {"sticky": "we", "children": [
                    ("Slim.Horizontal.Progressbar.pbar", {"side": "left", "sticky": "ns"})]})],
            )  # fmt: skip
            style.configure(bar, background=back, borderwidth=0, thickness=high)
            steady(bar, back)

        # The list of projects under "Switch project".
        style.layout("Pick.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.layout(
            "Pick.Treeview.Item",
            [("Treeitem.padding", {"sticky": "nswe", "children": [
                ("Treeitem.text", {"side": "left", "sticky": ""})]})],
        )  # fmt: skip
        style.configure(
            "Pick.Treeview", background=surf, fieldbackground=surf, foreground=t["fg"],
            borderwidth=0, relief="flat", rowheight=px(34),
        )  # fmt: skip
        style.configure("Pick.Treeview.Item", padding=(px(10), 0))
        style.map(
            "Pick.Treeview",
            background=[("selected", t["badge_bg"])],
            foreground=[("selected", t["badge_fg"])],
        )
