import inspect
import re
import string

from .emtypes import *
from .errors import Errors
from .compiler import Compiler


_SENSITIVE_PREFIXES = ("f_", "gi_", "cr_", "ag_", "tb_", "co_")


def _is_forbidden_attr(attr: str) -> bool:
    """Attributes scripts may never read on host (Python) objects.

    Covers dunders and other private names (leading ``_``), ``mro`` and
    the frame introspection attributes (``f_globals``, ``gi_frame``,
    ``cr_frame``, ...). Koskript's own fields/methods are resolved before
    this policy applies, so native private members keep working.
    """
    return (attr.startswith("_") or attr == "mro"
            or attr.startswith(_SENSITIVE_PREFIXES))


class _SafeFormatter(string.Formatter):
    """``str.format`` replacement that rejects sensitive traversal.

    CPython's format mini-language performs its own ``getattr`` for
    ``{0.attr}`` fields, bypassing ``_python_getattr`` (K-01). Overriding
    ``get_field`` applies the same policy here; nested fields inside
    format specs also pass through ``get_field``, so they are covered.
    """

    def get_field(self, field_name, args, kwargs):
        for match in re.finditer(r"\.([^.\[\]]+)", field_name):
            attr = match.group(1)
            if _is_forbidden_attr(attr) or attr in ("format", "format_map"):
                raise Errors.RuntimeError(
                    f"access to attribute '{attr}' via format is not allowed")
        return super().get_field(field_name, args, kwargs)


class KoskriptInterpreter(object):
    """Runs Koskript programs.

    The AST is compiled to Python closures by :class:`~.compiler.Compiler`;
    each scope keeps its values in a flat list of slots, so variable access is
    a list index instead of a chain of string-keyed dictionaries.
    """

    def __init__(self):
        self.globals = {}
        self.method_frames = []
        self._native_errors = {}
        self.root_info = ScopeInfo(None)
        self.root = Scope(None, self.root_info)
        self.compiler = Compiler(self)
        # Set by KoskriptRuntime; loads and caches .kos modules.
        self.module_loader = None

    # ENTRY POINTS ##############################################################

    def execute(self, ast: list):
        if type(ast) is not list:
            ast = [ast]
        try:
            return self.run_chunk(self.compiler.compile_chunk(ast))
        except ThrownSignal as signal:
            raise self._uncaught(signal) from None

    def run(self, ast: list):
        # Entry point: a top-level `return` stops execution and yields its value.
        try:
            return self.run_in(ast, self.root, self.root_info)
        except ThrownSignal as signal:
            raise self._uncaught(signal) from None

    @staticmethod
    def _uncaught(signal: ThrownSignal) -> Errors.KoskriptError:
        """Convert an uncaught `throw` into a host-facing exception."""
        return Errors.KoskriptError(str(signal.instance), signal.instance)

    def run_in(self, ast: list, scope: Scope, scope_info: ScopeInfo,
               base_dir: str = None):
        """Compile and run ``ast`` in its own root scope (used by modules)."""
        if type(ast) is not list:
            ast = [ast]
        return self.run_chunk(
            self.compiler.compile_chunk(ast, scope_info, base_dir), scope)

    def run_chunk(self, chunk, scope: Scope = None):
        """Run an already compiled chunk, so a source is only compiled once."""
        scope = self.root if scope is None else scope
        self._sync_scope(scope)
        try:
            return chunk(scope)
        except (BreakSignal, ContinueSignal) as signal:
            raise Errors.RuntimeError(f"'{signal}' outside of a loop")
        except (ThrownSignal, Errors.SyntaxError, Errors.NameError,
                Errors.MismatchType, Errors.ProtectedObject,
                Errors.RuntimeError, Errors.KoskriptError):
            raise
        except Exception as exc:
            # Host failures (ZeroDivisionError, TypeError raised by an exposed
            # Python callable, ...) should reach embedders with the same
            # Errors.* surface as every other runtime failure. The original
            # exception stays available as __cause__.
            raise Errors.RuntimeError(str(exc)) from exc

    def _sync_scope(self, scope: Scope):
        values = scope.values
        missing = scope.meta.size - len(values)
        if missing > 0:
            values.extend([UNBOUND] * missing)

    def import_module(self, path: str, base_dir: str = None):
        """Resolve ``import "path"``; the loader is provided by the runtime."""
        loader = self.module_loader
        if loader is None:
            raise Errors.RuntimeError(
                "module imports need a KoskriptRuntime")
        return loader(path, base_dir)

    # VARIABLES #################################################################

    def get_global(self, name: str) -> KoskriptObject:
        info = self.root_info
        index = info.names.get(name)
        if index is None or self.root.values[index] is UNBOUND:
            raise Errors.NameError(f"'{name}' is not defined")
        return KoskriptObject(
            self.root.values[index], index in info.readonly)

    def set_global(self, name: str, value) -> None:
        read_only = False
        if type(value) is KoskriptObject:
            read_only = value.read_only
            value = value.value

        info = self.root_info
        index = info.declare(name, read_only)
        values = self.root.values
        if index >= len(values):
            values.extend([UNBOUND] * (index + 1 - len(values)))
        values[index] = value
        self.globals[name] = KoskriptObject(value, read_only)

    # CALLS #####################################################################

    def call_value(self, value, values: list, kwargs=None):
        """Invoke a Koskript or Python callable with already evaluated values."""
        kind = type(value)

        if kind is Function:
            frame = value.frame
            if frame is None:
                frame = EMPTY_FRAME
            bound = self._bind_kwargs(value.params, values, kwargs)
            if value.strict:
                self._check_param_types(value.name, value.params,
                                        value.param_types, bound)
            result = value.code(self, value.closure, bound, frame)
            if value.strict and value.return_type:
                self.check_type(
                    result, value.return_type,
                    f"return value of '{value.name}'")
            return result

        if kind is BoundMethod:
            return self._invoke_method_values(
                value.info, value.instance, values, kwargs)

        # Plain Python callables are the common interop case, so they are
        # checked before the remaining Koskript runtime types.
        if callable(value):
            if kwargs:
                return value(*values, **kwargs)
            return value(*values)

        if kind is KoskriptObject:
            return self.call_value(value.value, values, kwargs)

        if kind is KoskriptClass:
            raise Errors.RuntimeError(
                f"class '{value.name}' is not callable, use 'new {value.name}()'")

        if kind is ErrorType:
            return self.instantiate_error(value, values)

        if kind is ErrorInstance:
            raise Errors.RuntimeError(
                f"error '{value.type.name}' is not callable")

        raise Errors.MismatchType(f"{type(value).__name__} is not callable")

    # ERRORS ####################################################################

    def instantiate_error(self, error_type: ErrorType, values: list) -> ErrorInstance:
        """Run an error body and return the configured error value."""
        instance = ErrorInstance(error_type)
        code = error_type.code
        if code is not None:
            code(self, error_type.closure, [instance, *values], EMPTY_FRAME)
        return instance

    def throw_value(self, value):
        """Raise ``value`` as the nearest `try` block's caught error."""
        if type(value) is not ErrorInstance:
            raise Errors.MismatchType(
                f"only errors can be thrown, got {type(value).__name__}")
        raise ThrownSignal(value)

    def wrap_exception(self, exc: Exception) -> ErrorInstance:
        """Wrap a host exception so `catch` can inspect it like an error."""
        kind = type(exc)
        error_type = self._native_errors.get(kind)
        if error_type is None:
            error_type = ErrorType(kind.__name__)
            self._native_errors[kind] = error_type
        return ErrorInstance(error_type, {"message": str(exc)}, exc)

    def _call_function(self, func: Function, values: list, kwargs=None):
        frame = func.frame
        if frame is None:
            frame = EMPTY_FRAME
        values = self._bind_kwargs(func.params, values, kwargs)
        if func.strict:
            self._check_param_types(func.name, func.params,
                                    func.param_types, values)
        result = func.code(self, func.closure, values, frame)
        if func.strict and func.return_type:
            self.check_type(
                result, func.return_type, f"return value of '{func.name}'")
        return result

    def _bind_kwargs(self, params, values, kwargs):
        params = list(params)
        values = list(values or [])
        n = len(params)
        # Extra positional arguments are ignored (documented behaviour, kept
        # from the pre-1.5 call path). Missing ones are bound to null.
        if len(values) > n:
            values = values[:n]
        result = [None] * n
        for index, value in enumerate(values):
            result[index] = value
        if kwargs:
            for key, value in kwargs.items():
                if key not in params:
                    raise Errors.RuntimeError(
                        f"unexpected keyword argument '{key}'")
                result[params.index(key)] = value
        return result

    # TYPE ANNOTATIONS ##########################################################

    def _check_param_types(self, owner, params, param_types, values):
        for name, type_name, value in zip(params, param_types, values):
            if type_name:
                self.check_type(
                    value, type_name, f"parameter '{name}' of '{owner}'")

    def check_type(self, value, type_name, context):
        """Enforce an annotation in a `!strict` source.

        Without `!strict` this is never called: annotations are only
        documentation.
        """
        name = (type_name or "").strip()
        if not name or name in ("any", "Any"):
            return value

        if name == "int":
            ok = type(value) is int
        elif name in ("float", "number"):
            ok = type(value) in (int, float)
        elif name in ("string", "str"):
            ok = type(value) is str
        elif name == "bytes":
            ok = isinstance(value, (bytes, bytearray))
        elif name == "bool":
            ok = type(value) is bool
        elif name in ("null", "void"):
            ok = value is None
        elif name == "array":
            ok = type(value) is list
        elif name == "map":
            ok = type(value) is dict
        elif name == "function":
            ok = isinstance(value, (Function, BoundMethod)) or callable(value)
        elif name == "class":
            ok = isinstance(value, KoskriptClass)
        elif name == "instance":
            ok = isinstance(value, KoskriptInstance)
        elif name == "namespace":
            ok = isinstance(value, Namespace)
        elif name == "module":
            ok = isinstance(value, Module)
        elif name in ("error", "Error"):
            ok = isinstance(value, (ErrorInstance, ErrorType))
        elif isinstance(value, KoskriptInstance):
            ok = any(klass.name == name for klass in value.klass.mro())
        elif isinstance(value, KoskriptClass):
            ok = value.name == name
        else:
            ok = False

        if not ok:
            if isinstance(value, KoskriptInstance):
                actual = value.klass.name
            else:
                actual = type(value).__name__
            raise Errors.MismatchType(
                f"{context} must be {name}, got {actual}")
        return value

    def call_member_values(self, container, name: str, values: list, kwargs=None):
        """Call ``container.name(values)`` without materializing a bound method."""
        if type(container) is KoskriptInstance:
            klass = container.klass
            info = klass._methods_cache.get(name)
            if info is not None:
                if not info.static:
                    raise Errors.RuntimeError(
                        f"'{name}' is an instance method, call it with '::'")
                raise Errors.RuntimeError(
                    f"'{name}' is static, call it as '{klass.name}.{name}()'")

            found = klass._fields_cache.get(name)
            if found is None:
                raise Errors.RuntimeError(
                    f"'{name}' is not defined on '{klass.name}'")

            defining_class, field = found
            if field.visibility == "private":
                self._check_private(field, defining_class)
            return self.call_value(container.fields[field.slot], values, kwargs)

        return self.call_value(self._member_get(container, name), values, kwargs)

    def this_member_get(self, attr: str):
        """Fast path for ``this.attr`` inside a method."""
        frames = self.method_frames
        if frames:
            instance = frames[-1][0]
            if instance is not None:
                found = instance.klass._fields_cache.get(attr)
                if found is not None:
                    defining_class, field = found
                    if field.visibility == "private":
                        self._check_private(field, defining_class)
                    return instance.fields[field.slot]
                return self._member_get(instance, attr)
        raise Errors.RuntimeError("'this' can only be used inside an instance method")

    def this_member_set(self, attr: str, value):
        """Fast path for ``this.attr = value`` inside a method."""
        frames = self.method_frames
        if frames:
            instance = frames[-1][0]
            if instance is not None:
                found = instance.klass._fields_cache.get(attr)
                if found is not None:
                    defining_class, field = found
                    if field.visibility == "private":
                        self._check_private(field, defining_class)
                    if field.strict and field.type:
                        self.check_type(
                            value, field.type,
                            f"field '{field.name}' of '{instance.klass.name}'")
                    instance.fields[field.slot] = value
                    return
                self._member_set(instance, attr, value)
                return
        raise Errors.RuntimeError("'this' can only be used inside an instance method")

    def _invoke_method_values(self, info: MethodInfo, instance, values: list, kwargs=None):
        values = self._bind_kwargs(info.params, values, kwargs)
        if info.strict:
            self._check_param_types(info.name, info.params,
                                    info.param_types, values)
        decorated = info.decorated
        result = None
        if decorated is not None:
            frames = self.method_frames
            frame = (instance, info.defining_class, info)
            frames.append(frame)
            try:
                # Wrappers created at class-definition time also get the
                # invocation frame, so `this` and `::Method()` work in them.
                if type(decorated) is Function:
                    result = decorated.code(
                        self, decorated.closure, values, frame)
                else:
                    result = self.call_value(decorated, values)
            finally:
                frames.pop()
        else:
            result = info.code(
                self, info.closure, values,
                (instance, info.defining_class, info))
        if info.strict and info.return_type:
            self.check_type(
                result, info.return_type, f"return value of '{info.name}'")
        return result

    def apply_decorators(self, env, decorators: list, value):
        """Apply ``@decorator`` expressions to ``value``, bottom-up.

        Each item in ``decorators`` is a compiled ``(env) -> decorator``
        callable, listing the decorators from top to bottom, so they are
        applied in reverse order: ``@a @b fn f`` is ``a(b(f))``.
        """
        for decorator in reversed(decorators):
            value = self.call_value(decorator(env), [value])
        return value

    def _current_frame(self):
        return self.method_frames[-1] if self.method_frames else None

    def current_instance(self):
        frames = self.method_frames
        if frames:
            frame = frames[-1]
            if frame[0] is not None:
                return frame[0]
        raise Errors.RuntimeError("'this' can only be used inside an instance method")

    def new_value(self, name, target, values: list, kwargs=None):
        if type(target) is KoskriptClass:
            return self._instantiate(target, values, kwargs)
        if inspect.isclass(target):
            if kwargs:
                return target(*values, **kwargs)
            return target(*values)
        raise Errors.RuntimeError(f"'{name}' is not a class")

    # CLASS EXPRESSIONS #########################################################

    def define_class(self, name, parent_name, parent, closure, field_specs,
                     method_specs, constructor_spec, constructor_count,
                     strict=False):
        if parent is not None and not isinstance(parent, KoskriptClass):
            raise Errors.RuntimeError(f"'{parent_name}' is not a class")

        klass = KoskriptClass(name=name, parent=parent)
        klass.closure = closure

        for field, value_code, value_scope, const in field_specs:
            info = FieldInfo(field.name, field.value, field.modifiers,
                             type=field.type, strict=strict)

            if info.static:
                raise Errors.RuntimeError(
                    f"field '{field.name}' cannot be static (only methods can be static)")

            if info.name in klass.fields or info.name in klass.methods:
                raise Errors.RuntimeError(
                    f"'{info.name}' is already defined in class '{name}'")

            if parent is not None and (
                    parent.find_field(info.name) is not None
                    or parent.find_method(info.name) is not None):
                raise Errors.RuntimeError(
                    f"field '{info.name}' shadows an inherited member of '{parent.name}'")

            info.defining_class = klass
            info.code = value_code
            info.meta = value_scope
            info.const = const
            info.slot = klass.field_count
            klass.field_count += 1
            klass.fields[info.name] = info

        for method, code, decorators in method_specs:
            info = MethodInfo(
                method.name, method.params, method.body,
                method.modifiers, is_constructor=False,
                param_types=method.param_types,
                return_type=method.return_type, strict=strict
            )

            if info.name in klass.methods or info.name in klass.fields:
                raise Errors.RuntimeError(
                    f"'{info.name}' is already defined in class '{name}'")

            if parent is not None:
                if parent.find_field(info.name) is not None:
                    raise Errors.RuntimeError(
                        f"method '{info.name}' shadows an inherited field of '{parent.name}'")

                inherited = parent.find_method(info.name)
                if inherited is not None and inherited.static != info.static:
                    kind = "static" if inherited.static else "instance"
                    raise Errors.RuntimeError(
                        f"cannot override {kind} method '{info.name}' of '{parent.name}' "
                        f"with a {'static' if info.static else 'instance'} method")

            info.defining_class = klass
            info.closure = klass.closure
            info.code = code
            if decorators:
                info.decorated = self.apply_decorators(
                    closure, decorators, MethodTarget(self, info))
            klass.methods[info.name] = info

        if constructor_count > 1:
            raise Errors.RuntimeError(
                f"class '{name}' defines more than one constructor")

        if constructor_spec is not None:
            method, code = constructor_spec
            constructor = MethodInfo(
                method.name, method.params, method.body,
                method.modifiers, is_constructor=True,
                param_types=method.param_types,
                return_type=method.return_type, strict=strict
            )

            if constructor.static:
                raise Errors.RuntimeError("a constructor cannot be static")

            constructor.defining_class = klass
            constructor.closure = klass.closure
            constructor.code = code
            klass.constructor = constructor

        # Classes are immutable once defined, so the inherited lookups can be
        # flattened now and every field/method access is a plain dict lookup.
        klass._build_lookup_cache()
        return klass

    def _instantiate(self, klass: KoskriptClass, values: list, kwargs=None) -> KoskriptInstance:
        instance = KoskriptInstance(klass)

        # Field initializers and their slots are fixed after the class is
        # defined, so they are split into constant and dynamic groups and
        # cached on first instantiation.
        specs = klass._init_specs
        if specs is None:
            const_fields, dyn_fields = [], []
            for defining_class in klass.mro():
                closure = defining_class.closure
                for info in defining_class.fields.values():
                    if info.const is not UNBOUND:
                        const_fields.append((info.slot, info, info.const))
                    else:
                        dyn_fields.append((info.slot, closure, info))
            specs = (const_fields, dyn_fields)
            klass._init_specs = specs

        const_fields, dyn_fields = specs
        fields = instance.fields
        for slot, info, value in const_fields:
            if info.strict and info.type:
                self.check_type(
                    value, info.type,
                    f"field '{info.name}' of '{klass.name}'")
            fields[slot] = value

        frames = self.method_frames
        for slot, closure, info in dyn_fields:
            env = Scope(closure, info.meta)
            frames.append((instance, info.defining_class, None))
            try:
                value = info.code(env)
                if info.strict and info.type:
                    self.check_type(
                        value, info.type,
                        f"field '{info.name}' of '{klass.name}'")
                fields[slot] = value
            finally:
                frames.pop()

        constructor = klass._ctor_cache
        if constructor is None:
            klass.find_constructor()
            constructor = klass._ctor_cache
        if constructor is not False:
            if constructor.visibility == "private":
                self._check_private(constructor, constructor.defining_class)
            bound = self._bind_kwargs(constructor.params, values, kwargs)
            if constructor.strict:
                self._check_param_types(
                    constructor.name, constructor.params,
                    constructor.param_types, bound)
            constructor.code(
                self, constructor.closure, bound,
                (instance, constructor.defining_class, constructor))

        return instance

    def _method_call_values(self, name: str, values: list, kwargs=None):
        frame = self._current_frame()

        if frame is None or frame[1] is None:
            raise Errors.RuntimeError("'::' can only be used inside a class method")

        if frame[0] is None:
            raise Errors.RuntimeError(f"cannot call instance method '{name}' from a static method")

        # Private methods are resolved non-virtually in their defining class;
        # public ones use dynamic dispatch on the actual instance class.
        info = None
        own = frame[1].find_method(name)
        if own is not None and own.visibility == "private":
            info = own

        if info is None:
            info = frame[0].klass.find_method(name)

        if info is None:
            raise Errors.RuntimeError(f"method '{name}' is not defined in '{frame[1].name}'")

        if info.static:
            raise Errors.RuntimeError(f"'{name}' is static, call it as .{name}()")

        self._check_private(info, info.defining_class)
        return self._invoke_method_values(info, frame[0], values, kwargs)

    def _bound_method_call_values(self, container, name: str, values: list, kwargs=None):
        if type(container) is KoskriptInstance:
            info = container.klass.find_method(name)
            if info is None:
                raise Errors.RuntimeError(
                    f"method '{name}' is not defined on '{container.klass.name}'")

            if info.static:
                raise Errors.RuntimeError(
                    f"'{name}' is static, call it as '{container.klass.name}.{name}()'")

            self._check_private(info, info.defining_class)
            return self._invoke_method_values(info, container, values, kwargs)

        if type(container) is KoskriptClass:
            info = container.find_method(name)
            if info is None:
                raise Errors.RuntimeError(
                    f"method '{name}' is not defined on '{container.name}'")

            if info.static:
                raise Errors.RuntimeError(
                    f"'{name}' is static, call it as '{container.name}.{name}()'")

            raise Errors.RuntimeError(
                f"'{name}' is an instance method, call it on an instance of '{container.name}'")

        method = self._python_getattr(container, name)

        if not callable(method):
            raise Errors.RuntimeError(
                f"'{name}' is not a method of {type(container).__name__}")

        if kwargs:
            return method(*values, **kwargs)
        return method(*values)

    def _super_call_values(self, name: str, values: list, kwargs=None):
        frame = self._current_frame()

        if frame is None or frame[0] is None:
            raise Errors.RuntimeError("'super::' can only be used inside an instance method")

        parent = frame[1].parent if frame[1] else None
        if parent is None:
            raise Errors.RuntimeError(f"class '{frame[1].name}' has no parent class")

        if name == "constructor":
            if frame[2] is None or not frame[2].is_constructor:
                raise Errors.RuntimeError(
                    "'super::constructor()' can only be called from a constructor")

            constructor = parent.find_constructor()
            if constructor is None:
                raise Errors.RuntimeError(f"class '{parent.name}' has no constructor")

            self._check_private(constructor, constructor.defining_class)
            self._invoke_method_values(constructor, frame[0], values, kwargs)
            return frame[0]

        info = parent.find_method(name)
        if info is None:
            raise Errors.RuntimeError(f"method '{name}' is not defined in '{parent.name}'")

        if info.static:
            raise Errors.RuntimeError(f"'{name}' is static, call it as .{name}()")

        self._check_private(info, info.defining_class)
        return self._invoke_method_values(info, frame[0], values, kwargs)

    def _static_ref_value(self, name: str):
        frame = self._current_frame()

        if frame is None or frame[1] is None:
            raise Errors.RuntimeError("'.' static calls can only be used inside a class method")

        info = frame[1].find_method(name)
        if info is None:
            raise Errors.RuntimeError(f"static method '{name}' is not defined in '{frame[1].name}'")

        if not info.static:
            raise Errors.RuntimeError(f"'{name}' is not static, call it as ::{name}()")

        self._check_private(info, info.defining_class)
        return BoundMethod(None, info)

    # MEMBERS ###################################################################

    def _check_private(self, info_or_field, defining_class):
        if info_or_field.visibility != "private":
            return

        frame = self._current_frame()
        if frame is None or frame[1] is not defining_class:
            raise Errors.RuntimeError(
                f"'{info_or_field.name}' is private to '{defining_class.name}' and cannot be accessed from outside")

    def _member_get(self, container, attr: str):
        kind = type(container)

        if kind is dict:
            try:
                return container[attr]
            except KeyError:
                raise Errors.RuntimeError(
                    f"no member with the value '{attr}' is defined on {container}")

        if kind is KoskriptInstance:
            klass = container.klass
            found = klass._fields_cache.get(attr)
            if found is not None:
                defining_class, field = found
                if field.visibility == "private":
                    self._check_private(field, defining_class)
                return container.fields[field.slot]

            info = klass._methods_cache.get(attr)
            if info is not None:
                if info.static:
                    raise Errors.RuntimeError(
                        f"'{attr}' is static, call it as '{klass.name}.{attr}()'")
                self._check_private(info, info.defining_class)
                return BoundMethod(container, info)

            raise Errors.RuntimeError(
                f"'{attr}' is not defined on '{klass.name}'")

        if kind is ErrorInstance:
            fields = container.fields
            if attr in fields:
                return fields[attr]
            if attr == "name":
                return container.type.name
            if attr == "native":
                return container.native
            if attr == "message":
                return None
            raise Errors.RuntimeError(
                f"error '{container.type.name}' has no member '{attr}'")

        if kind is KoskriptClass:
            info = container.find_method(attr)
            if info is None:
                raise Errors.RuntimeError(
                    f"'{container.name}' has no member '{attr}'")

            if not info.static:
                raise Errors.RuntimeError(
                    f"'{attr}' is an instance method, call it on an instance of '{container.name}'")

            self._check_private(info, info.defining_class)
            return BoundMethod(None, info)

        if kind is Module:
            scope = container.scope
            index = scope.meta.names.get(attr)
            if index is None or scope.values[index] is UNBOUND:
                raise Errors.RuntimeError(
                    f"module '{container.name}' has no member '{attr}'")
            return scope.values[index]

        if kind is Namespace:
            scope = container.scope
            index = scope.meta.names.get(attr)
            if index is None or scope.values[index] is UNBOUND:
                raise Errors.RuntimeError(
                    f"namespace '{container.name}' has no member '{attr}'")
            return scope.values[index]

        if container is None:
            raise Errors.MismatchType("cannot access members on null")

        return self._python_getattr(container, attr)

    def _python_getattr(self, container, attr: str):
        if isinstance(container, str) and attr in ("format", "format_map"):
            # str.format traverses attributes inside CPython, outside the
            # checks below; route it through the safe formatter instead.
            text = container
            if attr == "format":
                return lambda *args, **kwargs: _SafeFormatter().format(
                    text, *args, **kwargs)
            return lambda mapping: _SafeFormatter().vformat(
                text, (), mapping)

        if attr.startswith("__") and attr.endswith("__"):
            raise Errors.RuntimeError(
                f"access to dunder attribute '{attr}' is not allowed")

        if _is_forbidden_attr(attr):
            raise Errors.RuntimeError(
                f"access to attribute '{attr}' is not allowed")

        try:
            return getattr(container, attr)
        except AttributeError:
            raise Errors.RuntimeError(
                f"'{attr}' is not defined on {type(container).__name__}")

    def _member_set(self, container, attr: str, value):
        kind = type(container)

        if kind is dict:
            container[attr] = value
            return

        if kind is KoskriptInstance:
            klass = container.klass
            found = klass._fields_cache.get(attr)
            if found is None:
                raise Errors.RuntimeError(
                    f"'{attr}' is not a field of '{klass.name}'")

            defining_class, field = found
            if field.visibility == "private":
                self._check_private(field, defining_class)
            if field.strict and field.type:
                self.check_type(
                    value, field.type,
                    f"field '{field.name}' of '{klass.name}'")
            container.fields[field.slot] = value
            return

        if kind is ErrorInstance:
            if attr == "name":
                raise Errors.RuntimeError(
                    "the name of an error cannot be modified")
            if attr == "native":
                raise Errors.ProtectedObject(
                    "the native exception of an error cannot be modified")
            container.fields[attr] = value
            return

        if kind is Module:
            scope = container.scope
            meta = scope.meta
            index = meta.names.get(attr)
            if index is None or scope.values[index] is UNBOUND:
                raise Errors.RuntimeError(
                    f"module '{container.name}' has no member '{attr}'")
            if index in meta.readonly:
                raise Errors.ProtectedObject("cannot modify a constant value.")
            scope.values[index] = value
            return

        if kind is Namespace:
            raise Errors.ProtectedObject(
                f"namespace '{container.name}' members cannot be modified")

        if container is None:
            raise Errors.MismatchType("cannot assign members on null")

        # K-05: never setattr on host objects. Scripts may only write
        # Koskript values (handled above: maps, instance fields, error
        # fields, module members); host state stays writable only from
        # host code itself.
        raise Errors.ProtectedObject(
            f"cannot assign member '{attr}' on host object of type "
            f"{type(container).__name__}")
