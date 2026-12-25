import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from streamlit.delta_generator import DeltaGenerator

from test_slip_sheet import drawing


def upload(name, data):
    file = BytesIO(data)
    file.name = name
    return file


class AppTests(unittest.TestCase):
    def test_match_review_confirm_and_export(self):
        current = upload("current.pdf", drawing(["A101", "A102"], "P01"))
        incoming = upload("revised.pdf", drawing(["A101", "A103"], "P01"))
        region = [0, 0, .4, .18]
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
        with patch.object(DeltaGenerator, "file_uploader",
                          new=lambda self, *args, key, **kwargs:
                          current if key == "current" else incoming), patch(
                              "streamlit.components.v1.declare_component",
                              return_value=lambda **kwargs: region):
            app.run()
            self.assertFalse(app.exception)
            next(b for b in app.button if b.label == "Match sheets").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["batch"]["pairs"], {0: 0})
            next(b for b in app.button if b.label == "Confirm pairs and generate PDF").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.get("download_button")[0].proto.label,
                             "Download updated drawing set")
            next(b for b in app.button if b.label == "Prepare unpaired revised sheets").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("download_button")), 2)
            next(b for b in app.button if b.label == "Remove current pair").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["batch"]["pairs"], {})
            self.assertFalse(app.get("download_button"))
            next(b for b in app.button if b.label == "Save pair").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["batch"]["pairs"], {0: 0})


