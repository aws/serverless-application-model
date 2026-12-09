"""The invariants CowPaths rests on, as tests, and the same checks for py27dict's NativePaths when py27dict is
installed (each class-level test runs for every copy-on-write paths class available).

1. A frozen item's storage value (`_Lazy.INSTANCE`, or py27dict's `LAZY`) raises on any use but `is`.
2. Every dict method that reads a value or writes the storage is overridden by the class, or vetted on
   Py27Dict, so a new dict method in a later Python fails here until someone looks at it. NativePaths
   inherits none from Py27Dict: py27dict.CowDict owns them all.
3. No code in samtranslator/ calls dict's methods unbound (`dict.get(paths, k)`) or through `super()` on a
   dict subclass, outside py27hash_fix.py, where each use is listed with its reason.
4. A translate reads at most 2 frozen items per event: editor code that reads every item per event (O(N)
   Python per event, with correct output) fails here instead of only in a timing run. It runs on the class
   adopt_paths uses (NativePaths with py27dict, else CowPaths).
"""

import ast
import copy
import importlib
import inspect
import json
import pickle
import pkgutil
import pydoc
from pathlib import Path
from unittest import TestCase, skipIf
from unittest.mock import MagicMock, patch

import samtranslator
from parameterized import parameterized
from samtranslator.translator.transform import transform
from samtranslator.utils import py27hash_fix
from samtranslator.utils.py27hash_fix import (
    PATHS_CLASS,
    CowPaths,
    NativePaths,
    Py27Dict,
    _Lazy,
    _storage_repr,
)
from samtranslator.yaml_helper import yaml_parse


class _Impl:
    """One copy-on-write paths class, with its placeholder and what that placeholder says."""

    def __init__(self, cls, lazy, lazy_type, storage_repr, refused, frozen_repr):
        self.cls = cls
        self.lazy = lazy
        self.lazy_type = lazy_type
        self.storage_repr = storage_repr
        self.refused = refused
        self.frozen_repr = frozen_repr


_IMPLS = {
    "CowPaths": _Impl(
        CowPaths,
        _Lazy.INSTANCE,
        _Lazy,
        _storage_repr,
        "CowPaths storage read directly; use the mapping methods",
        "<frozen path item>",
    )
}
if NativePaths is not None:
    import py27dict

    _IMPLS["NativePaths"] = _Impl(
        NativePaths,
        py27dict.LAZY,
        py27dict.Lazy,
        py27dict.storage_repr,
        "CowDict storage read directly; use the mapping methods",
        "<frozen item>",
    )
_NAMES = [(n,) for n in _IMPLS]


def _lazy_paths(impl):
    """A copy of `impl`'s class whose items are all frozen (every storage value is the placeholder), and its
    Py27Dict twin."""
    docs = []
    for adopt in (False, True):
        doc = Py27Dict()
        doc["paths"] = Py27Dict()
        doc["paths"]["/a"] = Py27Dict({"get": {"x": 1}})
        doc["paths"]["/b"] = {"post": [1, 2]}
        doc["paths"]["/c"] = {}
        if adopt:
            doc["paths"] = impl.cls.adopt(doc["paths"])
        docs.append(copy.deepcopy(doc)["paths"])
    plain, cow = docs
    assert type(cow) is impl.cls
    assert all(dict.__getitem__(cow, k) is impl.lazy for k in dict.keys(cow))
    return plain, cow


def _order_and_items(d):
    return list(d.keys()), [(k, d[k]) for k in d]


class TestPathsClasses(TestCase):
    def test_every_class_is_tested(self):
        self.assertEqual(set(py27hash_fix.COW_PATHS_TYPES), {i.cls for i in _IMPLS.values()})
        self.assertIn(PATHS_CLASS, py27hash_fix.COW_PATHS_TYPES)


class TestLoudSentinel(TestCase):
    @parameterized.expand(_NAMES)
    def test_every_use_but_is_raises(self, name):
        impl = _IMPLS[name]
        x = impl.lazy
        uses = {
            "isinstance(x, dict)": lambda: isinstance(x, dict),
            "isinstance(x, (list, dict))": lambda: isinstance(x, (list, dict)),
            "x.__class__": lambda: x.__class__,
            "getattr(x, 'get', None)": lambda: getattr(x, "get", None),
            "hasattr(x, 'keys')": lambda: hasattr(x, "keys"),
            "bool(x)": lambda: bool(x),
            "if x": lambda: 1 if x else 0,
            "x == {}": lambda: x == {},
            "{} == x": lambda: {} == x,
            "x != 1": lambda: x != 1,
            "hash(x)": lambda: hash(x),
            "{x}": lambda: {x},
            "iter(x)": lambda: iter(x),
            "len(x)": lambda: len(x),
            "repr(x)": lambda: repr(x),
            "str(x)": lambda: str(x),
            "format(x)": lambda: format(x),
            "f-string": lambda: f"{x}",
            "copy.copy(x)": lambda: copy.copy(x),
            "copy.deepcopy(x)": lambda: copy.deepcopy(x),
            "pickle.dumps(x)": lambda: pickle.dumps(x),
            "json.dumps(x)": lambda: json.dumps(x),
            "json.dumps([x])": lambda: json.dumps([x]),
        }
        for label, use in uses.items():
            with self.subTest(label), self.assertRaisesRegex(RuntimeError, impl.refused):
                use()

    @parameterized.expand(_NAMES)
    def test_what_stays_safe(self, name):
        impl = _IMPLS[name]
        lazy = impl.lazy
        # exact-type checks never look at the object's attributes
        self.assertIs(type(lazy), impl.lazy_type)
        self.assertTrue(isinstance(lazy, impl.lazy_type))
        self.assertEqual(impl.storage_repr(lazy), impl.frozen_repr)
        self.assertEqual(impl.storage_repr({"a": 1}), "{'a': 1}")
        # identity, as the classes use it; containers compare by identity first
        self.assertTrue(lazy in [lazy])
        self.assertIs(dict.fromkeys(["/a"], lazy)["/a"], lazy)

    @parameterized.expand(_NAMES)
    def test_a_raw_storage_read_raises(self, name):
        impl = _IMPLS[name]
        _, cow = _lazy_paths(impl)
        raw = dict.get(cow, "/a")
        with self.assertRaisesRegex(RuntimeError, impl.refused):
            isinstance(raw, dict)
        with self.assertRaisesRegex(RuntimeError, impl.refused):
            json.dumps(dict(dict.items(cow)))
        self.assertIsInstance(cow["/a"], Py27Dict)  # through the methods: the item

    def test_module_introspection_never_meets_it(self):
        # bin/public_interface.py (the check-compatibility job) and pydoc pass every module global to an
        # isinstance() predicate, which raises on the placeholder: no samtranslator module may hold it.
        def predicate(obj):
            return inspect.ismethod(obj) or inspect.isfunction(obj) or inspect.isclass(obj)

        for info in pkgutil.walk_packages(samtranslator.__path__, "samtranslator."):
            module = importlib.import_module(info.name)
            with self.subTest(info.name):
                inspect.getmembers(module, predicate)
        pydoc.render_doc(py27hash_fix)


# The attributes of `dict` (dir(dict), object's included) by where CowPaths gets them.
#
# Resolved on Py27Dict, and safe on a CowPaths: each reads values only through self[k] and writes only
# through self[k] = v, del self[k] or clear(), which CowPaths overrides. NativePaths takes none of these
# from Py27Dict.
_VIA_PY27DICT = {
    "__iter__": "the key table's keys; reads no value",
    "keys": "the key table's keys; reads no value",
    "values": "[self[k] for k in self]",
    "items": "[(k, self[k]) for k in self]",
    "update": "self[k] = v for each item, after merging the keys into the key table",
    "setdefault": "`in`, then self[key] = default and self[key]",
    "popitem": "self[key], then del self[key]",
    "copy": "a new Py27Dict filled from self.items()",
    "__str__": "self[key] for each key",
    "__repr__": "__str__",
}
# dict's or object's own, and safe: none reads a value or writes the storage past the class's methods.
_SAFE = {
    "__class__": "the type",
    "__class_getitem__": "dict[...] typing alias",
    "__contains__": "keys only",
    "__len__": "the number of keys",
    "__sizeof__": "the storage's size",
    "__reversed__": "keys only (in storage order, as on Py27Dict)",
    "__new__": "allocates empty storage; __init__ or adopt fills it",
    "fromkeys": "on a dict subclass, builds cls() and fills it with __setitem__ (tested below)",
    "__lt__": "dict defines no ordering: NotImplemented",
    "__le__": "dict defines no ordering: NotImplemented",
    "__gt__": "dict defines no ordering: NotImplemented",
    "__ge__": "dict defines no ordering: NotImplemented",
    "__getattribute__": "instance attributes; no storage",
    "__setattr__": "instance attributes; no storage",
    "__delattr__": "instance attributes; no storage",
    "__dir__": "attribute names",
    "__doc__": "the docstring",
    "__format__": "object's: str(self), which is Py27Dict.__str__ (CowPaths) or CowDict.__str__ (NativePaths)",
    "__getstate__": "object's: the instance __dict__, no storage; copy and pickle use the class's "
    "__copy__, __deepcopy__ and __reduce_ex__ first",
    "__init_subclass__": "class creation",
    "__subclasshook__": "isinstance/issubclass hook",
}
# The names each class must define itself (NativePaths: through py27dict.CowDict).
_OVERRIDES = {
    "CowPaths": [
        "__getitem__",
        "get",
        "__setitem__",
        "__delitem__",
        "pop",
        "clear",
        "__eq__",
        "__ne__",
        "__hash__",
        "__or__",
        "__ror__",
        "__ior__",
        "__reduce__",
        "__reduce_ex__",
        "__copy__",
        "__deepcopy__",
    ],
    "NativePaths": [
        "__init__",
        "__getitem__",
        "get",
        "__setitem__",
        "__delitem__",
        "update",
        "setdefault",
        "pop",
        "popitem",
        "clear",
        "keys",
        "__iter__",
        "values",
        "items",
        "copy",
        "__copy__",
        "__reduce__",
        "__reduce_ex__",
        "__str__",
        "__repr__",
        "__or__",
        "__ror__",
        "__ior__",
        "__eq__",
        "__ne__",
        "__hash__",
        "__deepcopy__",
    ],
}


def _owner(cls, name):
    return next(c for c in cls.__mro__ if name in c.__dict__)


def _own(cls):
    """The classes whose methods count as the class's own: itself, and for NativePaths py27dict.CowDict."""
    return {c for c in cls.__mro__ if c is cls or c.__module__.startswith("py27dict")}


class TestEveryDictMethodIsCovered(TestCase):
    @parameterized.expand(_NAMES)
    def test_dir_dict(self, name):
        """Fails on a dict method nobody has looked at: a new one in a later Python, or a removed override."""
        cls = _IMPLS[name].cls
        unvetted = []
        for attr in dir(dict):
            owner = _owner(cls, attr)
            if owner in _own(cls):
                continue  # the class's own: keeps the placeholder, _mat and _pending right (test_cow_paths)
            if owner is Py27Dict and attr in _VIA_PY27DICT and cls is CowPaths:
                continue
            if owner in (dict, object) and attr in _SAFE:
                continue
            unvetted.append(f"{attr} (from {owner.__name__})")
        self.assertEqual(unvetted, [], f"classify these in _VIA_PY27DICT/_SAFE, or override them on {name}")

    @parameterized.expand(_NAMES)
    def test_overrides(self, name):
        cls = _IMPLS[name].cls
        for attr in _OVERRIDES[name]:
            self.assertIn(_owner(cls, attr), _own(cls), attr)

    @parameterized.expand(_NAMES)
    def test_union_matches_py27dict(self, name):
        impl = _IMPLS[name]
        plain, cow = _lazy_paths(impl)
        for got, want in (
            (cow | {"/z": 1}, plain | {"/z": 1}),
            ({"/y": 2} | cow, {"/y": 2} | plain),
            (Py27Dict({"/y": 2}) | cow, Py27Dict({"/y": 2}) | plain),
        ):
            self.assertIs(type(got), type(want))
            self.assertEqual(list(got.items()), list(want.items()))
        # |= on the class writes through __setitem__: the key table and _mat see the new key. (dict's own
        # |=, which Py27Dict inherits, writes the storage past the key table: not used in samtranslator/.)
        plain, cow = _lazy_paths(impl)
        cow |= {"/z": {"n": 1}}
        plain.update({"/z": {"n": 1}})
        self.assertIs(type(cow), impl.cls)
        self.assertEqual(cow._mat, {"/z"})
        self.assertEqual(list(cow.keys()), list(plain.keylist))
        self.assertEqual(_order_and_items(cow), _order_and_items(plain))
        copied = copy.deepcopy(cow)
        self.assertEqual(_order_and_items(copied), _order_and_items(plain))

    @parameterized.expand(_NAMES)
    def test_other_c_level_reads_go_through_the_methods(self, name):
        impl = _IMPLS[name]

        def into_dict(d):
            out = {}
            dict.update(out, d)
            return out

        for f in (dict.copy, dict, lambda d: {**d}, into_dict, copy.copy):
            plain, cow = _lazy_paths(impl)
            got, want = f(cow), f(plain)
            self.assertIs(type(got), type(want))
            self.assertEqual(json.dumps(got), json.dumps(want))
        plain, cow = _lazy_paths(impl)
        self.assertEqual(pickle.loads(pickle.dumps(cow)), pickle.loads(pickle.dumps(plain)))
        plain, cow = _lazy_paths(impl)
        self.assertEqual(cow.__reduce__()[:2], plain.__reduce__()[:2])
        made = impl.cls.fromkeys(["/a", "/b"], 1)
        self.assertIs(type(made), impl.cls)
        self.assertEqual(list(made.keys()), list(Py27Dict.fromkeys(["/a", "/b"], 1).keylist))
        self.assertEqual(made._mat, {"/a", "/b"})


# Uses of dict's methods past a dict subclass's own, allowed only in py27hash_fix.py, by function.
_ALLOWED_IN_PY27HASH_FIX = {
    "Py27Dict.__deepcopy__": "Py27Dict's own storage; CowPaths overrides __deepcopy__",
    "Py27Dict.__reduce__": "object's reduce; CowPaths overrides __reduce__",
    "Py27Dict.__setitem__": "writes a value; CowPaths.__setitem__ then updates _mat",
    "Py27Dict.__delitem__": "removes a key; CowPaths.__delitem__ then updates _mat",
    "Py27Dict.clear": "empties the storage; CowPaths.clear resets _frozen and _mat",
    "Py27Dict.pop": "Py27Dict's own storage; CowPaths overrides pop",
    "_unshared": "walks only exact dict and Py27Dict containers, never a CowPaths",
    "_copies_to_itself": "walks only exact dict and Py27Dict containers, never a CowPaths",
    "CowPaths.__init__": "Py27Dict.__init__, which writes through __setitem__",
    "CowPaths.adopt": "reads an exact Py27Dict, writes the new CowPaths' storage",
    "CowPaths.__getitem__": "the one read of a storage value: `is _Lazy.INSTANCE` first",
    "CowPaths.__setitem__": "Py27Dict.__setitem__, then _mat",
    "CowPaths.__delitem__": "Py27Dict.__delitem__, then _mat",
    "CowPaths.clear": "Py27Dict.clear, then _frozen and _mat",
    "CowPaths._as_py27dict": "storage keys only; values through self[k]",
    "CowPaths.__or__": "on the equivalent Py27Dict",
    "CowPaths.__ror__": "on the equivalent Py27Dict",
    "CowPaths.__eq__": "after reading every item through self[k]",
    "CowPaths.__deepcopy__": "storage values of `_mat` keys only (real objects), and the new copy's storage",
}
_DICT_LIKE = {"dict", "Py27Dict", "CowPaths", "NativePaths", "OrderedDict", "defaultdict", "Counter", "UserDict"}
_DICT_ATTRS = set(dir(dict))


def _base_names(cls):
    out = set()
    for b in cls.bases:
        if isinstance(b, ast.Name):
            out.add(b.id)
        elif isinstance(b, ast.Attribute):
            out.add(b.attr)
    return out


class _DictBypasses(ast.NodeVisitor):
    """Uses of dict's methods past a subclass's own: `dict.<method>`, `super(<dict-like>, x).<method>`, and
    `super().<method>` in a dict subclass (all but a bare `super().__init__()`)."""

    def __init__(self, dict_like):
        self.dict_like = dict_like
        self.scope = []
        self.in_dict_class = []
        self.found = []  # (qualname, line, source text)

    def _add(self, node):
        self.found.append((".".join(self.scope) or "<module>", node.lineno, ast.unparse(node)))

    def visit_ClassDef(self, node):
        self.scope.append(node.name)
        self.in_dict_class.append(bool(_base_names(node) & self.dict_like))
        self.generic_visit(node)
        self.in_dict_class.pop()
        self.scope.pop()

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Attribute(self, node):
        v = node.value
        if isinstance(v, ast.Name) and v.id == "dict" and node.attr in _DICT_ATTRS and node.attr != "fromkeys":
            self._add(node)  # fromkeys builds a new dict from an iterable
        elif isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "super":
            explicit = bool(v.args) and isinstance(v.args[0], ast.Name) and v.args[0].id in self.dict_like
            implicit = not v.args and bool(self.in_dict_class) and self.in_dict_class[-1]
            if (explicit or implicit) and node.attr in _DICT_ATTRS:
                self._add(node)
        self.generic_visit(node)

    def visit_Call(self, node):
        # a bare super().__init__() in a dict subclass writes nothing
        f = node.func
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "__init__"
            and isinstance(f.value, ast.Call)
            and isinstance(f.value.func, ast.Name)
            and f.value.func.id == "super"
            and not f.value.args
            and not node.args
            and not node.keywords
        ):
            return
        self.generic_visit(node)


def _dict_like_classes(trees):
    """Every class in `trees` that is a dict by its base names, transitively, plus the builtin ones."""
    names = set(_DICT_LIKE)
    classes = [n for t in trees.values() for n in ast.walk(t) if isinstance(n, ast.ClassDef)]
    grew = True
    while grew:
        grew = False
        for c in classes:
            if c.name not in names and _base_names(c) & names:
                names.add(c.name)
                grew = True
    return names


def scan_dict_bypasses(root):
    """{relative path: [(qualname, line, text)]} of every use `_DictBypasses` finds under `root`."""
    trees = {p.relative_to(root).as_posix(): ast.parse(p.read_text(), str(p)) for p in sorted(root.rglob("*.py"))}
    dict_like = _dict_like_classes(trees)
    out = {}
    for rel, tree in trees.items():
        v = _DictBypasses(dict_like)
        v.visit(tree)
        if v.found:
            out[rel] = v.found
    return out


_PY27HASH_FIX = "samtranslator/utils/py27hash_fix.py"


class TestNoDictBypassesInSamtranslator(TestCase):
    def test_scan(self):
        root = Path(samtranslator.__file__).parent
        found = {f"samtranslator/{rel}": uses for rel, uses in scan_dict_bypasses(root).items()}
        inside = found.pop(_PY27HASH_FIX, [])
        self.assertEqual(found, {}, "call the mapping's own methods; dict's unbound ones skip CowPaths'")
        unlisted = [u for u in inside if u[0] not in _ALLOWED_IN_PY27HASH_FIX]
        self.assertEqual(unlisted, [], f"list each in _ALLOWED_IN_PY27HASH_FIX with its reason ({_PY27HASH_FIX})")
        stale = sorted(set(_ALLOWED_IN_PY27HASH_FIX) - {u[0] for u in inside})
        self.assertEqual(stale, [], "allowed uses that are gone")

    def test_scan_finds_each_kind(self):
        src = (
            "class P(Py27Dict):\n"
            "    def f(self):\n"
            "        super().__init__()\n"  # allowed
            "        return super().items()\n"  # found
            "class Q(P):\n"
            "    def g(self):\n"
            "        return super().get(1)\n"  # found: Q is a dict through P
            "class S(str):\n"
            "    def h(self):\n"
            "        return super().upper()\n"  # not a dict
            "def i(paths, k):\n"
            "    a = dict.get(paths, k)\n"  # found
            "    b = map(dict.__getitem__, [paths])\n"  # found
            "    c = super(Py27Dict, paths).__setitem__(k, a)\n"  # found
            "    return dict.fromkeys([k]), a, b, c\n"  # allowed
        )
        tree = ast.parse(src)
        v = _DictBypasses(_dict_like_classes({"m.py": tree}))
        v.visit(tree)
        self.assertEqual(
            [(q, line) for q, line, _ in v.found],
            [("P.f", 4), ("Q.g", 7), ("i", 12), ("i", 13), ("i", 14)],
        )


# Generated templates with N functions, each with one API event, at a size a unit test can afford.
def _scaled_template(family, n):
    out = ["Transform: AWS::Serverless-2016-10-31\nResources:\n"]
    if family == "explicit_api_auth":
        out.append(
            "  MyApi:\n    Type: AWS::Serverless::Api\n    Properties:\n      StageName: prod\n"
            "      Auth:\n        DefaultAuthorizer: MyCognitoAuth\n        Authorizers:\n"
            "          MyCognitoAuth:\n"
            "            UserPoolArn: arn:aws:cognito-idp:us-east-1:123456789012:userpool/us-east-1_abc\n"
        )
    event = {
        "implicit_api": "Type: Api\n          Properties:\n            Path: /p{i}\n            Method: get\n",
        "explicit_api_auth": "Type: Api\n          Properties:\n            RestApiId: !Ref MyApi\n"
        "            Path: /p{i}\n            Method: get\n",
        "http_api": "Type: HttpApi\n          Properties:\n            Path: /p{i}\n            Method: GET\n",
    }[family]
    for i in range(n):
        out.append(
            f"  Fn{i}:\n    Type: AWS::Serverless::Function\n    Properties:\n      CodeUri: s3://bucket/key{i}.zip\n"
            "      Handler: index.handler\n      Runtime: python3.12\n"
            "      Events:\n        Api:\n          " + event.format(i=i)
        )
    return "".join(out)


class TestFrozenItemReadsPerEvent(TestCase):
    """At most 2 frozen-item reads (materializations) per event, on the class adopt_paths uses. With
    py27dict, its own counters must agree with the patched count."""

    N = 50

    def _count(self, family):
        cls = PATHS_CLASS
        lazy = next(i.lazy for i in _IMPLS.values() if i.cls is cls)
        counts = {"materialize": 0, "copies": 0}
        get, deepcopy = cls.__getitem__, cls.__deepcopy__

        def counting_get(self, key):
            if dict.__getitem__(self, key) is lazy:
                counts["materialize"] += 1
            return get(self, key)

        def counting_deepcopy(self, memo):
            counts["copies"] += 1
            return deepcopy(self, memo)

        loader = MagicMock()
        loader.load.return_value = {
            "AWSLambdaBasicExecutionRole": "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
        }
        if cls is NativePaths:
            cls.flavor.reset_counters()
        with (
            patch.object(cls, "__getitem__", counting_get),
            patch.object(cls, "__deepcopy__", counting_deepcopy),
            patch("samtranslator.translator.arn_generator._get_region_from_session", return_value="us-east-1"),
            patch("boto3.session.Session.region_name", "us-east-1"),
        ):
            out = transform(yaml_parse(_scaled_template(family, self.N)), {}, loader)
        self.assertEqual(sum(r["Type"] == "AWS::Lambda::Permission" for r in out["Resources"].values()), self.N)
        if cls is NativePaths:
            native = cls.flavor.counters()
            self.assertEqual(native["reads"], counts["materialize"], native)
            self.assertEqual(native["copies"], counts["copies"], native)
            counts["checks"] = native["checks"]
        return counts

    def _check(self, family):
        counts = self._count(family)
        self.assertGreaterEqual(counts["copies"], self.N, f"{family}: {PATHS_CLASS.__name__} not in use? {counts}")
        self.assertLessEqual(counts["materialize"], 2 * self.N, f"{family}: {counts}")
        # the path-item check runs once per frozen item, not once per item per event
        self.assertLessEqual(counts.get("checks", 0), 2 * self.N, f"{family}: {counts}")

    def test_implicit_api(self):
        self._check("implicit_api")

    def test_http_api(self):
        self._check("http_api")

    def test_explicit_api_auth(self):
        self._check("explicit_api_auth")


@skipIf(NativePaths is None, "py27dict is not installed")
class TestNativePathsFlavor(TestCase):
    def test_flavor_registers_samtranslators_types(self):
        f = NativePaths.flavor
        self.assertIs(f.dict_type, Py27Dict)
        self.assertIs(f.keys_type, py27hash_fix.Py27Keys)
        self.assertIs(f.dummy, py27hash_fix.Py27Keys.DUMMY)
        self.assertEqual(f.keys_attr, "keylist")
        self.assertEqual(set(f.atoms), {py27hash_fix.Py27UniStr, py27hash_fix.Py27LongInt})
