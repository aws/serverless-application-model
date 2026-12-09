"""CowPaths behaves like the Py27Dict it replaces, through every copy and edit. The shared tests run for
NativePaths too when py27dict is installed; the ones about CowPaths' Python internals are CowPaths-only."""

import copy
import json
import types
from pathlib import Path
from unittest import TestCase, skipIf

from parameterized import parameterized
from samtranslator.open_api.base_editor import BaseEditor
from samtranslator.utils import py27hash_fix
from samtranslator.utils.py27hash_fix import CowPaths, NativePaths, Py27Dict, Py27LongInt, Py27UniStr

from tests.utils.test_py27hash_fix import _api_doc, _reordering_dict

# The copy-on-write paths classes the shared tests run for.
_CLASSES = {"CowPaths": CowPaths}
if NativePaths is not None:
    _CLASSES["NativePaths"] = NativePaths
_NAMES = [(n,) for n in _CLASSES]


def _as_py27dict(x):
    return x._as_py27dict() if isinstance(x, CowPaths) else x.as_base()


def _st(x):
    """_state, reading a copy-on-write paths object as the Py27Dict it stands for."""
    if isinstance(x, py27hash_fix.COW_PATHS_TYPES):
        x = _as_py27dict(x)
    if isinstance(x, Py27Dict):
        return (
            "Py27Dict",
            x.keylist.keyorder,
            x.keylist.size,
            x.keylist.fill,
            x.keylist.mask,
            list(x.keys()),
            [_st(dict.__getitem__(x, k)) for k in dict.keys(x)],
        )
    if isinstance(x, dict):
        return ("dict", list(x.keys()), [_st(v) for v in x.values()])
    if isinstance(x, list):
        return ("list", [_st(v) for v in x])
    return (type(x).__name__, x)


def _adopt(doc, cls):
    paths = doc["paths"]
    if type(paths) is Py27Dict:
        doc["paths"] = cls.adopt(paths)
    return doc["paths"]


def _pair(cls):
    """The same document twice: one with Py27Dict paths, one whose paths `cls` adopted."""
    plain = _api_doc()
    cow = _api_doc()
    _adopt(cow, cls)
    return plain, cow


def _edit(doc, step):
    paths = doc["paths"]
    if step == 0:
        paths["/a"]["get"]["new"] = Py27Dict()
    elif step == 1:
        paths["/c"] = Py27Dict({Py27UniStr("x"): [1, 2]})
    elif step == 2:
        del paths["/b"]
    elif step == 3:
        paths["/b"] = {"again": True}
    elif step == 4:
        paths.setdefault("/d", Py27Dict())["post"] = _reordering_dict()
    elif step == 5:
        paths.pop("/c")
    elif step == 6:
        paths["/a"] = {"Fn::If": ["C", paths["/a"], {"Ref": "AWS::NoValue"}]}


def _frozen_objects(paths):
    """Every container held by the frozen items of a CowPaths, by id."""
    out = {}
    stack = [f.item for f in paths._frozen.values()]
    while stack:
        x = stack.pop()
        if isinstance(x, (dict, list)):
            out[id(x)] = x
            stack.extend(x.values() if isinstance(x, dict) else x)
    return out


def _containers(x, out=None):
    out = {} if out is None else out
    if isinstance(x, (dict, list)):
        out[id(x)] = x
        for v in dict.values(x) if isinstance(x, dict) else x:
            if v is not py27hash_fix._Lazy.INSTANCE:
                _containers(v, out)
    return out


def _shares(c, d, key):
    """Whether two copies share the frozen item at `key`."""
    if isinstance(c, CowPaths):
        return c._frozen[key] is d._frozen[key]
    eid = c._store.entry_id(key)
    return eid is not None and eid == d._store.entry_id(key)


class TestPathsClasses(TestCase):
    def test_mode(self):
        # py27dict is optional. Without a compatible release there is no NativePaths and adopt_paths uses
        # CowPaths.
        if py27hash_fix._py27dict_api(py27hash_fix._py27dict) is None:
            self.assertIsNone(NativePaths)
            self.assertIs(py27hash_fix.PATHS_CLASS, CowPaths)
        else:
            self.assertIs(py27hash_fix.PATHS_CLASS, NativePaths)
            self.assertTrue(issubclass(NativePaths, Py27Dict))

    def test_only_compatible_py27dict_releases_are_used(self):
        def module(version, api=True):
            m = types.ModuleType("py27dict")
            if version is not None:
                m.__version__ = version
            if api:
                m.CowDict, m.Flavor = object(), object()
            return m

        for m in (None, module("0.0.1", api=False), module(None), module("dev"), module("0.0.9"), module("0.2.0")):
            self.assertIsNone(py27hash_fix._py27dict_api(m), m and getattr(m, "__version__", None))
        for version in ("0.1.0", "0.1.0.dev0", "0.1.7"):
            m = module(version)
            self.assertEqual(py27hash_fix._py27dict_api(m), (m.CowDict, m.Flavor), version)
        self.assertIsNone(py27hash_fix._py27dict_api(module("0.1.0", api=False)))

    def test_fast_extra_requires_the_versions_used(self):
        requirements = (Path(__file__).parents[2] / "requirements" / "fast.txt").read_text()
        (low_major, low_minor), (high_major, high_minor) = py27hash_fix._PY27DICT_VERSIONS
        self.assertIn(f"\npy27dict>={low_major}.{low_minor}.0,<{high_major}.{high_minor}\n", requirements)

    @parameterized.expand(_NAMES)
    def test_adopt(self, name):
        cls = _CLASSES[name]
        plain, cow = _pair(cls)
        self.assertIs(type(cow["paths"]), cls)
        self.assertEqual(_st(plain), _st(cow))

    def test_adopt_paths_uses_paths_class(self):
        doc = _api_doc()
        self.assertIs(type(py27hash_fix.adopt_paths(doc)), py27hash_fix.PATHS_CLASS)
        self.assertIs(type(doc["paths"]), py27hash_fix.PATHS_CLASS)

    @parameterized.expand(_NAMES)
    def test_copies_and_edits_match_py27dict(self, name):
        cls = _CLASSES[name]
        plain, cow = _pair(cls)
        for step in range(7):
            plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
            self.assertIs(type(cow["paths"]), cls)
            self.assertEqual(_st(plain), _st(cow), step)
            _edit(plain, step)
            _edit(cow, step)
            self.assertEqual(_st(plain), _st(cow), step)
            # copies of copies, nothing read in between
            plain, cow = copy.deepcopy(copy.deepcopy(plain)), copy.deepcopy(copy.deepcopy(cow))
            self.assertEqual(_st(plain), _st(cow), step)

    @parameterized.expand(_NAMES)
    def test_unread_items_are_shared_and_read_ones_are_fresh(self, name):
        _, cow = _pair(_CLASSES[name])
        c = copy.deepcopy(cow)
        d = copy.deepcopy(c)
        self.assertTrue(_shares(c["paths"], d["paths"], "/b"))  # unread in c: shared
        b1 = c["paths"]["/b"]
        self.assertIs(b1, c["paths"]["/b"])  # one object once read
        self.assertIsNot(b1, cow["paths"]["/b"])
        self.assertIsNot(d["paths"]["/b"], b1)
        c["paths"]["/b"]["plain"].append("changed")
        self.assertEqual(len(d["paths"]["/b"]["plain"]), 4)
        self.assertEqual(len(copy.deepcopy(d)["paths"]["/b"]["plain"]), 4)
        e = copy.deepcopy(c)  # a read item in the source is frozen into the copy, not shared with it
        c["paths"]["/b"]["plain"].append("again")
        self.assertEqual(len(e["paths"]["/b"]["plain"]), 5)

    def test_frozen_objects_never_reach_callers(self):
        _, cow = _pair(CowPaths)
        c = copy.deepcopy(cow)
        frozen = _frozen_objects(c["paths"])
        self.assertTrue(frozen)
        # a read in each of two copies: fresh objects, none of them frozen
        d = copy.deepcopy(c)
        for doc in (c, d):
            got = _containers(doc["paths"]["/b"])
            self.assertFalse(set(got) & set(frozen))
        c["paths"]["/b"]["plain"].append("changed")
        self.assertEqual(len(d["paths"]["/b"]["plain"]), 4)
        self.assertEqual(len(copy.deepcopy(d)["paths"]["/b"]["plain"]), 4)
        # a read item in the source is not shared with a copy: the copy freezes a copy of it
        e = copy.deepcopy(c)
        self.assertFalse(set(_containers(c["paths"]["/b"])) & set(_frozen_objects(e["paths"])))
        c["paths"]["/b"]["plain"].append("again")
        self.assertEqual(len(e["paths"]["/b"]["plain"]), 5)
        # json, str and == read through the methods, never handing out frozen objects
        json.dumps(c)
        str(c)
        self.assertFalse(set(_containers(c["paths"])) & set(_frozen_objects(c["paths"])))

    def test_item_that_does_not_copy_to_itself_is_not_frozen(self):
        plain, cow = _pair(CowPaths)
        plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
        # "/a" holds _reordering_dict(), whose key table a deepcopy reorders: the copy owns its value
        self.assertIn("/a", cow["paths"]._mat)
        self.assertNotIn("/b", cow["paths"]._mat)
        for _ in range(3):
            plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
            self.assertEqual(_st(plain), _st(cow))

    @skipIf(NativePaths is None, "py27dict is not installed")
    def test_native_item_that_does_not_copy_to_itself_is_rederived(self):
        plain, cow = _pair(NativePaths)
        flavor = NativePaths.flavor
        flavor.reset_counters()
        for _ in range(3):
            plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
        # "/a" holds _reordering_dict(): it stays frozen, and each copy re-derives its table natively
        self.assertEqual(cow["paths"]._mat, set())
        self.assertEqual(flavor.counters()["rederived"], 2)
        self.assertEqual(_st(plain), _st(cow))

    @parameterized.expand(_NAMES)
    def test_keys_to_check(self, name):
        doc = Py27Dict()
        doc["paths"] = Py27Dict()
        p = doc["paths"]
        p["/ok"] = Py27Dict()
        p["/str"] = "not a dict"
        p["/if-ok"] = {"Fn::If": ["C", Py27Dict(), {"Ref": "AWS::NoValue"}]}
        p["/if-bad"] = {"Fn::If": ["C", "x", {"Ref": "AWS::NoValue"}]}
        p["/if-not-list"] = {"Fn::If": "x"}
        _adopt(doc, _CLASSES[name])
        calls = []

        def passes(item):
            calls.append(item)
            return BaseEditor._path_item_passes(item)

        c = copy.deepcopy(doc)
        want = [k for k in c["paths"].keys() if k not in ("/ok", "/if-ok")]
        self.assertEqual(c["paths"].keys_to_check(passes), want)
        self.assertEqual(len(calls), 5)
        # the verdicts are cached on the frozen items, which copies share
        d = copy.deepcopy(c)
        self.assertEqual(d["paths"].keys_to_check(passes), want)
        self.assertEqual(c["paths"].keys_to_check(passes), want)
        self.assertEqual(len(calls), 5)
        c["paths"]["/ok"]  # read: the check must see it again
        self.assertIn("/ok", c["paths"].keys_to_check(passes))
        self.assertNotIn("/ok", d["paths"].keys_to_check(passes))

    @parameterized.expand(_NAMES)
    def test_shared_plain_containers_fall_back_to_a_deepcopy(self, name):
        plain, cow = _pair(_CLASSES[name])
        for doc in (plain, cow):
            shared = [Py27LongInt(2**70)]
            doc["paths"]["/a"]["get"]["s"] = shared
            doc["paths"]["/b"]["s"] = shared
        plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
        self.assertIs(type(cow["paths"]), Py27Dict)
        self.assertIs(cow["paths"]["/a"]["get"]["s"], cow["paths"]["/b"]["s"])
        self.assertIs(plain["paths"]["/a"]["get"]["s"], plain["paths"]["/b"]["s"])
        self.assertEqual(_st(plain), _st(cow))

    @parameterized.expand(_NAMES)
    def test_shared_py27dicts_fall_back_to_a_deepcopy(self, name):
        # copy.deepcopy memoizes what Py27Dict.__deepcopy__ returns, so a Py27Dict in two items, or in an
        # item and a part of the document copied before "paths", stays shared, even with no plain container
        # inside it to make the copy fall back.
        # (api_with_cors shares a Py27Dict between two paths' options methods, but its Fn::Join lists
        # already make the copy fall back.)
        for where in ("items", "before"):
            plain, cow = _pair(_CLASSES[name])
            for doc in (plain, cow):
                shared = Py27Dict({"Fn::Sub": "a,b", "n": Py27LongInt(2**70)})
                doc["paths"]["/a"]["get"]["s"] = shared
                if where == "items":
                    doc["paths"]["/b"]["s"] = shared
                else:
                    doc["swagger"] = shared  # before "paths" in storage order
            plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
            other = (lambda d: d["paths"]["/b"]["s"]) if where == "items" else (lambda d: d["swagger"])
            self.assertIs(plain["paths"]["/a"]["get"]["s"], other(plain), where)
            self.assertIs(cow["paths"]["/a"]["get"]["s"], other(cow), where)
            self.assertEqual(_st(plain), _st(cow), where)

    @parameterized.expand(_NAMES)
    def test_container_already_in_the_memo_falls_back(self, name):
        docs = []
        for _ in range(2):
            shared = [1]
            doc = Py27Dict()
            doc["info"] = [shared]  # copied before "paths" (storage order)
            doc["paths"] = Py27Dict()
            doc["paths"]["/b"] = {"s": shared}
            doc["paths"]["/c"] = {}
            docs.append(doc)
        plain, cow = docs
        _adopt(cow, _CLASSES[name])
        self.assertEqual(list(dict.keys(cow)), ["info", "paths"])
        plain, cow = copy.deepcopy(plain), copy.deepcopy(cow)
        self.assertIs(cow["info"][0], cow["paths"]["/b"]["s"])
        self.assertIs(plain["info"][0], plain["paths"]["/b"]["s"])
        self.assertEqual(_st(plain), _st(cow))

    @parameterized.expand(_NAMES)
    def test_serialization(self, name):
        plain, cow = _pair(_CLASSES[name])
        cow = copy.deepcopy(cow)
        plain = copy.deepcopy(plain)
        self.assertEqual(str(plain), str(cow))
        self.assertEqual(json.dumps(plain), json.dumps(cow))
        self.assertEqual(plain, cow)
        self.assertEqual(cow["paths"], plain["paths"])
        self.assertEqual(len(cow["paths"]), 2)
        self.assertIn("/a", cow["paths"])
        self.assertEqual(cow["paths"].get("/zz", 7), 7)
