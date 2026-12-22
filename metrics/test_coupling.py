import contextlib
import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import coupling

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "helpdesk"
EXPECTED_CSV = """\
component,ca,ce,i,a,d
adapters.http.client,1,4,0.80,0.00,0.20
adapters.retry,2,1,0.33,0.00,0.67
config,3,0,0.00,0.00,1.00
features.reply,1,3,0.75,0.00,0.25
main,0,4,1.00,0.00,0.00
orphan,0,0,0.00,0.00,1.00
ports.model,2,1,0.33,0.67,0.00
schemas,4,0,0.00,0.00,1.00
"""


class CouplingTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def run_script(self, source, name="sample"):
        output = self.folder / "results"
        self.stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.stderr):
            coupling.main([str(source), name, "--output", str(output)])
        return (output / f"{name}.csv").read_bytes(), (output / f"{name}.svg").read_bytes()

    def assert_fails(self, source, message, name="sample"):
        with self.assertRaises(SystemExit) as raised:
            self.run_script(source, name)
        self.assertNotEqual(raised.exception.code, 0)
        self.assertIn(message, self.stderr.getvalue())

    def dependencies(self, source, component, components):
        return coupling.dependencies(coupling.ast.parse(source), component, components)

    def test_csv_matches_values_computed_by_hand(self):
        self.assertEqual(self.run_script(FIXTURE)[0].decode(), EXPECTED_CSV)

    def test_output_is_identical_between_runs(self):
        self.assertEqual(self.run_script(FIXTURE), self.run_script(FIXTURE))

    def test_imports_that_reach_no_component(self):
        for source in ("from .. import a", "from ...x import a", "import a", "from a import b", "import helpdesk",
                       "from helpdesk import *", "from helpdesk.pkg import name", "import helpdesk.pkg",
                       "import helpdesk_extra.a", "from .main import app"):
            with self.subTest(source):
                self.assertEqual(self.dependencies(source, "main", {"a", "main", "pkg.b"}), set())

    def test_imports_that_reach_a_component(self):
        for source in ("from . import b", "from .b import name", "from .b import *", "from ..pkg import b",
                       "from helpdesk.pkg import b as other", "import helpdesk.pkg.b", "import os, helpdesk.pkg.b"):
            with self.subTest(source):
                self.assertEqual(self.dependencies(source, "pkg.a", {"b", "pkg.a", "pkg.b"}), {"pkg.b"})

    def test_abstract_classes(self):
        cases = {
            "from typing import Protocol\nclass A(Protocol): pass": (1, 1),
            "try:\n from typing import Protocol\nexcept ImportError:\n from typing_extensions import Protocol\n"
            "class A(Protocol): pass": (1, 1),
            "from typing_extensions import Protocol\nclass A(Protocol): pass": (0, 1),
            "from abc import ABCMeta\nclass A(metaclass=ABCMeta): pass": (0, 1),
            "from abc import ABC\nclass A(ABC): pass\nclass B(A): pass": (1, 2),
            "def f():\n class A: pass": (0, 1),
        }
        for source, expected in cases.items():
            with self.subTest(source):
                self.assertEqual(coupling.count_classes(coupling.ast.parse(source)), expected)

    def test_distance_uses_unrounded_values_and_ties_go_to_even(self):
        m = coupling.compute(ca=5, ce=1, abstract=2, classes=3)
        self.assertEqual([coupling.two_places(v) for v in (m.i, m.a, m.d)], ["0.17", "0.67", "0.17"])
        self.assertEqual(coupling.two_places(coupling.compute(7, 1, 0, 0).i), "0.12")

    def test_pain_zone_borders(self):
        self.assertTrue(coupling.compute(ca=5, ce=1, abstract=1, classes=3).in_pain_zone)
        self.assertFalse(coupling.compute(ca=1, ce=1, abstract=0, classes=1).in_pain_zone)
        self.assertFalse(coupling.compute(ca=1, ce=0, abstract=1, classes=2).in_pain_zone)

    def test_chart_names_every_component_and_groups_equal_coordinates(self):
        root = ET.fromstring(self.run_script(FIXTURE, "a&b")[1])
        svg = "{http://www.w3.org/2000/svg}"
        texts = [node.text for node in root.iter(f"{svg}text")]
        tooltips = [node.findtext(f"{svg}title") for node in root.iter(f"{svg}circle")]
        self.assertIn("Acoplamento: a&b", texts)
        for name in coupling.parse_components(FIXTURE):
            self.assertEqual(texts.count(name), 1)
        self.assertIn("config, orphan, schemas: I 0.00, A 0.00, D 1.00", tooltips)

    def test_clear_errors(self):
        self.assert_fails(self.folder / "missing", "o caminho não existe")
        package = self.folder / "helpdesk"
        package.mkdir()
        (package / "__init__.py").touch()
        self.assert_fails(package, "nenhum módulo .py")
        (package / "broken.py").write_text("def")
        self.assert_fails(package, "broken.py")
        self.assert_fails(FIXTURE, "separador de pasta", name="../sample")

    def test_only_the_helpdesk_package_is_measured(self):
        checkout = self.folder / "helpdesk"
        checkout.mkdir()
        (checkout / "module.py").touch()
        for source in (FIXTURE.parent, FIXTURE / "adapters", checkout):
            with self.subTest(source):
                self.assert_fails(source, f"deve ser a do pacote helpdesk (ex.: app/helpdesk): {source}")
        self.assertFalse((self.folder / "results").exists())

    def test_warns_once_about_each_import_that_stops_at_an_init(self):
        self.run_script(FIXTURE)
        warnings = self.stderr.getvalue().splitlines()
        self.assertEqual(len(warnings), 2)
        for warning, file, statement in zip(warnings, ("features/reply.py:5", "main.py:1"),
                                            ("from helpdesk.ports import LanguageModel", "import helpdesk")):
            self.assertIn(f"{FIXTURE / file}: em \"{statement}\"", warning)
            self.assertIn("importe do módulo que define o nome", warning)

    def test_labels_of_neighbors_with_equal_instability_stay_on_their_side(self):
        top, bottom = (coupling.Fraction(0), coupling.Fraction(1)), (coupling.Fraction(0), coupling.Fraction(6, 7))
        labels = coupling.place_labels({top: ["ports.a", "ports.b"], bottom: ["ports.c", "ports.d"]})
        self.assertLess(labels[top][0][3], coupling.to_y(top[1]))
        self.assertGreater(labels[bottom][0][1], coupling.to_y(bottom[1]))


if __name__ == "__main__":
    unittest.main()
