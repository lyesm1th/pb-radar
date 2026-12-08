import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

@unittest.skipUnless(sys.platform=="win32" or os.getenv("DISPLAY"), "Tk display required")
class MailHuntUISmoke(unittest.TestCase):
    def test_open_tabs_and_company_context(self):
        import customtkinter as ctk
        from pbradar.core import connect_db
        from pbradar.mailhunt_ui import open_mailhunt

        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"smoke.sqlite3"
            root=ctk.CTk()
            root.withdraw()
            try:
                with patch("pbradar.mailhunt_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_test_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_marketing_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_gmail_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_crm_identity_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_templates_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_optout_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_crm_clients_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_workflow_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_replies_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_history_ui.connect_db",lambda:connect_db(path)), \
                     patch("pbradar.mailhunt_native_designer.connect_db",lambda:connect_db(path)):
                    open_mailhunt(root,company="Test company",source="https://example.com")
                    win=root._mailhunt_window
                    root.update_idletasks()
                    self.assertEqual(win.mailhunt_tabs.get(),"Контакти")
                    for tab in ("Контакти","Черга","Історія","Шаблони","Редактор"):
                        win.mailhunt_tabs.set(tab)
                        root.update_idletasks()
                        self.assertEqual(win.mailhunt_tabs.get(),tab)
                    win.destroy()
            finally:
                root.destroy()
