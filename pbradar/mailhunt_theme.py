"""Scoped MailHunt widgets matching the LeadHunt desktop palette."""
from functools import partial
import customtkinter as ctk
from .gui import BG, PANEL, PANEL_RAISED, TEXT, MUTED, ACCENT, FONT

CTkToplevel = ctk.CTkToplevel
CTkFrame = partial(ctk.CTkFrame, fg_color=PANEL, corner_radius=12)
CTkScrollableFrame = partial(ctk.CTkScrollableFrame, fg_color=PANEL, corner_radius=12,
                             scrollbar_button_color=PANEL_RAISED, scrollbar_button_hover_color="#315174")
CTkLabel = partial(ctk.CTkLabel, text_color=TEXT, font=(FONT,12), anchor="w")
CTkEntry = partial(ctk.CTkEntry, fg_color="#0d1727", border_color="#304864",
                   text_color=TEXT, placeholder_text_color=MUTED, font=(FONT,12), height=34)
CTkTextbox = partial(ctk.CTkTextbox, fg_color="#0d1727", border_color="#304864",
                     border_width=1, text_color=TEXT, font=(FONT,12), corner_radius=8)
CTkButton = partial(ctk.CTkButton, fg_color="#24528a", hover_color="#315174",
                     text_color=TEXT, font=(FONT,12,"bold"), height=34, corner_radius=8)
CTkCheckBox = partial(ctk.CTkCheckBox, fg_color=ACCENT, hover_color="#b62530",
                       border_color=MUTED, text_color=TEXT, font=(FONT,12))
CTkOptionMenu = partial(ctk.CTkOptionMenu, fg_color=PANEL_RAISED, button_color="#315174",
                         button_hover_color="#416389", text_color=TEXT, dropdown_fg_color=PANEL_RAISED,
                         dropdown_text_color=TEXT, dropdown_hover_color="#315174", font=(FONT,12))
CTkTabview = partial(ctk.CTkTabview, fg_color=BG, segmented_button_fg_color=PANEL_RAISED,
                     segmented_button_selected_color=ACCENT,
                     segmented_button_selected_hover_color="#b62530",
                     segmented_button_unselected_color=PANEL_RAISED,
                     segmented_button_unselected_hover_color="#315174", text_color=TEXT)
