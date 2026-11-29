"""Typing into editors that auto-format lists (no emulator: a fake editor)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import Device, UIElement


class FakeListEditor(Device):
    """Behaves like Markor: Enter after a '- ' line inserts '- ' by itself."""

    def __init__(self, text=""):
        self.text = text

    def read_screen(self):
        return [UIElement(0, self.text, "", "", "EditText", True, (0, 0, 9, 9), focused=True)]

    def enter(self):
        last = self.text.split("\n")[-1]
        self.text += "\n" + ("- " if last.startswith("- ") else "")

    def _type_line(self, line):
        self.text += line


def test_no_double_bullets_in_list_continuing_editor():
    ed = FakeListEditor("- milk")
    ed.type_text("\n- bread\n- eggs")
    assert ed.text == "- milk\n- bread\n- eggs"     # not "- - bread"


def test_plain_editor_still_gets_the_markers():
    class Plain(FakeListEditor):
        def enter(self):
            self.text += "\n"
    ed = Plain("x")
    ed.type_text("\n- a")
    assert ed.text == "x\n- a"


def test_marker_detection():
    assert Device._skip_auto_marker("- milk", "- milk\n- ", "- bread") == "bread"
    assert Device._skip_auto_marker("milk", "milk\n", "- bread") == "- bread"
