"""End-to-end tests for language features.

These exercise the public ``KoskriptRuntime`` API (parse, compile and run) so
they cover the lexer, parser, compiler, interpreter and standard library at
once.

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


class LanguageTest(unittest.TestCase):
    def setUp(self):
        self.rt = KoskriptRuntime()

    def run_code(self, code):
        return self.rt.execute(code)

    # DECLARATIONS AND SCOPING ################################################

    def test_let_declaration_and_reassignment(self):
        self.assertEqual(
            self.run_code("let x = 1\nx = x + 4\nx"), 5)

    def test_const_cannot_be_reassigned(self):
        with self.assertRaises(Errors.ProtectedObject):
            self.run_code("const x = 1\nx = 2")

    def test_block_scope_hides_declaration(self):
        with self.assertRaises(Errors.NameError):
            self.run_code("if (true) { let hidden = 1 }\nhidden")

    def test_assignment_to_undeclared_name_fails(self):
        with self.assertRaises(Errors.NameError):
            self.run_code("missing = 1")

    def test_shadowing_keeps_outer_value(self):
        self.assertEqual(
            self.run_code(
                "let x = 1\n"
                "if (true) { let x = 9\nx = x + 1 }\n"
                "x"),
            1)

    def test_closure_captures_defining_scope(self):
        self.assertEqual(
            self.run_code(
                "fun make_counter() {\n"
                "  let n = 0\n"
                "  return () { n = n + 1\nreturn n }\n"
                "}\n"
                "const next = make_counter()\n"
                "next()\nnext()\nnext()"),
            3)

    def test_function_cannot_see_caller_locals(self):
        with self.assertRaises(Errors.NameError):
            self.run_code(
                "fun read_x() { return x }\n"
                "fun caller() { let x = 5\nreturn read_x() }\n"
                "caller()")

    # TYPES AND CONVERSIONS ###################################################

    def test_literals_and_type_names(self):
        self.assertEqual(
            self.run_code(
                "let values = [1, 2.5, \"s\", b\"x\", true, null, [], {}]\n"
                "array.map(values, (v) { return type(v) })"),
            ["int", "float", "string", "bytes", "bool", "null", "array",
             "map"])

    def test_type_conversions(self):
        self.assertEqual(self.run_code('int("42") + 1'), 43)
        self.assertEqual(self.run_code('float("1.5")'), 1.5)
        self.assertEqual(self.run_code("int(3.9)"), 3)
        self.assertEqual(self.run_code("str(42)"), "42")
        self.assertEqual(self.run_code("bool([])"), False)
        self.assertEqual(self.run_code("bool([0])"), True)

    def test_bytes_render_as_hex(self):
        self.assertEqual(self.run_code('str(b"abc")'), "0x616263")
        self.assertEqual(self.run_code('len(b"\\x00\\x01\\xff")'), 3)
        self.assertEqual(self.run_code('b"\\x00\\x01\\xff"[2]'), 255)

    # OPERATORS AND TRUTHINESS #################################################

    def test_operator_precedence_and_grouping(self):
        self.assertEqual(self.run_code("2 + 3 * 4"), 14)
        self.assertEqual(self.run_code("(2 + 3) * 4"), 20)
        self.assertEqual(self.run_code("10 % 3"), 1)
        self.assertEqual(self.run_code("not false and true"), True)

    def test_string_and_bytes_concatenation(self):
        self.assertEqual(self.run_code('"a" + "b"'), "ab")
        self.assertEqual(self.run_code('b"a" + b"b"'), b"ab")

    def test_truthiness_rules(self):
        self.assertEqual(
            self.run_code(
                "array.map([false, null, 0, 0.0, \"\", b\"\", [], {}], "
                "(v) { return bool(v) })"),
            [False] * 8)

    # FUNCTIONS ###############################################################

    def test_function_arguments_and_defaults(self):
        self.assertEqual(
            self.run_code("fun add(a, b) { return a + b }\nadd(2, 3)"), 5)
        self.assertEqual(
            self.run_code("fun f(a, b) { return b }\nf(1)"), None)
        self.assertEqual(
            self.run_code("fun f(a) { return a }\nf(1, 2, 3)"), 1)

    def test_recursion_and_mutual_recursion(self):
        self.assertEqual(
            self.run_code(
                "fun fact(n) { if (n <= 1) { return 1 }\n"
                "return n * fact(n - 1) }\nfact(5)"),
            120)
        self.assertEqual(
            self.run_code(
                "fun is_even(n) { if (n == 0) { return true }\n"
                "return is_odd(n - 1) }\n"
                "fun is_odd(n) { if (n == 0) { return false }\n"
                "return is_even(n - 1) }\nis_even(10)"),
            True)

    def test_lambda_and_immediate_invocation(self):
        self.assertEqual(self.run_code("(() { return 42 })()"), 42)
        self.assertEqual(
            self.run_code("let add = (a, b) { return a + b }\nadd(1, 2)"), 3)

    def test_keyword_arguments(self):
        self.assertEqual(
            self.run_code("fun f(a, b) { return a * 10 + b }\nf(b=2, a=1)"),
            12)
        self.assertEqual(
            self.run_code("fun f(a, b) { return a * 10 + b }\nf(1, b=2)"),
            12)
        with self.assertRaises(Errors.RuntimeError):
            self.run_code("fun f(a) { return a }\nf(nope=1)")

    def test_wrapper_as_decorator(self):
        self.assertEqual(
            self.run_code(
                "wrapper loud(target) {\n"
                "  (name) { return target(name) + \"!\" }\n"
                "}\n"
                "@loud\n"
                "fun greet(name) { return \"hola \" + name }\n"
                "greet(\"Ana\")"),
            "hola Ana!")

    # CONTROL FLOW AND LOOPS ##################################################

    def test_if_elseif_else(self):
        code = (
            "fun label(n) {\n"
            "  if (n > 10) { return \"big\" }\n"
            "  elseif (n == 10) { return \"exact\" }\n"
            "  else { return \"small\" }\n"
            "}\n"
            "[label(11), label(10), label(1)]")
        self.assertEqual(self.run_code(code), ["big", "exact", "small"])

    def test_while_loop(self):
        self.assertEqual(
            self.run_code("let i = 0\nlet total = 0\n"
                          "while (i < 4) { total = total + i\ni = i + 1 }\n"
                          "total"),
            6)

    def test_for_loop_over_array_and_range(self):
        self.assertEqual(
            self.run_code("let total = 0\n"
                          "for (item in [1, 2, 3]) { total = total + item }\n"
                          "total"),
            6)
        self.assertEqual(
            self.run_code("let total = 0\n"
                          "for (i in range(1, 4)) { total = total + i }\n"
                          "total"),
            6)

    def test_foreach_over_map(self):
        self.assertEqual(
            self.run_code("let total = 0\n"
                          "foreach (key, value in { \"a\"= 1, \"b\"= 2 }) {\n"
                          "  total = total + value\n"
                          "}\n"
                          "total"),
            3)

    def test_break_and_continue(self):
        self.assertEqual(
            self.run_code("let seen = []\n"
                          "for (i in range(0, 10)) {\n"
                          "  if (i == 2) { continue }\n"
                          "  if (i == 5) { break }\n"
                          "  array.push(seen, i)\n"
                          "}\n"
                          "seen"),
            [0, 1, 3, 4])

    # EXCEPTIONS ##############################################################

    def test_custom_error_fields_and_finally(self):
        self.assertEqual(
            self.run_code(
                "error HttpError (err, status) {\n"
                "  err.message = \"request failed\"\n"
                "  err.status = status\n"
                "}\n"
                "let outcome = 0\n"
                "try { throw HttpError(404) }\n"
                "catch e { outcome = e.status }\n"
                "finally { outcome = outcome + 1 }\n"
                "outcome"),
            405)

    def test_rethrow_from_catch(self):
        self.assertEqual(
            self.run_code(
                "error E (err) { err.message = \"inner\" }\n"
                "let message = \"\"\n"
                "try {\n"
                "  try { throw E() } catch e { throw e }\n"
                "} catch outer { message = outer.message }\n"
                "message"),
            "inner")

    def test_finally_runs_without_error(self):
        self.assertEqual(
            self.run_code("let done = false\n"
                          "try { let x = 1 } finally { done = true }\n"
                          "done"),
            True)

    def test_error_propagates_out_of_function(self):
        with self.assertRaises(Errors.KoskriptError):
            self.run_code(
                "error Boom (err) { err.message = \"bang\" }\n"
                "fun fail() { throw Boom() }\n"
                "fail()")

    # CLASSES #################################################################

    def test_class_fields_methods_and_dynamic_dispatch(self):
        self.assertEqual(
            self.run_code(
                "class Animal {\n"
                "  public name = \"generic\"\n"
                "  constructor(name) { this.name = name }\n"
                "  public fun speak() { return \"...\" }\n"
                "  public fun describe() { return ::speak() + \" \" + this.name }\n"
                "}\n"
                "class Dog extends Animal {\n"
                "  constructor(name) { super::constructor(name) }\n"
                "  public fun speak() { return \"woof\" }\n"
                "  public fun parent_speak() { return super::speak() }\n"
                "}\n"
                "let rex = new Dog(\"Rex\")\n"
                "[rex::describe(), rex::parent_speak()]"),
            ["woof Rex", "..."])

    def test_static_method(self):
        self.assertEqual(
            self.run_code(
                "class A {\n"
                "  static fun kingdom() { return \"animalia\" }\n"
                "}\n"
                "A.kingdom()"),
            "animalia")

    def test_private_member_is_not_reachable_from_outside(self):
        with self.assertRaises(Errors.RuntimeError):
            self.run_code(
                "class A {\n"
                "  private secret = 7\n"
                "}\n"
                "new A().secret")

    def test_method_closure_captures_this(self):
        self.assertEqual(
            self.run_code(
                "class Counter {\n"
                "  private count = 0\n"
                "  public fun make_incrementer() {\n"
                "    return () { this.count = this.count + 1\nreturn this.count }\n"
                "  }\n"
                "}\n"
                "const inc = new Counter()::make_incrementer()\n"
                "inc()\ninc()"),
            2)

    # COLLECTIONS #############################################################

    def test_array_operations(self):
        self.assertEqual(
            self.run_code("let a = [3, 1, 2]\n"
                          "array.push(a, 4)\n"
                          "array.sort(a)\n"
                          "array.reverse(a)\n"
                          "array.join(array.map(a, str), \",\")"),
            "4,3,2,1")
        self.assertEqual(
            self.run_code("let a = [1, 2, 3, 4]\n"
                          "array.slice(a, 1, 3)"),
            [2, 3])

    def test_higher_order_array_helpers(self):
        self.assertEqual(
            self.run_code("array.filter([1, 2, 3, 4], (x) { return x % 2 == 0 })"),
            [2, 4])
        self.assertEqual(
            self.run_code("array.reduce([1, 2, 3], (acc, x) { return acc + x }, 10)"),
            16)
        self.assertEqual(
            self.run_code("let words = [\"bb\", \"a\", \"ccc\"]\n"
                          "array.sort_by(words, (w) { return len(w) })\n"
                          "array.join(words, \" \")"),
            "a bb ccc")

    def test_map_operations(self):
        self.assertEqual(
            self.run_code("let m = { \"a\"= 1, \"b\"= 2 }\n"
                          "let had = map.has(m, \"b\")\n"
                          "let removed = map.remove(m, \"a\")\n"
                          "map.merge(m, { \"c\"= 3 })\n"
                          "[had, removed, len(m)]"),
            [True, 1, 2])

    def test_index_access_with_negative_indexes(self):
        self.assertEqual(
            self.run_code("let items = [10, 20, 30]\n"
                          "[items[0], items[-1], \"abc\"[1]]"),
            [10, 30, "b"])

    def test_string_helpers(self):
        self.assertEqual(
            self.run_code("[string.upper(\"hi\"), string.trim(\"  x  \"), "
                          "string.pad_left(\"7\", 3, \"0\"), "
                          "string.split(\"a,b\", \",\")]"),
            ["HI", "x", "007", ["a", "b"]])

    def test_namespace_members_are_read_only_from_outside(self):
        self.assertEqual(
            self.run_code(
                "namespace N {\n"
                "  const X = 1\n"
                "  fun inc(n) { return n + 1 }\n"
                "}\n"
                "[N.X, N.inc(1)]"),
            [1, 2])
        with self.assertRaises(Errors.ProtectedObject):
            self.run_code("namespace N { const X = 1 }\nN.X = 2")

    # MODULES #################################################################

    def test_import_with_alias_and_nested_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "sub").mkdir()
            (root / "helpers.kos").write_text(
                "fun double(n) { return n * 2 }\n", encoding="utf-8")
            (root / "sub" / "app.kos").write_text(
                'import "../helpers" as h\n'
                "const value = h.double(21)\n", encoding="utf-8")
            self.rt.add_import_path(str(root))
            module = self.rt.execute_module(str(root / "sub" / "app.kos"))
            self.assertEqual(module["value"], 42)

    def test_circular_import_raises(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "a.kos").write_text('import "b"\n', encoding="utf-8")
            (root / "b.kos").write_text('import "a"\n', encoding="utf-8")
            with self.assertRaises(Errors.RuntimeError):
                self.rt.execute_module(str(root / "a.kos"))

    def test_add_import_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "lib").mkdir()
            (root / "lib" / "util.kos").write_text(
                "const answer = 42\n", encoding="utf-8")
            self.rt.add_import_path(str(root / "lib"))
            self.assertEqual(
                self.run_code('import "util"\nutil.answer'), 42)

    # EDGE CASES ##############################################################

    def test_empty_script_returns_none(self):
        self.assertIsNone(self.run_code(""))
        self.assertIsNone(self.run_code("// only a comment\n"))

    def test_unicode_strings(self):
        self.assertEqual(self.run_code('len("ñandú")'), 5)
        self.assertEqual(self.run_code('string.upper("ñ")'), "Ñ")

    def test_execute_is_repeatable_with_chunk_cache(self):
        source = "let x = 2\nx * 21"
        self.assertEqual(self.run_code(source), 42)
        self.assertEqual(self.run_code(source), 42)

    def test_member_and_index_chaining(self):
        self.assertEqual(
            self.run_code('let data = { "nums"= [1, 2, 3] }\ndata.nums[1]'),
            2)


if __name__ == "__main__":
    unittest.main()
