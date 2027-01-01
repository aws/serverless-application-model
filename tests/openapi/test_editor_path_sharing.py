import inspect
import re
from unittest import TestCase

from samtranslator.open_api.base_editor import BaseEditor
from samtranslator.open_api.open_api import OpenApiEditor
from samtranslator.swagger.swagger import SwaggerEditor
from samtranslator.utils.py27hash_fix import _EXACT_REFCOUNTS, Py27Dict

from tests.utils.test_py27hash_fix import _state

# Every editor method that writes under a path item, with a call that writes under `path`.
WRITERS = {
    BaseEditor: {
        "add_path": lambda e, path: e.add_path(path, "put"),
        "add_timeout_to_method": lambda e, path: e.add_timeout_to_method({}, path, "get", 1000),
        "make_path_conditional": lambda e, path: e.make_path_conditional(path, "Cond"),
    },
    SwaggerEditor: {
        "add_lambda_integration": lambda e, path: e.add_lambda_integration(path, "post", "uri", {}, {}),
        "add_state_machine_integration": lambda e, path: e.add_state_machine_integration(path, "post", "uri", "role"),
        "add_cors": lambda e, path: e.add_cors(path, "'*'"),
        "set_path_default_authorizer": lambda e, path: e.set_path_default_authorizer(path, "MyAuth", {}),
        "set_path_default_apikey_required": lambda e, path: e.set_path_default_apikey_required(path),
        "_set_method_authorizer": lambda e, path: e._set_method_authorizer(path, "get", "MyAuth"),
        "_set_method_apikey_handling": lambda e, path: e._set_method_apikey_handling(path, "get", True),
        "add_request_validator_to_method": lambda e, path: e.add_request_validator_to_method(path, "get", True),
        "add_request_model_to_method": lambda e, path: e.add_request_model_to_method(path, "get", {"Model": "M"}),
        "add_request_parameters_to_method": lambda e, path: e.add_request_parameters_to_method(
            path, "get", [{"Name": "method.request.header.h", "Required": True, "Caching": True}]
        ),
    },
    OpenApiEditor: {
        "add_lambda_integration": lambda e, path: e.add_lambda_integration(path, "post", "uri"),
        "add_path_parameters_to_method": lambda e, path: e.add_path_parameters_to_method({}, path, "get", ["id"]),
        "add_payload_format_version_to_method": lambda e, path: e.add_payload_format_version_to_method(
            {}, path, "get", "1.0"
        ),
        "set_path_default_authorizer": lambda e, path: e.set_path_default_authorizer(path, "MyAuth", {}),
        "_set_method_authorizer": lambda e, path: e._set_method_authorizer(path, "get", "NONE", {}),
    },
}
# The methods that use self.paths or the iterators over a path's methods, but never write under a path item.
# The iterators hand method definitions out: the writers that use them call _before_path_write first.
READERS = {
    BaseEditor: {
        "_before_path_write",
        "iter_on_path",
        "has_path",
        "has_integration",
        "iter_on_method_definitions_for_path_at_method",
    },
    SwaggerEditor: {"__init__", "iter_on_all_methods_for_path", "_get_method_path_uri_list", "_sync_doc"},
    OpenApiEditor: {
        "__init__",
        "iter_on_all_methods_for_path",
        "is_integration_function_logical_id_match",
        "_sync_doc",
    },
}
_USES_PATHS = re.compile(
    r"self\.paths\b|self\._doc\[\"paths\"\]|self\.iter_on_all_methods_for_path\("
    r"|self\.iter_on_method_definitions_for_path_at_method\("
)


def _doc(editor_class, alias):
    """A document with 3 path items. With `alias`, /a and /c share their "get" (as a YAML alias does)."""
    doc = editor_class.gen_skeleton()
    for path in ["/own", "/a", "/c"]:
        doc["paths"][path] = Py27Dict()
        doc["paths"][path]["get"] = Py27Dict()
        doc["paths"][path]["get"]["x-amazon-apigateway-integration"] = Py27Dict({"type": "aws_proxy", "uri": "u"})
        doc["paths"][path]["get"]["responses"] = Py27Dict()
    if alias:
        doc["paths"]["/c"]["get"] = doc["paths"]["/a"]["get"]
    return doc


def _aliases(x, at=(), seen=None):
    """Where each container reached a second time is reached from, and where first."""
    seen = {} if seen is None else seen
    if not isinstance(x, (dict, list)):
        return []
    if id(x) in seen:
        return [(seen[id(x)], at)]
    seen[id(x)] = at
    items = x.items() if isinstance(x, dict) else enumerate(x)
    return [pair for k, v in items for pair in _aliases(v, (*at, k), seen)]


def _output(editor):
    return editor.swagger if isinstance(editor, SwaggerEditor) else editor.openapi


def _writer_cases():
    for editor_class in [SwaggerEditor, OpenApiEditor]:
        for name, call in {**WRITERS[BaseEditor], **WRITERS[editor_class]}.items():
            yield editor_class, name, call


class TestWritesToSharedPaths(TestCase):
    """An editor made with edits_only_path shares the other path items with its input document. A write
    under one of them must leave the input alone and give what an editor that copies the whole input gives."""

    def test_writes_under_other_paths(self):
        for alias in [False, True]:
            for editor_class, name, call in _writer_cases():
                with self.subTest(editor=editor_class.__name__, method=name, alias=alias):
                    plain = editor_class(_doc(editor_class, alias))
                    call(plain, "/a")
                    expected = _output(plain)

                    doc = _doc(editor_class, alias)
                    editor = editor_class(doc, edits_only_path="/own")
                    if _EXACT_REFCOUNTS:
                        self.assertIs(editor.paths["/a"], doc["paths"]["/a"])  # shared before the write
                    call(editor, "/a")
                    self.assertEqual(_state(doc), _state(_doc(editor_class, alias)))
                    self.assertIsNot(editor.paths["/c"], doc["paths"]["/c"])
                    self.assertIsNone(editor._shares_paths_but)  # copied once, so later writes copy nothing
                    got = _output(editor)
                    self.assertEqual(_state(got), _state(expected))
                    self.assertEqual(_aliases(got), _aliases(expected))

    def test_writes_under_the_edited_path_keep_the_others_shared(self):
        for editor_class, name, call in _writer_cases():
            with self.subTest(editor=editor_class.__name__, method=name):
                plain = editor_class(_doc(editor_class, False))
                call(plain, "/own")
                doc = _doc(editor_class, False)
                editor = editor_class(doc, edits_only_path="/own")
                call(editor, "/own")
                if _EXACT_REFCOUNTS:
                    self.assertIs(editor.paths["/a"], doc["paths"]["/a"])
                self.assertEqual(_state(doc), _state(_doc(editor_class, False)))
                self.assertEqual(_state(_output(editor)), _state(_output(plain)))

    def test_every_writer_is_guarded_and_tested(self):
        # A new method that uses self.paths (or the iterators over a path's methods) must either be listed
        # as a reader above, or call _before_path_write and get a call in WRITERS.
        for editor_class in [BaseEditor, SwaggerEditor, OpenApiEditor]:
            uses_paths = set()
            for name, member in vars(editor_class).items():
                function = member.__func__ if isinstance(member, staticmethod) else member
                if not inspect.isfunction(function) or function.__name__ != name:
                    continue  # not a method defined in the class body (e.g. 3.14's __annotate_func__)
                if _USES_PATHS.search(inspect.getsource(function)):
                    uses_paths.add(name)
                    if name not in READERS[editor_class]:
                        self.assertIn("self._before_path_write(path)", inspect.getsource(function), name)
            self.assertEqual(uses_paths - READERS[editor_class], set(WRITERS[editor_class]), editor_class.__name__)
            self.assertEqual(READERS[editor_class] - uses_paths, set(), editor_class.__name__)


class TestReadOnlyEditor(TestCase):
    def test_every_writer_raises(self):
        for editor_class, name, call in _writer_cases():
            for path in ["/own", "/a"]:
                with self.subTest(editor=editor_class.__name__, method=name, path=path):
                    doc = _doc(editor_class, False)
                    editor = editor_class(doc, edits_only_path="/own", read_only=True)
                    with self.assertRaisesRegex(RuntimeError, f"{editor_class.__name__} is read-only"):
                        call(editor, path)
                    self.assertEqual(_state(doc), _state(_doc(editor_class, False)))

    def test_reads(self):
        editor = OpenApiEditor(_doc(OpenApiEditor, False), edits_only_path="/own", read_only=True)
        self.assertTrue(editor.has_integration("/a", "get"))
        self.assertFalse(editor.is_integration_function_logical_id_match("/own", "get", "Fn"))


class TestUseAfterTake(TestCase):
    def test_use_after_take_raises(self):
        for editor_class, take in [(SwaggerEditor, "take_swagger"), (OpenApiEditor, "take_openapi")]:
            with self.subTest(editor=editor_class.__name__):
                editor = editor_class(_doc(editor_class, False))
                doc = getattr(editor, take)()
                self.assertEqual(_state(doc), _state(_doc(editor_class, False)))
                message = f"^{editor_class.__name__} used after {take}\\(\\)$"
                with self.assertRaisesRegex(RuntimeError, message):
                    editor.paths
                with self.assertRaisesRegex(RuntimeError, message):
                    editor.add_path("/b", "get")
                with self.assertRaisesRegex(RuntimeError, message):
                    getattr(editor, take)()

    def test_a_missing_attribute_is_still_an_attribute_error(self):
        editor = SwaggerEditor(_doc(SwaggerEditor, False))
        with self.assertRaisesRegex(AttributeError, "^'SwaggerEditor' object has no attribute 'nope'$"):
            editor.nope
