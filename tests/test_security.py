"""Regression tests for the vulnerabilities reported in issues #6 and #7.

K-05: arbitrary ``setattr`` on host objects.
K-01: sensitive attribute access through ``str.format`` traversal, which
      bypasses the interpreter's attribute filter.
K-04: arbitrary file read through ``import``.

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

CANARY = "CANARY-SECRET-DO-NOT-LEAK"


def host_fn():
    return 1


def host_gen():
    yield 1


async def host_agen():
    yield 1


class Box:
    def __init__(self):
        self.x = 1

    def get(self):
        return self.x


class HostObjectTest(unittest.TestCase):
    def setUp(self):
        self.box = Box()
        self.rt = KoskriptRuntime({"box": self.box, "host_fn": host_fn})

    def run_code(self, code):
        return self.rt.execute(code)

    # K-05 ####################################################################

    def test_host_attribute_write_rejected(self):
        with self.assertRaises(Errors.ProtectedObject):
            self.run_code("box.x = 99")
        self.assertEqual(self.box.x, 1)

        with self.assertRaises(Errors.ProtectedObject):
            self.run_code("box.injected = 1")
        self.assertFalse(hasattr(self.box, "injected"))

    def test_builtin_attribute_write_rejected(self):
        with self.assertRaises(Errors.ProtectedObject):
            self.run_code("len.k5probe = 42")
        self.assertEqual(self.run_code('len("abc")'), 3)

    def test_host_reads_and_methods_still_work(self):
        self.assertEqual(self.run_code("box.x"), 1)
        self.assertEqual(self.run_code("box.get()"), 1)

    def test_map_assignment_still_works(self):
        self.assertEqual(
            self.run_code('let m = { "a"=1 }\nm.a = 5\nm.a'), 5)

    # K-01 ####################################################################

    def test_dunder_and_sensitive_attributes_blocked(self):
        with self.assertRaises(Errors.RuntimeError):
            self.run_code("host_fn.__globals__")
        with self.assertRaises(Errors.RuntimeError):
            self.run_code("host_fn.f_globals")

        self.rt.register("gen", host_gen())
        with self.assertRaises(Errors.RuntimeError):
            self.run_code("gen.gi_frame")

    def test_async_generator_frames_blocked(self):
        self.rt.register("agen", host_agen())
        for code in ("agen.ag_frame", "agen.ag_code",
                     "agen.ag_code.co_filename",
                     '"{0.ag_frame}".format(agen)'):
            with self.assertRaises(Errors.RuntimeError, msg=code):
                self.run_code(code)

    def test_traceback_and_code_objects_blocked(self):
        try:
            1 / 0
        except ZeroDivisionError as exc:
            self.rt.register("tbhost", exc.__traceback__)
        for code in ("tbhost.tb_frame", "tbhost.tb_next",
                     "host_fn.co_consts", "host_fn.co_filename"):
            with self.assertRaises(Errors.RuntimeError, msg=code):
                self.run_code(code)

    def test_loadcode_works_without_exposing_runtime(self):
        self.assertEqual(self.run_code('loadcode("return 40 + 2")()'), 42)
        fn = self.rt["loadcode"]
        self.assertIsNone(getattr(fn, "__self__", None))

    def test_error_native_cannot_be_shadowed(self):
        code = ('error E (err) { err.message = "x" }\n'
                'try { throw E() } catch e { e.native = 1 }')
        with self.assertRaises(Errors.ProtectedObject):
            self.run_code(code)

    def test_format_traversal_blocked(self):
        with self.assertRaises(Errors.RuntimeError) as ctx:
            self.run_code(
                '"{0.__globals__[__builtins__]}".format(host_fn)')
        self.assertNotIn(CANARY, str(ctx.exception))

        with self.assertRaises(Errors.RuntimeError):
            self.run_code('"{0.__class__}".format("x")')

    def test_format_legitimate_use_still_works(self):
        self.assertEqual(
            self.run_code('"{0} hi".format("x")'), "x hi")
        self.assertEqual(
            self.run_code('"{name} hi".format_map({ "name"= "x" })'),
            "x hi")


class ImportSecurityTest(unittest.TestCase):
    def setUp(self):
        self.rt = KoskriptRuntime()

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    # K-04 ####################################################################

    def test_absolute_import_from_script_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            secret = root / "secret.txt"
            self.write(secret, CANARY + "\n")
            evil = root / "evil.kos"
            self.write(evil, f'const leaked = "{CANARY}"\n')

            for target in (secret, evil):
                code = f'import "{target.as_posix()}" as leaked\n'
                with self.assertRaises(Errors.RuntimeError) as ctx:
                    self.rt.execute(code)
                self.assertNotIn(CANARY, str(ctx.exception))

    def test_non_kos_import_never_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            self.write(root / "secret.txt", CANARY + "\n")
            self.write(root / "app.kos",
                       'import "secret.txt" as s\nconst v = 1\n')
            with self.assertRaises(Errors.RuntimeError) as ctx:
                self.rt.execute_module(str(root / "app.kos"))
            self.assertNotIn(CANARY, str(ctx.exception))

    def test_import_traversal_outside_allowed_dirs_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            self.write(root / "evil.kos", f'const leaked = "{CANARY}"\n')
            self.write(root / "inner" / "app.kos",
                       'import "../evil" as e\nconst v = e.leaked\n')
            with self.assertRaises(Errors.RuntimeError) as ctx:
                self.rt.execute_module(str(root / "inner" / "app.kos"))
            self.assertIn("outside the allowed", str(ctx.exception))
            self.assertNotIn(CANARY, str(ctx.exception))

    def test_syntax_error_does_not_leak_file_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            self.write(root / "bad.kos", f'const = "{CANARY}"\n')
            self.write(root / "app.kos",
                       'import "bad" as b\nconst v = 1\n')
            with self.assertRaises(Errors.SyntaxError) as ctx:
                self.rt.execute_module(str(root / "app.kos"))
            message = str(ctx.exception)
            self.assertIn("line 1", message)
            self.assertNotIn(CANARY, message)

    def test_execute_module_requires_kos_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            secret = root / "secret.txt"
            self.write(secret, CANARY + "\n")
            with self.assertRaises(Errors.RuntimeError) as ctx:
                self.rt.execute_module(str(secret))
            self.assertNotIn(CANARY, str(ctx.exception))

    def test_import_not_found_does_not_leak_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            self.write(root / "app.kos",
                       'import "missing_xyz" as m\nconst v = 1\n')
            with self.assertRaises(Errors.RuntimeError) as ctx:
                self.rt.execute_module(str(root / "app.kos"))
            message = str(ctx.exception)
            self.assertIn("not found", message)
            self.assertNotIn(str(root), message)
            self.assertNotIn("looked for", message)

    def test_relative_import_still_works(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            self.write(root / "helpers.kos", "const answer = 42\n")
            self.write(root / "app.kos",
                       'import "helpers"\nconst value = helpers.answer\n')
            module = self.rt.execute_module(str(root / "app.kos"))
            self.assertEqual(module["value"], 42)


if __name__ == "__main__":
    unittest.main()
