"""Strider-inspired workspace tokens, scoped to individual desktop windows."""

from dataclasses import dataclass
from functools import lru_cache
import customtkinter as ctk
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Palette:
    bg: str
    panel: str
    raised: str
    field: str
    border: str
    ink: str
    muted: str
    accent: str
    strong: str
    hover: str


LEAD = Palette('#101a1b', '#172728', '#203738', '#101f20', '#365657',
               '#eaf8f7', '#b4cdca', '#66e1cb', '#176557', '#22776a')
MAIL = Palette('#181525', '#221d33', '#2f2745', '#191629', '#54496d',
               '#f5effc', '#d0c3e1', '#c6abff', '#633f9e', '#7048ad')
FONT = 'Segoe UI'


@lru_cache(maxsize=8)
def mark(mode, color):
    """Draw the same pin motif used by Strider, plus a mail-specific envelope."""
    source = Image.new('RGBA', (72, 72))
    draw = ImageDraw.Draw(source)
    if mode == 'lead':
        draw.line([(36, 62), (16, 42), (12, 30), (16, 18), (25, 11), (36, 9),
                   (47, 11), (56, 18), (60, 30), (56, 42), (36, 62)], color, 4, joint='curve')
        draw.ellipse((28, 23, 44, 39), outline=color, width=4)
    else:
        draw.rounded_rectangle((9, 16, 63, 55), 7, outline=color, width=4)
        draw.line([(12, 21), (36, 40), (60, 21)], color, 4, joint='curve')
    return source


def workspace_switcher(parent, mode, change):
    palette = LEAD if mode == 'lead' else MAIL
    shell = ctk.CTkFrame(parent, fg_color=palette.field, border_width=1,
                         border_color=palette.border, corner_radius=11)
    for key, title in [('lead', 'LeadHunt'), ('mail', 'MailHunt')]:
        active = key == mode
        ink = palette.accent if active else palette.muted
        source = mark(key, ink)
        image = ctk.CTkImage(light_image=source, dark_image=source, size=(17, 17))
        button = ctk.CTkButton(shell, width=92, height=29, text=title, image=image,
                               fg_color=palette.raised if active else 'transparent',
                               hover_color=palette.raised, text_color=ink, corner_radius=8,
                               font=(FONT, 11, 'bold'), state='disabled' if active else 'normal',
                               text_color_disabled=ink, command=change)
        button.pack(side='left', padx=3, pady=3)
    return shell
