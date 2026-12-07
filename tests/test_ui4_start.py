"""UI Phase 4 checks: start screen, bundled map library, progress window text.

Run:
    python -m unittest discover -s tests -v
"""
import base64
import hashlib
import os
import re
import unittest

import harness

SRC = harness.APP

# integrity values published by Leaflet for version 1.9.4 (leafletjs.com/download.html)
LEAFLET_SRI = {"leaflet.js": "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
               "leaflet.css": "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="}


class BundledLeaflet(unittest.TestCase):
    def test_map_uses_the_local_copy(self):
        with open(os.path.join(SRC, "map.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn('src="leaflet/leaflet.js"', html)
        self.assertIn('href="leaflet/leaflet.css"', html)
        self.assertFalse(re.search(r'(src|href)="https?://[^"]*leaflet', html), "Leaflet still loaded from the web")

    def test_files_are_leaflet_1_9_4(self):
        for name, sri in LEAFLET_SRI.items():
            with open(os.path.join(SRC, "leaflet", name), "rb") as f:
                digest = "sha256-" + base64.b64encode(hashlib.sha256(f.read()).digest()).decode()
            self.assertEqual(digest, sri, name)
        for img in ("marker-icon.png", "marker-icon-2x.png", "marker-shadow.png"):
            self.assertTrue(os.path.isfile(os.path.join(SRC, "leaflet", "images", img)), img)
        self.assertTrue(os.path.isfile(os.path.join(SRC, "leaflet", "LICENSE")))

    @unittest.skipUnless(os.path.isfile(os.path.join(SRC, "GREENADVISE.spec")), "no PyInstaller spec in this copy")
    def test_build_spec_ships_it(self):
        with open(os.path.join(SRC, "GREENADVISE.spec"), encoding="utf-8") as f:  # build file, not in the portable app
            self.assertIn("('leaflet', 'leaflet')", f.read())


class StartScreen(unittest.TestCase):
    def test_start_screen(self):
        import main_app
        from greenadvise import __version__
        win = main_app.MainWindow()                     # no event loop: the API-key dialog and the map do not open
        self.assertEqual(win.start_button.text().strip(), "Start a new project")
        self.assertEqual(win.start_button.property("variant"), "cta")
        self.assertIn("key is set", win.start_key_label.text())      # the tests use a dummy key
        texts = " ".join(lb.text() for lb in win.selection_container.findChildren(main_app.QLabel))
        self.assertIn(__version__, texts)
        for step in ("Describe the system", "Add emissions", "Optimise and read"):
            self.assertIn(step, texts)
        win.close()


class ProgressWindow(unittest.TestCase):
    def test_status_and_time_are_labels(self):
        """The text is in labels (a busy progress bar does not draw its format text)."""
        with open(os.path.join(SRC, "greenadvise", "optimization", "deterministic.py"), encoding="utf-8") as f:
            src = f.read()
        popup = src[src.index("class OptimizationPopup"):]
        self.assertIn('QLabel("Solving the optimisation for 8,760 hours…")', popup)
        self.assertIn("Elapsed", popup)
        self.assertNotIn("solid black", popup)


if __name__ == "__main__":
    unittest.main()
