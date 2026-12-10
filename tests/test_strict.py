"""Tests for `!strict` mode (K01).

The directive turns the annotations from documentation into runtime checks for
the source that declares it.
"""

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from koskript import KoskriptRuntime
from koskript.headers import load_header
from koskript.lang.errors import Errors
from koskript.lang.parser import parse
from koskript.lang.emtypes import StrictDirective


class StrictModeTest(unittest.TestCase):
    def setUp(self):
        self.rt = KoskriptRuntime()

    def run_code(self, code):
        return self.rt.execute(code)

    def assert_type_error(self, code):
        with self.assertRaises(Errors.MismatchType):
            self.run_code(code)

    def test_directive_emits_no_value(self):
        self.assertIsNone(self.run_code("!strict"))
        self.assertEqual(parse("!strict"), [StrictDirective()])

    def test_valid_declarations(self):
        self.assertEqual(self.run_code("!strict\nconst a: int = 20\na"), 20)
        self.assertEqual(self.run_code("!strict\nlet f: float = 1.5\nf"), 1.5)
        self.assertEqual(self.run_code('!strict\nlet s: string = "x"\ns'), "x")

    def test_declaration_mismatch(self):
        self.assert_type_error('!strict\nconst a: int = "x"')
        self.assert_type_error("!strict\nlet b: bool = 1")

    def test_float_accepts_int_but_not_bool(self):
        self.assertEqual(self.run_code("!strict\nlet f: float = 2\nf"), 2)
        self.assert_type_error("!strict\nlet f: float = true")

    def test_parameter_check(self):
        self.assertEqual(
            self.run_code("!strict\nfun f(a: int) int { return a }\nf(2)"), 2)
        self.assert_type_error(
            '!strict\nfun f(a: int) int { return a }\nf("x")')

    def test_return_check(self):
        self.assertEqual(
            self.run_code("!strict\nfun f() int { return 1 }\nf()"), 1)
        self.assert_type_error(
            '!strict\nfun f() int { return "x" }\nf()')

    def test_method_parameter_and_return_checks(self):
        code = (
            "!strict\n"
            "class A {\n"
            "  public fun add(n: int) int { return n + 1 }\n"
            "}\n"
            "new A()::add(2)")
        self.assertEqual(self.run_code(code), 3)
        self.assert_type_error(code.replace("add(2)", 'add("x")'))
        self.assert_type_error(code.replace("n + 1", '"x"'))

    def test_field_initializer_check(self):
        self.assertEqual(
            self.run_code(
                "!strict\nclass A { public x: int = 1 }\nnew A().x"),
            1)
        self.assert_type_error(
            '!strict\nclass A { public x: int = "x" }\nnew A()')

    def test_field_assignment_check(self):
        code = (
            "!strict\n"
            "class A {\n"
            "  public x: int = 0\n"
            "  constructor(value) { this.x = value }\n"
            "}\n"
            "new A(1).x")
        self.assertEqual(self.run_code(code), 1)
        self.assert_type_error(code.replace("new A(1)", 'new A("x")'))

    def test_user_class_types(self):
        code = (
            "!strict\n"
            "class Animal {}\n"
            "class Dog extends Animal {}\n"
            "fun name(a: Animal) int { return 1 }\n"
            "name(new Dog())")
        self.assertEqual(self.run_code(code), 1)
        self.assert_type_error(code.replace("new Dog()", "1"))

    def test_any_supports_any_value(self):
        self.assertEqual(self.run_code('!strict\nlet a: any = "x"\na'), "x")
        self.assertEqual(self.run_code("!strict\nlet a: any = 1\na"), 1)

    def test_non_strict_mode_stays_permissive(self):
        self.assertEqual(self.run_code('const a: int = "x"\na'), "x")

    def test_directive_applies_only_to_its_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "strictlib.kos").write_text(
                "!strict\nfun double(n: int) int { return n * 2 }\n",
                encoding="utf-8")
            (root / "main.kos").write_text(
                'import "strictlib"\nstrictlib.double("x")\n',
                encoding="utf-8")
            with self.assertRaises(Errors.MismatchType):
                self.rt.execute_module(str(root / "main.kos"))

    def test_header_parser_ignores_the_directive(self):
        symbols = load_header("!strict\nfun add(a: int) int")
        self.assertEqual(symbols["functions"][0]["return_type"], "int")


if __name__ == "__main__":
    unittest.main()
