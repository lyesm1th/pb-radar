"""Guard distinct accessible workspace colors independently of Windows or a display."""
import unittest

from pbradar.workspace_theme import LEAD, MAIL, mark


def luminance(color):
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in channels]
    return sum(channel * weight for channel, weight in zip(linear, (.2126, .7152, .0722)))


def contrast(a, b):
    lo, hi = sorted(map(luminance, (a, b)))
    return (hi+.05)/(lo+.05)


class WorkspaceThemeTests(unittest.TestCase):
    def test_text_and_interactive_colors(self):
        for palette in (LEAD, MAIL):
            for fg, bg in ((palette.ink,palette.panel), (palette.muted,palette.panel),
                           (palette.accent,palette.raised), (palette.ink,palette.strong),
                           (palette.ink,palette.hover)):
                self.assertGreaterEqual(contrast(fg,bg), 4.5, (fg,bg))

    def test_mode_indicators_differ_by_shape_and_color(self):
        self.assertNotEqual(LEAD.accent, MAIL.accent)
        self.assertNotEqual(mark('lead','white').getchannel('A').tobytes(),
                            mark('mail','white').getchannel('A').tobytes())
