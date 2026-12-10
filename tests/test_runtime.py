"""Tests for the runtime: execution, stdlib, imports and error handling.

Run them from the repository root with::

    python -m unittest discover -s tests
"""

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from koskript import KoskriptRuntime
from koskript.lang.errors import Errors


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.rt = KoskriptRuntime()

    def test_last_expression_and_top_level_return(self):
        self.assertEqual(self.rt.execute("let x = 10\nx + 26"), 36)
        self.assertEqual(self.rt.execute("return 4 * 2"), 8)

    def test_host_function_is_callable(self):
        rt = KoskriptRuntime({"add": lambda a, b: a + b})
        self.assertEqual(rt.execute("add(2, 3)"), 5)

    def test_host_global_overrides_stdlib(self):
        rt = KoskriptRuntime({"len": lambda value: 99})
        self.assertEqual(rt.execute('len("abc")'), 99)

    def test_stdlib_namespaces(self):
        self.assertEqual(self.rt.execute('string.upper("ana")'), "ANA")
        self.assertEqual(self.rt.execute("[1, 2, 3]"), [1, 2, 3])

    def test_array_each_with_closure(self):
        seen = []
        rt = KoskriptRuntime({"print": seen.append})
        rt.execute('array.each(["a", "b"], (item) { print(item) })')
        self.assertEqual(seen, ["a", "b"])

    def test_module_import_is_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "utils.kos").write_text(
                "fun double(n) { return n * 2 }\n", encoding="utf-8")
            (root / "main.kos").write_text(
                'import "utils"\nconst answer = utils.double(21)\n',
                encoding="utf-8")
            module = self.rt.execute_module(str(root / "main.kos"))
            self.assertEqual(module["answer"], 42)
            self.assertIs(
                module, self.rt.execute_module(str(root / "main.kos")))

    def test_syntax_error_has_position(self):
        with self.assertRaises(Errors.SyntaxError) as caught:
            self.rt.execute("let x = ")
        self.assertIn("line 1", str(caught.exception))

    def test_uncaught_throw_becomes_koskript_error(self):
        with self.assertRaises(Errors.KoskriptError) as caught:
            self.rt.execute(
                'error MyError (err) { err.message = "boom" }\nthrow MyError()')
        self.assertIn("MyError", str(caught.exception))
        self.assertIn("boom", str(caught.exception))

    def test_try_catch_handles_native_failure(self):
        self.assertEqual(
            self.rt.execute(
                'let outcome = "none"\n'
                'try { 1 / 0 } catch e { outcome = e.name }\n'
                "outcome"),
            "ZeroDivisionError")

    def test_uncaught_native_failure_is_wrapped(self):
        with self.assertRaises(Errors.RuntimeError) as caught:
            self.rt.execute("1 / 0")
        self.assertIn("division by zero", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, ZeroDivisionError)

    def test_dunder_access_is_blocked(self):
        rt = KoskriptRuntime({"obj": object()})
        with self.assertRaises(Errors.RuntimeError):
            rt.execute("obj.__class__")

    def test_native_parser_flag_is_accepted(self):
        rt = KoskriptRuntime(native_parser_experiment=True)
        self.assertEqual(rt.execute("1 + 1"), 2)


if __name__ == "__main__":
    unittest.main()
