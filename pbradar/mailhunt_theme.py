"""Scoped MailHunt widgets with an independent violet workspace palette."""
from functools import partial
import customtkinter as ctk
from .workspace_theme import MAIL, FONT

BG, PANEL, PANEL_RAISED, TEXT, MUTED, ACCENT = (
    MAIL.bg, MAIL.panel, MAIL.raised, MAIL.ink, MAIL.muted, MAIL.accent)

CTkToplevel = partial(ctk.CTkToplevel, fg_color=BG)
CTkFrame = partial(ctk.CTkFrame, fg_color=PANEL, corner_radius=12)
CTkScrollableFrame = partial(ctk.CTkScrollableFrame, fg_color=PANEL, corner_radius=12,
                             scrollbar_button_color=PANEL_RAISED, scrollbar_button_hover_color=MAIL.hover)
CTkLabel = partial(ctk.CTkLabel, text_color=TEXT, font=(FONT,12), anchor="w")
CTkEntry = partial(ctk.CTkEntry, fg_color=MAIL.field, border_color=MAIL.border,
                   text_color=TEXT, placeholder_text_color=MUTED, font=(FONT,12), height=34)
CTkTextbox = partial(ctk.CTkTextbox, fg_color=MAIL.field, border_color=MAIL.border,
                     border_width=1, text_color=TEXT, font=(FONT,12), corner_radius=8)
CTkButton = partial(ctk.CTkButton, fg_color=MAIL.strong, hover_color=MAIL.hover,
                     text_color=TEXT, font=(FONT,12,"bold"), height=34, corner_radius=8)
CTkCheckBox = partial(ctk.CTkCheckBox, fg_color=MAIL.strong, hover_color=MAIL.hover,
                       border_color=MUTED, text_color=TEXT, font=(FONT,12))
CTkOptionMenu = partial(ctk.CTkOptionMenu, fg_color=PANEL_RAISED, button_color=MAIL.hover,
                         button_hover_color=MAIL.hover, text_color=TEXT, dropdown_fg_color=PANEL_RAISED,
                         dropdown_text_color=TEXT, dropdown_hover_color=MAIL.hover, font=(FONT,12))
CTkTabview = partial(ctk.CTkTabview, fg_color=BG, segmented_button_fg_color=PANEL_RAISED,
                     segmented_button_selected_color=MAIL.strong,
                     segmented_button_selected_hover_color=MAIL.hover,
                     segmented_button_unselected_color=PANEL_RAISED,
                     segmented_button_unselected_hover_color=MAIL.hover, text_color=TEXT)


def configure_tables(window):
    """Style only MailHunt ttk widgets; LeadHunt shares the Tcl interpreter."""
    from tkinter import ttk
    style = ttk.Style(window)
    style.configure('MailHunt.Treeview', background=PANEL, fieldbackground=PANEL,
                    foreground=TEXT, borderwidth=0, relief='flat', rowheight=33,
                    bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
    style.configure('MailHunt.Treeview.Heading', background=PANEL_RAISED,
                    foreground=TEXT, padding=(7, 8), relief='flat')
    style.map('MailHunt.Treeview', background=[('selected', MAIL.strong)],
              foreground=[('selected', TEXT)])
    style.map('MailHunt.Treeview.Heading', background=[('active', MAIL.hover)])


CTkScrollbar = partial(ctk.CTkScrollbar, fg_color=PANEL, button_color=MAIL.border,
                       button_hover_color=MAIL.hover)
