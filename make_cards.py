"""Рисует баннеры кейсов, VIP и кредитов (Pillow): python make_cards.py"""
import glob

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from guro_game_data import CASES

W, H = 1000, 500
FONT = (glob.glob("/usr/share/fonts/**/InterDisplay-Bold.otf", recursive=True) or glob.glob("/usr/share/fonts/**/DejaVuSans-Bold.ttf", recursive=True))[0]
COLORS = {"bronze": (205, 127, 50), "silver": (192, 202, 214), "gold": (245, 183, 59), "platinum": (180, 220, 235), "diamond": (96, 200, 255),
          "secret": (248, 113, 113), "mythic": (192, 132, 252), "millionaire": (52, 211, 153), "credit": (45, 212, 191), "vip": (250, 204, 21)}


def base(color):
    img = Image.new("RGB", (W, H), (10, 12, 28))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(10 + color[i] * 0.22 * t) for i in range(3)))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((560, 60, 960, 440), fill=tuple(c // 2 for c in color))
    return Image.blend(img, Image.composite(glow.filter(ImageFilter.GaussianBlur(80)), img, Image.new("L", (W, H), 150)), 0.6)


def chest(d, c):
    d.rounded_rectangle((610, 250, 910, 410), radius=18, fill=tuple(v * 2 // 3 for v in c))
    d.pieslice((610, 150, 910, 350), 180, 360, fill=c)
    for x in (650, 850):
        d.rectangle((x, 155, x + 22, 410), fill=(250, 220, 130))
    d.rectangle((610, 244, 910, 268), fill=(250, 220, 130))
    d.rounded_rectangle((732, 232, 788, 300), radius=10, fill=(60, 40, 10))
    d.ellipse((750, 250, 770, 270), fill=(250, 220, 130))


def crown(d, c):
    d.polygon([(610, 360), (630, 170), (700, 270), (760, 130), (820, 270), (890, 170), (910, 360)], fill=c)
    d.rectangle((610, 370, 910, 410), fill=tuple(v * 2 // 3 for v in c))
    for x, y in ((630, 160), (760, 118), (890, 160)):
        d.ellipse((x - 16, y - 16, x + 16, y + 16), fill=(255, 245, 200))


def gem(d, c):
    d.polygon([(660, 180), (860, 180), (920, 260), (760, 420), (600, 260)], fill=c)
    d.polygon([(660, 180), (760, 260), (600, 260)], fill=tuple(min(255, v + 60) for v in c))
    d.polygon([(760, 260), (920, 260), (760, 420)], fill=tuple(v * 2 // 3 for v in c))


def cup(d, c):
    d.pieslice((660, 40, 860, 300), 0, 180, fill=c)
    d.rectangle((660, 120, 860, 172), fill=c)
    d.arc((610, 130, 700, 250), 90, 270, fill=c, width=16)
    d.arc((820, 130, 910, 250), 270, 90, fill=c, width=16)
    d.rectangle((745, 295, 775, 370), fill=tuple(v * 2 // 3 for v in c))
    d.rounded_rectangle((680, 365, 840, 415), radius=10, fill=tuple(v * 2 // 3 for v in c))


def checklist(d, c):
    d.rounded_rectangle((640, 110, 890, 430), radius=22, fill=(236, 240, 248))
    d.rounded_rectangle((715, 88, 815, 132), radius=12, fill=c)
    for i in range(4):
        y = 170 + i * 62
        d.rounded_rectangle((668, y, 710, y + 42), radius=8, fill=c)
        d.line([(676, y + 22), (688, y + 32), (703, y + 10)], fill=(10, 12, 28), width=6)
        d.rectangle((728, y + 14, 860, y + 28), fill=(150, 160, 180))


def make(key, title, sub, color, icon):
    img = base(color)
    d = ImageDraw.Draw(img)
    icon(d, color)
    d.rounded_rectangle((14, 14, W - 14, H - 14), radius=28, outline=color, width=3)
    d.rounded_rectangle((48, 52, 184, 92), radius=20, fill=color)
    d.text((116, 72), "GURO", font=ImageFont.truetype(FONT, 24), fill=(10, 12, 28), anchor="mm")
    size = 72
    while ImageFont.truetype(FONT, size).getlength(title) > 500:
        size -= 2
    d.text((48, 250), title, font=ImageFont.truetype(FONT, size), fill=(240, 244, 255), anchor="lm")
    d.rectangle((48, 306, 168, 312), fill=color)
    d.text((48, 352), sub, font=ImageFont.truetype(FONT, 28), fill=(210, 214, 230), anchor="lm")
    img.save(f"img_{key}.jpg", "JPEG", quality=83, optimize=True)


if __name__ == "__main__":
    for cid, spec in CASES.items():
        make(f"case_{cid}", spec[0].upper(), spec[4][:34], COLORS[cid], chest)
    make("cases", "КЕЙСЫ", "Шансы видны до открытия", (251, 146, 60), chest)
    make("vip", "VIP-СТАТУСЫ", "Шесть уровней привилегий", (250, 204, 21), crown)
    make("credits", "КРЕДИТЫ", "Сертификаты и привилегии", (96, 200, 255), gem)
    make("ach", "ДОСТИЖЕНИЯ", "Награды за реальные дела", (245, 183, 59), cup)
    make("tasks", "ЗАДАНИЯ", "Каждый день и каждую неделю", (52, 211, 153), checklist)
    make("season", "СЕЗОН", "Соревнование за кубки", (251, 146, 60), crown)
