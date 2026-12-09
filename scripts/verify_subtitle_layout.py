"""Estimate the legacy subtitle wrap and clipping bounds with the Chinese font."""

import csv
import json
import re

from PIL import ImageFont

from build_patch import FONT, PROJECT
from legacy_ui import (PORTRAIT_HEIGHT, RESPONSE_HEIGHT, RESPONSE_PANEL_HEIGHT,
                       RESPONSE_SIZE, SUBTITLE_HEIGHT, SUBTITLE_SIZE)


def wrapped_lines(text, font, width):
    count = 0
    visible = re.sub(r"</?[a-z]+(?:=[^<>]+)?>", "", text)
    for paragraph in visible.splitlines() or [""]:
        line = ""
        for token in re.findall(r"\[LMB\]|.", paragraph):
            if line and font.getlength(line + token) > width:
                count += 1
                line = ""
            line += token
        count += 1
    return count


def verify():
    context_path = PROJECT / "TranslateFiles/text_context.json"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    with (PROJECT / "out-of-shapes_text_translated.csv").open(encoding="utf-8-sig", newline="") as stream:
        records = list(enumerate(csv.reader(stream), 1))
    lines = [(index, row[0]) for index, row in records
             if context[str(index)]["group"] == "对白 / closet"
             and context[str(index)]["text_type"] == "对白"]
    responses = [row[0] for index, row in records if context[str(index)]["text_type"] == "玩家选项"]
    opening, = (index for index, text in lines if text.startswith("你不知道自己是怎么到这儿来的。这里又黑"))
    font = ImageFont.truetype(str(FONT), SUBTITLE_SIZE)
    # Leave vertical room for the speaker name and both 12 px subtitle margins.
    capacity = (SUBTITLE_HEIGHT - PORTRAIT_HEIGHT - 24) // sum(font.getmetrics())
    expected_opening_lines = {1024: 2, 1280: 2, 1600: 2, 1920: 1, 3840: 1}
    for screen, expected in expected_opening_lines.items():
        width = int(0.8 * screen) - 24
        counts = {index: wrapped_lines(text, font, width) for index, text in lines}
        if counts[opening] != expected or max(counts.values()) > capacity:
            raise ValueError(f"Subtitle exceeds the estimated layout at {screen} px")
        print(f"{screen} px: {len(counts)} lines checked, opening wraps to {counts[opening]} row(s)")
    font = ImageFont.truetype(str(FONT), RESPONSE_SIZE)
    capacity = (RESPONSE_HEIGHT - 4) // sum(font.getmetrics())
    if RESPONSE_PANEL_HEIGHT < 6 * RESPONSE_HEIGHT + 14:
        raise ValueError("The response panel does not fit all six buttons")
    for screen in (1280, 1600, 1920, 3840):
        width = int(0.8 * screen * 0.95) - 24
        wrapped = max(wrapped_lines(text, font, width) for text in responses)
        if wrapped > capacity:
            raise ValueError(f"Response exceeds the estimated layout at {screen} px")
        print(f"{screen} px: {len(responses)} responses checked, up to {wrapped} row(s)")


if __name__ == "__main__":
    verify()
