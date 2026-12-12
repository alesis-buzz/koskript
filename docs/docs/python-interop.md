# Python Interop

Koskript is designed to be embedded: any Python value or callable you expose
becomes available to scripts. Values are wrapped in a `KoskriptObject`
automatically, so you can pass plain functions and objects.

## Registering values

```python
import math
import time
from koskript import KoskriptRuntime

runtime = KoskriptRuntime({
    "print": print,
    "sqrt": math.sqrt,
})

# register() is chainable
runtime.register("now", time.time)

# item assignment works too
runtime["pi"] = math.pi
```

Scripts see them as regular globals:

```koskript
print(sqrt(16))
print(now() > 0)
```

You can also register many values at once and override existing names:

```python
runtime.register_many({"sqrt": math.isqrt})   # replaces the previous sqrt
```

## Python objects

Objects are exposed as-is. Attribute access, method calls and item access work
in scripts, and mutating attributes from Python is visible both ways.
Attribute writes from scripts on host objects are rejected (see
[Python classes](#python-classes) below); host code can still mutate its own
objects, including from methods called by scripts:

```python
class Session:
    def __init__(self):
        self.user = "guest"
        self.log = []

    def login(self, name):
        self.user = name
        self.log.append(name)
        return True


runtime = KoskriptRuntime({"session": Session()})
runtime.execute("""
print(session.user)        // guest
session.login("aleix")
// session.count = 1   // rejected: host objects are read-only to scripts
print(len(session.log))    // 1
""")
```

Instances returned by registered functions work the same way, and so do
registered Python classes.

## Python classes

Python classes can be instantiated from scripts with `new`, and their
attributes and methods behave like native ones:

```python
class Counter:
    VERSION = 2

    def __init__(self, start=0):
        self.count = start

    def bump(self, n=1):
        self.count += n
        return self.count

    @staticmethod
    def make(start=0):
        return Counter(start)


runtime = KoskriptRuntime({"Counter": Counter})
runtime.execute("""
const c = new Counter(5)
print(c.count)            // 5
print(c.bump())           // 6
print(c.bump(4))          // 10
print(Counter.VERSION)    // 2
print(Counter.make(7).count)  // 7
""")
```

Details and limits:

- `new PyClass(args)` calls the Python constructor with positional arguments.
- Attribute reads use `getattr`. Attribute writes from scripts are only
  allowed on Koskript values (maps, instance fields, error fields and module
  members); writes on host (Python) objects raise `ProtectedObject`. Note
  that this only blocks attribute assignment: mutable host collections
  exposed by reference (a list passed to a script, or a host dict used as a
  map) can still be mutated through their mutating methods or item/field
  writes, because Koskript maps are Python dicts and values are passed
  as-is. Do not expose shared mutable state to untrusted scripts. Host code
  can still mutate its own objects from Python, including from methods
  called by scripts.
- Static attributes and static methods are available from the class.
- Private attributes (starting with `_`), `mro`, and the frame attributes
  (`f_*`, `gi_*`, `cr_*`, `ag_*`, `tb_*`, `co_*`) are blocked, so scripts cannot reach Python
  internals such as `__class__` or `__dict__`. The same policy applies to
  attribute traversal inside `str.format` / `str.format_map` fields.
- A Koskript class cannot `extends` a Python class.
- Exceptions raised inside Python code propagate to the host as regular Python
  exceptions; they are not wrapped in `koskript.Errors`.

## Python wrappers and decorators

Any registered Python callable can be used as a decorator from scripts.
Koskript wrappers are plain functions, so they can also be called from Python
directly:

```python
def logged(fn):
    def wrapper(*args):
        print("before")
        return fn(*args)
    return wrapper


runtime = KoskriptRuntime({"logged": logged})
runtime.execute("""
@logged
fun greet(name) { return "hi " + name }

wrapper add_two(x) { x + 2 }
""")

runtime.execute('greet("Ana")')   # prints "before", returns "hi Ana"
runtime["add_two"](3)             # 5
```

Decorator factories work as well: `@prefixed(">> ")` calls `prefixed(">> ")`
first and applies the returned callable to the function. Decorators run once,
when the definition executes.

When a Python decorator wraps a Koskript method, calling the target value from
Python runs the original method with its instance bound, so `this` and
`::Method()` keep working inside it.

## Type names

`type(value)` returns a Koskript type name for native values and the Python
type name for everything else:

```koskript
type({})          // map
type("x")         // string
type(b"x")        // bytes
```

Python `bytes` and `bytearray` values report `bytes` and render as hex, so
they can be passed to scripts, indexed, iterated and converted with the
[`bytes` namespace](standard-library.md#bytes).

```python
runtime = KoskriptRuntime({"session": Session(), "Session": Session})
runtime.execute('type(session)')   # "Session"
runtime.execute('type(Session)')   # "class"
```

## Iterables

`for` accepts any Python iterable, and `foreach` accepts any object with an
`items()` method, so generators, ranges and custom containers work naturally:

```python
runtime = KoskriptRuntime({"ports": range(8000, 8003)})
runtime.execute("""
for (port in ports) {
    print(port)
}
""")
```
