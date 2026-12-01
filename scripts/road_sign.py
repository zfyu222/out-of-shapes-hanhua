"""Provide Chinese glyphs for the two in-game 8-by-3 LED road signs."""

import re
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from UnityPy.enums import TextureFormat


FIELDS = ("level2#21818/MessageText", "level20#21700/MessageText")
ATLAS = ("sharedassets2.assets", 345), ("sharedassets2.assets", 370)
ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!$^()-+=<>?,./:'*_\"#;[]{}%&"


class RoadSign:
    def __init__(self, translations, font):
        texts = [translations[key] for key in FIELDS]
        used = set("".join(texts)) & set(ALPHABET)
        unicode_chars = sorted(set("".join(texts)) - set(ALPHABET) - set("\r\n\t"))
        free = [c for c in ALPHABET[1:] if c not in used]
        if len(unicode_chars) > len(free) or "|" in "".join(texts):
            raise ValueError("Chinese LED text exceeds available glyphs or contains a line separator")
        self.slots = dict(zip(unicode_chars, free))
        self.font = ImageFont.truetype(str(font), 110)
        self.encoded = {key: self.encode(translations[key]) for key in FIELDS}

    def encode(self, translation):
        # A pipe is the game's control for a hard break. The display has eight
        # slots per line and automatically scrolls through pages of three lines.
        sections = [x.strip() for x in re.split(r"[\r\n]+", translation) if x.strip()]
        lines = []
        for section in sections:
            parts = math.ceil(len(section) / 8)
            while parts:
                size = math.ceil(len(section) / parts)
                if parts > 1 and section[size] in "，。！？；：、,.!?;:" and size < 8:
                    size += 1
                lines.append(section[:size])
                section = section[size:]
                parts -= 1
        return "|".join("".join(self.slots.get(c, c) for c in line) for line in lines)

    def glyph_mask(self, char, size):
        mask = Image.new("L", size)
        x0, y0, x1, y1 = self.font.getbbox(char)
        x = (size[0] - x1 + x0) / 2 - x0
        y = (size[1] - y1 + y0) / 2 - y0
        ImageDraw.Draw(mask).text((x, y), char, fill=255, font=self.font)
        return mask.resize((13, 16), Image.Resampling.BOX)

    def apply(self, index, texture, source):
        image = source.convert("RGBA")
        if image.size != (2048, 2048) or index not in {345, 370}:
            raise ValueError("Unexpected LED texture layout")
        cell_size = (128, 180)
        background = image.getpixel((1, 1))
        brightness = image.getpixel((171, 24))
        if max(brightness[:3]) < max(background[:3]) + 60:
            raise ValueError("LED calibration pixels have changed")
        for character, code in self.slots.items():
            pos = ALPHABET.index(code)
            x, y = (pos % 16) * 128, (pos // 16) * 180
            mask = self.glyph_mask(character, cell_size)
            cell = Image.new("RGBA", cell_size, background)
            dots = ImageDraw.Draw(cell)
            for row in range(mask.height):
                for col in range(mask.width):
                    amount = mask.getpixel((col, row))
                    if amount < 48:
                        continue
                    weight = 0.60 + 0.40 * min(1, amount / 180)
                    color = tuple(round(base + (lit - base) * weight)
                                  for base, lit in zip(background, brightness))
                    left, top = 5 + col * 9, 10 + row * 10
                    dots.rounded_rectangle((left, top, left + 6, top + 7), radius=1, fill=color)
            if index == 345:
                cell = cell.filter(ImageFilter.GaussianBlur(1.15))
            image.paste(cell, (x, y))
        texture.set_image(image, TextureFormat.RGBA32, mipmap_count=texture.m_MipCount or 1)
        texture.save()
