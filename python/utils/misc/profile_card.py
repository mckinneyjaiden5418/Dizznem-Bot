"""Render a Discord profile from one snapshot, without database or network access."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from discord import File
from utils.numbers import format_number

FONT = Path(__file__).with_name("fonts") / "Lato-Bold.ttf"
DEFAULT_COLOR = "Graphite"
COLORS = {
    DEFAULT_COLOR: ("⚫", "#151517", "#87878c", "#ededf0"),
    "Violet": ("🟣", "#251038", "#9340fc", "#e7aaff"),
    "Red": ("🔴", "#350e19", "#eb2842", "#ffada8"),
    "Blue": ("🔵", "#0d2141", "#2577ff", "#92dcff"),
    "Green": ("🟢", "#092e25", "#15ac74", "#90f7bf"),
    "Orange": ("🟠", "#391c0d", "#f57119", "#ffcc86"),
    "Yellow": ("🟡", "#33290b", "#efb600", "#fff29a"),
    "Pink": ("🩷", "#380e2c", "#e73998", "#ffb1df"),
    "Royal Gold": ("👑", "#211808", "#cb8b26", "#ffe49a"),
    "Galaxy": ("🌌", "#130c36", "#be63ff", "#8aeaff"),
}


@dataclass(frozen=True)
class ProfileCard:
    """Stats shared by the initial response and its color changes."""

    name: str
    username: str
    user_id: int
    prestige: int
    level: int
    messages: int
    remaining: int
    progress: int
    balance: float
    stocks: float
    worth: float
    ranks: tuple[str, ...]

    def render(self, avatar: bytes, color: str) -> File:
        """Build an in-memory PNG with an accessible text equivalent."""
        # Keep the classic embed and other commands available without Pillow.
        from PIL import Image, ImageDraw, ImageFont, ImageOps
        from utils.misc.profile_backgrounds import background

        _, base, accent, light = COLORS[color]
        gradient = Image.linear_gradient("L").rotate(90)
        special = color in ("Royal Gold", "Galaxy")
        image = (
            background(color).copy()
            if special
            else ImageOps.colorize(gradient.resize((1200, 620)), base, "#09090e")
        )
        draw = ImageDraw.Draw(image, "RGBA")

        def text(
            x: int,
            y: int,
            value: str,
            size: int,
            width: int,
            fill: str = "white",
            anchor: str = "mm",
        ) -> None:
            """Fit long names and amounts inside their column."""
            font = ImageFont.truetype(FONT, size)
            length = font.getlength(value)
            if length > width:
                font = font.font_variant(size=max(24, int(size * width / length)))
            if font.getlength(value) > width:
                while font.getlength(value + "…") > width:
                    value = value[:-1]
                value += "…"
            draw.text((x, y), value, font=font, fill=fill, anchor=anchor)

        if not special:
            for offset in range(0, 60, 12):
                draw.arc(
                    (580, -450 + offset, 1510, 61 + offset), 0, 175, accent + "30", 2
                )
        with Image.open(BytesIO(avatar)) as source:
            portrait = ImageOps.fit(source.convert("RGBA"), (248, 248))
        mask = Image.new("L", (248, 248))
        ImageDraw.Draw(mask).ellipse((0, 0, 247, 247), fill=255)
        draw.ellipse((44, 39, 307, 302), fill=light)
        image.paste(
            Image.composite(portrait, Image.new("RGB", portrait.size, base), portrait),
            (52, 47),
            mask,
        )
        # Pillow substitutes a missing-glyph box silently. Keep the full name in alt text.
        name = self.name
        if not name.isascii():
            font = ImageFont.truetype(FONT, 32)
            missing = bytes(font.getmask("\U0010ffff"))
            if any(
                bytes(font.getmask(c)) == missing for c in set(name) if not c.isascii()
            ):
                name = self.username
        text(350, 80, name, 76, 530, anchor="lm")
        text(350, 143, "@" + self.username, 36, 530, "#dedee7", "lm")
        gold = "#ffda78"
        if color == "Royal Gold":
            draw.polygon(
                [
                    (977, 48),
                    (1009, 72),
                    (1035, 32),
                    (1061, 72),
                    (1093, 48),
                    (1080, 101),
                    (990, 101),
                ],
                gold,
            )
            draw.rounded_rectangle((989, 105, 1081, 115), 4, "#eaa72f")
            for x, y in ((977, 48), (1035, 32), (1093, 48)):
                draw.ellipse((x - 6, y - 6, x + 6, y + 6), "#fff2b4")
            draw.polygon([(1035, 59), (1046, 76), (1035, 93), (1024, 76)], "#9b2828")
        else:
            draw.polygon(
                [
                    (1035, 27),
                    (1049, 57),
                    (1082, 61),
                    (1057, 84),
                    (1064, 117),
                    (1035, 101),
                    (1006, 117),
                    (1013, 84),
                    (988, 61),
                    (1021, 57),
                ],
                fill=gold,
            )
            draw.polygon([(1035, 27), (1035, 76), (1021, 57)], fill="#fff2b4")
            draw.polygon(
                [(1035, 76), (1082, 61), (1057, 84), (1064, 117)], fill="#eaa72f"
            )
            draw.polygon([(1035, 76), (1035, 101), (1006, 117)], fill="#eaa72f")
        text(1035, 148, f"Prestige {self.prestige:,}", 35, 230, gold)
        text(350, 216, f"Level {self.level:,}", 38, 167, anchor="lm")
        percent = f"{self.progress}%"
        text(1150, 216, percent, 38, 99, anchor="rm")
        draw.rounded_rectangle((532, 203, 1038, 229), 13, fill="#ffffff30")
        filled = round(507 * self.progress / 100)
        if filled:
            bar = ImageOps.colorize(gradient.resize((filled, 27)), accent, light)
            clip = Image.new("L", bar.size)
            ImageDraw.Draw(clip).rounded_rectangle(
                (0, 0, filled - 1, 26), min(13, filled // 2), fill=255
            )
            image.paste(bar, (532, 203), clip)
        text(350, 274, f"{self.messages:,} messages", 32, 390, anchor="lm")
        text(
            1150,
            274,
            f"{self.remaining:,} to level {self.level + 1}",
            32,
            390,
            anchor="rm",
        )

        draw.line((48, 338, 1152, 338), "#ffffff40", 2)
        for x in (416, 784):
            draw.line((x, 372, x, 460), "#ffffff40", 2)
        amounts = {
            "Balance": self.balance,
            "Stocks": self.stocks,
            "Net Worth": self.worth,
        }
        for x, (label, amount) in zip((232, 600, 968), amounts.items(), strict=True):
            text(x + 25, 386, label, 36, 280, light)
            text(x, 444, "$" + format_number(amount), 55, 338)

        # Coin stack, price chart and gem drawn without a platform emoji font.
        for y in (388, 380, 372):
            draw.ellipse((147, y, 181, y + 15), fill=base, outline=light, width=4)
        draw.line([(517, 396), (530, 383), (538, 391), (556, 373)], light, 5)
        draw.line([(541, 373), (556, 373), (556, 387)], light, 4)
        draw.polygon(
            [(856, 371), (876, 371), (885, 382), (866, 403), (847, 382)],
            outline=light,
            width=4,
        )
        draw.line((847, 382, 885, 382), light, 3)
        draw.line(
            [(866, 371), (859, 382), (866, 403), (873, 382), (866, 371)], light, 2
        )

        draw.rounded_rectangle((44, 506, 1156, 586), 18, fill=accent + "25")
        text(198, 546, "Server Rankings", 34, 275, light)
        labels = ("Balance", "Net Worth", "Prestige", "Level")
        for x, label, rank in zip(
            (452, 648, 844, 1040), labels, self.ranks, strict=True
        ):
            text(x, 526, label, 26, 182, light)
            text(x, 562, rank, 36, 182)

        output = BytesIO()
        image.save(output, "PNG")
        output.seek(0)
        description = (
            f"{self.name} (@{self.username}, ID {self.user_id}), Prestige {self.prestige}, Level {self.level} "
            f"({percent}), {self.messages:,} messages, {self.remaining:,} until next level. "
            + ", ".join(f"{k} ${format_number(v)}" for k, v in amounts.items())
            + ". Server rankings: "
            + ", ".join(f"{k} {r}" for k, r in zip(labels, self.ranks, strict=True))
        )
        return File(output, filename="profile.png", description=description[:1024])
