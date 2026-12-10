from collections import namedtuple
from .errors import Errors
from typing import Any

# Literals and references
IntLit = namedtuple("IntLit", ["value"])
FloatLit = namedtuple("FloatLit", ["value"])
StrLit = namedtuple("StrLit", ["value"])
BytesLit = namedtuple("BytesLit", ["value"])
BoolLit = namedtuple("BoolLit", ["value"])
NullLit = namedtuple("NullLit", ["value"])
ArrayLit = namedtuple("ArrayLit", ["value"])
MapLit = namedtuple("MapLit", ["value"])
MapValue = namedtuple("MapValue", ["key", "value"])
NameRef = namedtuple("NameRef", ["name"])
MemberAccess = namedtuple("MemberAccess", ["name", "attrs"])
IndexAccess = namedtuple("IndexAccess", ["value", "index"])
CatchClause = namedtuple("CatchClause", ["name", "body"])
FinallyClause = namedtuple("FinallyClause", ["body"])

# Control-flow signal raised by `return` so it can unwind out of
# if/while/for blocks and be caught by the enclosing function call.
class ReturnSignal(Exception):
    __slots__ = ("value",)

    def __init__(self, value=None):
        self.value = value

# Signals raised by `break` / `continue`, caught by the nearest loop.
class BreakSignal(Exception):
    def __init__(self):
        super().__init__("break")

class ContinueSignal(Exception):
    def __init__(self):
        super().__init__("continue")

# Signal raised by `throw`; caught by the nearest `try` block, or converted
# to an `Errors.KoskriptError` when it reaches the top level.
class ThrownSignal(Exception):
    __slots__ = ("instance",)

    def __init__(self, instance):
        self.instance = instance
        super().__init__(str(instance))

# Node Objects
LocalDecl = namedtuple("LocalDecl", ["name", "value", "type"], defaults=(None,))
ConstDecl = namedtuple("ConstDecl", ["name", "value", "type"], defaults=(None,))
DeclStmt = namedtuple("DeclStmt", ["name", "value", "type"], defaults=(None,))
MemberAssign = namedtuple("MemberAssign", ["target", "attr", "value"])
ReturnStmt = namedtuple("ReturnStmt", ["value"])
FnDef  = namedtuple("FnDef",  ["name", "params", "body", "decorators",
                               "implicit_return", "param_types", "return_type"],
                    defaults=((), False, (), None))
FnCall = namedtuple("FnCall", ["name", "args"])
KwArg = namedtuple("KwArg", ["name", "value"])
LambdaFnDef = namedtuple("LambdaFnDef", ["params", "body"])
ImportStmt = namedtuple("ImportStmt", ["path", "name"])
ErrorDef = namedtuple("ErrorDef", ["name", "params", "body"])

# ── Errors ──────────────────────────────────────────────────
ThrowStmt = namedtuple("ThrowStmt", ["value"])
TryStmt = namedtuple("TryStmt", ["body", "catch_name", "catch_body", "finally_body"])

# Class objects
ClassDef = namedtuple("ClassDef", ["name", "parent", "parent_name", "fields", "methods", "constructors"])
ClassField = namedtuple("ClassField", ["name", "value", "modifiers", "type"],
                        defaults=(None,))
ClassMethod = namedtuple("ClassMethod", ["name", "params", "body", "modifiers",
                                         "is_constructor", "decorators",
                                         "param_types", "return_type"],
                         defaults=((), (), None))

# Namespaces
NamespaceDef = namedtuple("NamespaceDef", ["name", "body"])
StrictDirective = namedtuple("StrictDirective", [])

# Class expressions
NewExpr = namedtuple("NewExpr", ["target", "args", "label"])
ThisRef = namedtuple("ThisRef", [])
MethodCall = namedtuple("MethodCall", ["name", "args"])
BoundMethodCall = namedtuple("BoundMethodCall", ["target", "name", "args"])
SuperCall = namedtuple("SuperCall", ["name", "args"])
StaticRef = namedtuple("StaticRef", ["name"])
WhileStmt   = namedtuple("WhileStmt",   ["condition", "body"])
ForStmt     = namedtuple("ForStmt",     ["var", "iterable", "body"])
ForItemStmt = namedtuple("ForItemStmt", ["key", "var", "iterable", "body"])
BreakStmt    = namedtuple("BreakStmt", [])
ContinueStmt = namedtuple("ContinueStmt", [])
AddStmt = namedtuple("AddStmt", ["left", "right"])
SubStmt = namedtuple("SubStmt", ["left", "right"])
MulStmt = namedtuple("MulStmt", ["left", "right"])
DivStmt = namedtuple("DivStmt", ["left", "right"])
ModStmt = namedtuple("ModStmt", ["left", "right"])
NegStmt = namedtuple("NegStmt", ["value"])
IfStmt = namedtuple("IfStmt", ["condition", "body", "if_tree"])
ElseIfStmt = namedtuple("ElseIfStmt", ["condition", "body"])
ElseStmt = namedtuple("ElseStmt", ["body"])

# Conditions
AndCond = namedtuple("AndCond", ["left", "right"])
OrCond = namedtuple("OrCond", ["left", "right"])
NotCond = namedtuple("NotCond", ["comparison"])

# Comparisons
EquComp = namedtuple("EquComp", ["left", "right"])
NequComp = namedtuple("NequComp", ["left", "right"])
LteComp = namedtuple("LteComp", ["left", "right"])
GteComp = namedtuple("GteComp", ["left", "right"])
LtComp = namedtuple("LtComp", ["left", "right"])
GtComp = namedtuple("GtComp", ["left", "right"])


# ── Compiled runtime model ───────────────────────────────────────────────────
#
# The interpreter compiles every scope to a static `ScopeInfo` that assigns a
# slot to each declared name. At runtime each scope instance is a `Scope` with
# a plain list of values, so variable access is a list index instead of a chain
# of string-keyed dictionary lookups.

class _Unbound:
    __slots__ = ()

    def __repr__(self):
        return "<unbound>"


UNBOUND = _Unbound()


class ScopeInfo(object):
    """Static description of a scope: name -> slot and read-only slots."""

    __slots__ = ("parent", "names", "readonly", "size")

    def __init__(self, parent=None):
        self.parent = parent
        self.names = {}
        self.readonly = set()
        self.size = 0

    def declare(self, name: str, readonly: bool = False) -> int:
        index = self.names.get(name)
        if index is None:
            index = len(self.names)
            self.names[name] = index
            self.size = index + 1
        if readonly:
            self.readonly.add(index)
        else:
            self.readonly.discard(index)
        return index


class Scope(object):
    """A runtime scope instance holding the values of its `ScopeInfo` slots."""

    __slots__ = ("parent", "values", "meta")

    def __init__(self, parent, meta: ScopeInfo):
        self.parent = parent
        self.values = [UNBOUND] * meta.size
        self.meta = meta


# A method/function call frame. `instance` and `klass` are None inside plain
# functions, so `this` / `::` / `.static` never leak out of a method body.
# It is a plain tuple ``(instance, klass, info)`` because one frame is built
# for every method call and tuple literals avoid the namedtuple constructor.
EMPTY_FRAME = (None, None, None)


class Function(object):
    """A compiled Koskript function or lambda.

    ``code`` is a closure ``(interpreter, closure_scope, values, frame) -> result``.
    ``interp`` lets host Python code call the function directly: ``fn(1, 2)``.
    """

    __slots__ = ("params", "code", "closure", "frame", "name", "interp",
                 "param_types", "return_type", "strict")

    def __init__(self, params, code, closure, frame=None, name="<lambda>",
                 interp=None, param_types=(), return_type=None, strict=False):
        self.params = params
        self.code = code
        self.closure = closure
        self.frame = frame
        self.name = name
        self.interp = interp
        self.param_types = tuple(param_types)
        self.return_type = return_type
        self.strict = strict

    def __call__(self, *args):
        interp = self.interp
        if interp is None:
            raise Errors.RuntimeError(
                f"function '{self.name}' is not bound to a runtime")
        return interp.call_value(self, list(args))

    def __repr__(self):
        return f"<function {self.name}>"


class ErrorType(object):
    """A user-defined error declared with ``error Name(params) { ... }``.

    Calling the type runs its body with the new :class:`ErrorInstance` bound
    to the first parameter, so ``err.message = "..."`` configures it.
    """

    __slots__ = ("name", "params", "code", "closure")

    def __init__(self, name, params=(), code=None, closure=None):
        self.name = name
        self.params = tuple(params)
        self.code = code
        self.closure = closure

    def __repr__(self):
        return f"<error {self.name}>"


class ErrorInstance(object):
    """An error value: the result of calling an :class:`ErrorType`.

    ``fields`` holds the values assigned in the error body (``message``,
    custom parameters, ...). ``native`` keeps the original Python exception
    when the error wraps a host failure caught by ``try``.
    """

    __slots__ = ("type", "fields", "native")

    def __init__(self, error_type, fields=None, native=None):
        self.type = error_type
        self.fields = {} if fields is None else fields
        self.native = native

    @property
    def name(self) -> str:
        return self.type.name

    @property
    def message(self):
        return self.fields.get("message")

    def __str__(self):
        message = self.fields.get("message")
        if message is None or message == "":
            return self.type.name
        return f"{self.type.name}: {message}"

    def __repr__(self):
        return f"<error {self}>"


class KoskriptObject(object):
    __slots__ = ("value", "read_only")

    def __init__(self, value: Any, read_only: bool = False):
        self.value = value
        self.read_only = read_only

    def set_value(self, value: Any):
        if self.read_only:
            raise Errors.ProtectedObject("cannot modify a constant value.")

        self.value = value

    def __repr__(self):
        return f"KoskriptObject(value={self.value}, read_only={self.read_only})"


class MethodInfo(object):
    """A method declared inside a class.

    ``decorated`` is the callable installed by the method decorators, if any;
    invocation then goes through it instead of calling ``code`` directly.
    """

    __slots__ = ("name", "params", "body", "visibility", "static",
                 "is_constructor", "defining_class", "closure", "code",
                 "decorated", "param_types", "return_type", "strict")

    def __init__(self, name: str, params: list, body: list, modifiers: list = None,
                 is_constructor: bool = False, param_types=(),
                 return_type=None, strict=False):
        visibility, static = _resolve_modifiers(name, modifiers or [])
        self.name = name
        self.params = params
        self.body = body
        self.visibility = visibility
        self.static = static
        self.is_constructor = is_constructor
        self.defining_class = None
        self.closure = None
        self.code = None
        self.decorated = None
        self.param_types = tuple(param_types)
        self.return_type = return_type
        self.strict = strict

    def __repr__(self):
        kind = "constructor" if self.is_constructor else ("static method" if self.static else "method")
        return f"MethodInfo({kind} {self.name})"


class MethodTarget(object):
    """The raw method value handed to decorators.

    Calling it runs the original method using the instance of the current
    call frame, so decorator wrappers can forward calls with ``target(...)``
    while keeping ``this`` and ``super`` working.
    """

    __slots__ = ("interp", "info")

    def __init__(self, interp, info: MethodInfo):
        self.interp = interp
        self.info = info

    def __call__(self, *values):
        frame = self.interp._current_frame()
        instance = None if frame is None else frame[0]
        return self.info.code(
            self.interp, self.info.closure, list(values),
            (instance, self.info.defining_class, self.info))

    def __repr__(self):
        return f"<method target {self.info.name}>"


class FieldInfo(object):
    """A field declared inside a class."""

    __slots__ = ("name", "value", "visibility", "static", "defining_class",
                 "code", "meta", "const", "slot", "type", "strict")

    def __init__(self, name: str, value, modifiers: list = None, type=None,
                 strict=False):
        visibility, static = _resolve_modifiers(name, modifiers or [])
        self.name = name
        self.value = value
        self.visibility = visibility
        self.static = static
        self.defining_class = None
        # Compiled initializer: either a constant value, or `code(scope)`.
        self.code = None
        self.meta = None
        self.const = UNBOUND
        self.slot = 0
        self.type = type
        self.strict = strict

    def __repr__(self):
        return f"FieldInfo({self.visibility} field {self.name})"


class KoskriptClass(object):
    __slots__ = ("name", "parent", "fields", "methods", "constructor",
                 "closure", "_fields_cache", "_methods_cache", "_mro",
                 "_ctor_cache", "_init_specs", "field_count")

    def __init__(self, name: str, parent=None):
        self.name = name
        self.parent = parent
        self.fields = {}
        self.methods = {}
        self.constructor = None
        self.closure = None
        self._fields_cache = None
        self._methods_cache = None
        self._mro = None
        self._ctor_cache = None
        self._init_specs = None
        self.field_count = parent.field_count if parent is not None else 0

    def mro(self) -> list:
        chain = self._mro
        if chain is None:
            chain = []
            klass = self
            while klass is not None:
                chain.append(klass)
                klass = klass.parent
            chain.reverse()
            self._mro = chain
        return chain

    def _build_lookup_cache(self):
        fields, methods = {}, {}
        klass = self
        while klass is not None:
            for key, value in klass.fields.items():
                if key not in fields:
                    fields[key] = (klass, value)
            for key, value in klass.methods.items():
                if key not in methods:
                    methods[key] = value
            klass = klass.parent
        self._fields_cache = fields
        self._methods_cache = methods

    def find_field(self, name: str):
        cache = self._fields_cache
        if cache is None:
            self._build_lookup_cache()
            cache = self._fields_cache
        return cache.get(name)

    def find_method(self, name: str):
        cache = self._methods_cache
        if cache is None:
            self._build_lookup_cache()
            cache = self._methods_cache
        return cache.get(name)

    def find_constructor(self):
        cached = self._ctor_cache
        if cached is None:
            klass = self
            cached = False
            while klass is not None:
                if klass.constructor is not None:
                    cached = klass.constructor
                    break
                klass = klass.parent
            self._ctor_cache = cached
        return cached if cached is not False else None

    def __repr__(self):
        return f"<class {self.name}>"


class KoskriptInstance(object):
    __slots__ = ("klass", "fields")

    def __init__(self, klass: KoskriptClass):
        self.klass = klass
        self.fields = [UNBOUND] * klass.field_count

    def __repr__(self):
        return f"<{self.klass.name} instance>"


class BoundMethod(object):
    """A method bound to an instance (or to a class, for static methods)."""

    __slots__ = ("instance", "info")

    def __init__(self, instance, info: MethodInfo):
        self.instance = instance
        self.info = info

    def __repr__(self):
        target = self.instance if self.instance is not None else self.info.defining_class
        return f"<bound {self.info.name} of {target}>"


class Module(object):
    """A loaded Koskript module. Members are read from its top-level scope."""

    __slots__ = ("name", "scope")

    def __init__(self, name: str, scope: Scope):
        self.name = name
        self.scope = scope

    def get(self, name: str):
        scope = self.scope
        index = scope.meta.names.get(name)
        if index is None or scope.values[index] is UNBOUND:
            raise Errors.NameError(
                f"module '{self.name}' has no member '{name}'")
        return scope.values[index]

    def __getitem__(self, name: str):
        return self.get(name)

    def __contains__(self, name: str) -> bool:
        index = self.scope.meta.names.get(name)
        return index is not None and self.scope.values[index] is not UNBOUND

    def __repr__(self):
        return f"<module {self.name}>"


class Namespace(object):
    """A named group of declarations.

    Namespaces only organize code: their members are read from the scope they
    were declared in and cannot be reassigned from the outside.
    """

    __slots__ = ("name", "scope")

    def __init__(self, name: str, scope: Scope):
        self.name = name
        self.scope = scope

    def get(self, name: str):
        scope = self.scope
        index = scope.meta.names.get(name)
        if index is None or scope.values[index] is UNBOUND:
            raise Errors.RuntimeError(
                f"namespace '{self.name}' has no member '{name}'")
        return scope.values[index]

    def __getitem__(self, name: str):
        return self.get(name)

    def __contains__(self, name: str) -> bool:
        index = self.scope.meta.names.get(name)
        return index is not None and self.scope.values[index] is not UNBOUND

    def __repr__(self):
        return f"<namespace {self.name}>"


def _resolve_modifiers(name: str, modifiers: list):
    visibility = "public"
    static = False
    for modifier in modifiers:
        if modifier == "static":
            static = True
        elif modifier in ("public", "private"):
            visibility = modifier
    return visibility, static
