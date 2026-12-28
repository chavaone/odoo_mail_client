"""Regression for the Odoo 18 LibSass asset compilation failure in v0.7.5."""
from pathlib import Path
import re
import shutil
import subprocess
from unittest import TestCase

SCSS = Path(__file__).resolve().parents[1] / "steg_mail/static/src/mail_client.scss"


class TestMailClientScss(TestCase):
    def test_responsive_constraints_do_not_call_sass_math(self):
        source = SCSS.read_text()
        # Strip comments: documentation of the incompatibility is allowed.
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
        self.assertNotRegex(code, r"(?<![\w-])(?:min|max)\s*\(")
        self.assertRegex(code, r"width:\s*240px;\s*max-width:\s*calc\(100vw - 16px\);\s*max-height:\s*440px;")
        self.assertRegex(code, r"@media\s*\(max-height:\s*456px\)\s*\{\s*max-height:\s*calc\(100vh - 16px\);")
        self.assertRegex(code, r"width:\s*330px;\s*max-width:\s*100%;")

    def test_compiles_with_libsass_when_available(self):
        try:
            import sass
        except ImportError:
            compiler = shutil.which("sassc")
            if compiler is None:
                self.skipTest("LibSass (Python sass or sassc) is not installed")
            css = subprocess.run([compiler, str(SCSS)], check=True,
                                 capture_output=True, text=True).stdout
        else:
            css = sass.compile(filename=str(SCSS))
        self.assertIn(".steg-mail-context-menu", css)
        self.assertIn("max-width: calc(100vw - 16px)", css)
        self.assertIn("max-height: calc(100vh - 16px)", css)
