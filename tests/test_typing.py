"""Tests for non-strict type annotations (K01).

Annotations are parsed, kept on the AST and exposed to tooling, but the
runtime never enforces them.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from koskript import KoskriptRuntime
from koskript.headers import load_header
from koskript.lang.parser import parse


class TypingTest(unittest.TestCase):
    def setUp(self):
        self.rt = KoskriptRuntime()

    def run_code(self, code):
        return self.rt.execute(code)

    def test_const_annotation(self):
        self.assertEqual(self.run_code("const a: int = 20\na"), 20)

    def test_let_annotation(self):
        self.assertEqual(self.run_code("let x: float = 1.5\nx"), 1.5)
        self.assertEqual(self.run_code('let s: string = "hi"\ns'), "hi")

    def test_parameter_and_return_annotations(self):
        self.assertEqual(
            self.run_code(
                "fun b(a: int) float { return a + 0.5 }\nb(2)"),
            2.5)
        self.assertEqual(
            self.run_code(
                "fun add(a: int, b: int) int { return a + b }\nadd(2, 3)"),
            5)

    def test_return_annotation_without_parameters(self):
        self.assertEqual(
            self.run_code("fun a() bool { return true }\na()"), True)

    def test_annotations_are_not_enforced(self):
        # Non-strict: the declared type is documentation only.
        self.assertEqual(
            self.run_code('fun f(a: int) int { return a }\nf("text")'),
            "text")

    def test_unknown_and_dotted_types_are_accepted(self):
        self.assertEqual(
            self.run_code("let z: Whatever = 1\nz"), 1)
        self.assertEqual(
            self.run_code("let p: mod.Point = 2\np"), 2)

    def test_class_fields_and_methods(self):
        self.assertEqual(
            self.run_code(
                "class A {\n"
                "  public x: int = 3\n"
                "  public fun add(n: int) int { return n + this.x }\n"
                "}\n"
                "new A()::add(2)"),
            5)

    def test_typed_assignment_to_existing_variable(self):
        self.assertEqual(
            self.run_code("let a = 1\na: int = 2\na"), 2)

    def test_typeof_is_unaffected(self):
        self.assertEqual(
            self.run_code("let a: string = 3\ntype(a)"), "int")

    def test_ast_keeps_annotations(self):
        statements = parse("const a: int = 1")
        self.assertEqual(statements[0].type, "int")

        statements = parse("fun f(a: int) float { return a }")
        self.assertEqual(statements[0].param_types, ["int"])
        self.assertEqual(statements[0].return_type, "float")

    def test_header_symbols_expose_types(self):
        symbols = load_header(
            "fun add(a: int, b: int) int\n"
            "class A {\n"
            "  public x: string = \"\"\n"
            "  public fun name() string\n"
            "}")
        function = symbols["functions"][0]
        self.assertEqual(function["param_types"], ["int", "int"])
        self.assertEqual(function["return_type"], "int")

        class_info = symbols["classes"][0]
        self.assertEqual(class_info["fields"][0]["type"], "string")
        self.assertEqual(class_info["methods"][0]["return_type"], "string")


if __name__ == "__main__":
    unittest.main()
