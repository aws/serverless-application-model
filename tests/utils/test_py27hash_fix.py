import copy
import random
import weakref
from unittest import TestCase, skipUnless
from unittest.mock import patch

from samtranslator.model.exceptions import InvalidDocumentException
from samtranslator.utils.py27hash_fix import (
    _EXACT_REFCOUNTS,
    Py27Dict,
    Py27Keys,
    Py27LongInt,
    Py27UniStr,
    _containers,
    _convert_to_py27_type,
    _exclusive_containers,
    deepcopy_except_path,
    deepcopy_in_place,
    to_py27_compatible_template,
)


class TestPy27UniStr(TestCase):
    def test_equality(self):
        original_str = "Hello, World!"
        py27_str = Py27UniStr(original_str)
        self.assertEqual(original_str, py27_str)

    def test_add_both_py27unistr(self):
        part1 = Py27UniStr("foo")
        part2 = Py27UniStr("bar")
        added = part1 + part2
        self.assertIsInstance(added, Py27UniStr)
        self.assertEqual(added, "foobar")

    def test_add_py27unistr_and_normal_str(self):
        part1 = Py27UniStr("foo")
        part2 = "bar"
        added1 = part1 + part2
        self.assertIsInstance(added1, Py27UniStr)
        self.assertEqual(added1, "foobar")

        added2 = part2 + part1
        self.assertIsInstance(added2, ("".__class__, bytes))
        self.assertNotIsInstance(added2, Py27UniStr)
        self.assertEqual(added2, "barfoo")

    def test_repr(self):
        py27str = Py27UniStr("some string")
        self.assertEqual(repr(py27str), "u'some string'")

    def test_repr_with_unicode_literals(self):
        py27str = Py27UniStr("\xdf\u9054")
        self.assertEqual(repr(py27str), "u'\\xdf\\u9054'")

    def test_serialized_dict_with_unicode_literal_values(self):
        d = {"key": Py27UniStr("\xdf")}
        self.assertEqual(str(d), "{'key': u'\\xdf'}")

    def test_upper(self):
        py27str = Py27UniStr("upper")
        upper = py27str.upper()
        self.assertIsInstance(upper, Py27UniStr)
        self.assertEqual(upper, "UPPER")

    def test_lower(self):
        py27str = Py27UniStr("LOWER")
        lower = py27str.lower()
        self.assertIsInstance(lower, Py27UniStr)
        self.assertEqual(lower, "lower")

    def test_replace_wihtout_count(self):
        py27str = Py27UniStr("aaa_bbb_aaa")
        replaced = py27str.replace("b", "a")
        self.assertIsInstance(replaced, Py27UniStr)
        self.assertEqual(replaced, "aaa_aaa_aaa")

    def test_replace_with_count(self):
        py27str = Py27UniStr("a_bb_a")
        replaced = py27str.replace("b", "c", 1)
        self.assertIsInstance(replaced, Py27UniStr)
        self.assertEqual(replaced, "a_cb_a")

    def test_split_without_maxsplit(self):
        before = Py27UniStr("a,b,c")
        after = before.split(",")
        self.assertIsInstance(after, list)
        self.assertEqual(after, ["a", "b", "c"])
        for c in after:
            self.assertIsInstance(c, Py27UniStr)

    def test_split_with_maxsplit(self):
        before = Py27UniStr("a,b,c")
        after = before.split(",", 1)
        self.assertIsInstance(after, list)
        self.assertEqual(after, ["a", "b,c"])
        for c in after:
            self.assertIsInstance(c, Py27UniStr)

    def test_py27_hash(self):
        a = Py27UniStr("abcdef")
        self.assertEqual(a._get_py27_hash(), 484452592760221083)
        # do it twice since _get_py27_hash caches the hash
        self.assertEqual(a._get_py27_hash(), 484452592760221083)

    def test_deepcopy(self):
        a = Py27UniStr("abcdef")
        self.assertTrue(a is copy.deepcopy(a))  # deepcopy should give back the same object


class TestPy27LongInt(TestCase):
    def test_long_int(self):
        i = Py27LongInt(9223372036854775810)
        self.assertEqual(repr(i), "9223372036854775810L")

    def test_normal_int(self):
        i = Py27LongInt(100)
        self.assertEqual(repr(i), "100")

    def test_serialized_dict_with_long_int(self):
        i = Py27LongInt(9223372036854775810)
        d = {"num": i}
        self.assertEqual(str(d), "{'num': 9223372036854775810L}")

    def test_serialized_dict_with_normal_int(self):
        i = Py27LongInt(100)
        d = {"num": i}
        self.assertEqual(str(d), "{'num': 100}")

    def test_deepcopy(self):
        a = Py27LongInt(10)
        self.assertTrue(a is copy.deepcopy(a))  # deepcopy should give back the same object


class TestPy27Keys(TestCase):
    def test_merge(self):
        input_keys_1 = ["a", "b", "c", "d"]
        input_keys_2 = ["d", "e", "f", "g"]
        py27_keys = Py27Keys()
        for key in input_keys_1:
            py27_keys.add(key)
        self.assertEqual(py27_keys.keys(), ["a", "c", "b", "d"])
        py27_keys.merge(input_keys_2)
        self.assertEqual(py27_keys.keys(), ["a", "c", "b", "e", "d", "g", "f"])

    def test_copy(self):
        input_keys = ["a", "b", "c", "d"]
        py27_keys = Py27Keys()
        for key in input_keys:
            py27_keys.add(key)

        copied = py27_keys.copy()
        self.assertEqual(copied.keys(), ["a", "c", "b", "d"])

    def test_pop(self):
        input_keys = ["a", "b", "c", "d"]
        py27_keys = Py27Keys()
        for key in input_keys:
            py27_keys.add(key)

        self.assertEqual(py27_keys.pop(), "a")


class TestPy27Dict(TestCase):
    def test_py27_iteration_order_01(self):
        input_order = [
            ("/users", "get"),
            ("/users", "post"),
            ("/any/lambdatokennone", "any"),
            ("/any/cognitomultiple", "any"),
            ("/any/lambdatoken", "any"),
            ("/any/default", "any"),
            ("/any/lambdarequest", "any"),
            ("/users", "patch"),
            ("/users", "delete"),
            ("/users", "put"),
            ("/", "get"),
            ("/any/noauth", "any"),
        ]
        expected_orders = [
            "/any/cognitomultiple",
            "/any/lambdarequest",
            "/any/default",
            "/any/lambdatoken",
            "/any/lambdatokennone",
            "/",
            "/any/noauth",
            "/users",
        ]
        expected_copied_orders = [[0, 1, 2, 3, 4, 5, 6, 7]]

        py27_dict = Py27Dict()
        for path, _ in input_order:
            py27_dict[path] = ""

        self._validate_iteration_order(py27_dict, expected_orders, expected_copied_orders)

    def test_py27_iteration_order_02(self):
        input_order = [
            "MyCognitoAuth",
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "MyCognitoAuthMultipleUserPools",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
        ]
        expected_order = [
            "MyCognitoAuth",
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "MyCognitoAuthMultipleUserPools",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
        ]
        expected_copied_orders = [
            [0, 1, 2, 3, 4],
        ]

        py27_dict = Py27Dict()
        for key in input_order:
            py27_dict[key] = ""

        self._validate_iteration_order(py27_dict, expected_order, expected_copied_orders)

    def test_py27_iteration_order_03(self):
        input_order = [
            "MyCognitoAuth",
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "MyCognitoAuthMultipleUserPools",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
            "api_key",
        ]
        expected_order = [
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "api_key",
            "MyLambdaRequestAuth",
            "MyCognitoAuth",
            "MyLambdaTokenAuth",
            "MyCognitoAuthMultipleUserPools",
        ]
        expected_copied_orders = [
            [0, 5, 2, 3, 4, 1],
            [0, 1, 2, 3, 4, 5],
            [0, 5, 2, 3, 4, 1],
        ]

        py27_dict = Py27Dict()
        for key in input_order:
            py27_dict[key] = ""

        self._validate_iteration_order(py27_dict, expected_order, expected_copied_orders)

    def test_py27_iteration_order_04(self):
        """
        Variant of 03
        """
        input_order = [
            "MyCognitoAuth",
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "MyCognitoAuthMultipleUserPools",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
            "api_key",
        ]
        expected_order = [
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "api_key",
            "MyLambdaRequestAuth",
            "MyCognitoAuth",
            "MyLambdaTokenAuth",
            "MyCognitoAuthMultipleUserPools",
        ]
        expected_copied_orders = [
            [0, 5, 2, 3, 4, 1],
            [0, 1, 2, 3, 4, 5],
            [0, 5, 2, 3, 4, 1],
        ]

        py27_dict = Py27Dict()
        for key in input_order[:-1]:
            py27_dict[key] = ""
            py27_dict = copy.deepcopy(py27_dict)
        self.assertNotIn("api_key", py27_dict)

        py27_dict["api_key"] = ""

        self._validate_iteration_order(py27_dict, expected_order, expected_copied_orders)

    def test_py27_iteration_order_05(self):
        """
        Variant of 04 - use .update() instead just setting the key
        """
        input_order = [
            "MyCognitoAuth",
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "MyCognitoAuthMultipleUserPools",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
            "api_key",
        ]
        expected_order = [
            "MyLambdaTokenAuthNoneFunctionInvokeRole",
            "api_key",
            "MyLambdaTokenAuth",
            "MyLambdaRequestAuth",
            "MyCognitoAuth",
            "MyCognitoAuthMultipleUserPools",
        ]
        expected_copied_orders = [
            [0, 5, 3, 4, 2, 1],
            [0, 1, 3, 4, 2, 5],
            [0, 5, 3, 4, 2, 1],
        ]

        py27_dict = Py27Dict()
        for key in input_order[:-1]:
            py27_dict[key] = ""
            py27_dict = copy.deepcopy(py27_dict)
        self.assertNotIn("api_key", py27_dict)

        py27_dict.update({"api_key": ""})

        self._validate_iteration_order(py27_dict, expected_order, expected_copied_orders)

    def test_py27_iteration_order_06(self):
        """
        A more complex test which simulate multiple dict operations
        """
        py27_dict = Py27Dict()
        py27_dict["info"] = ""
        py27_dict["paths"] = {}
        py27_dict["openapi"] = "3.1.1"
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi"])

        py27_dict["securityDefinitions"] = {}
        self.assertEqual(py27_dict.keys(), ["info", "paths", "securityDefinitions", "openapi"])

        py27_dict = copy.deepcopy(py27_dict)
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi", "securityDefinitions"])

        py27_dict["components"] = {}
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi", "components", "securityDefinitions"])

        del py27_dict["securityDefinitions"]
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi", "components"])

        py27_dict["securityDefinitions"] = {}
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi", "components", "securityDefinitions"])

        del py27_dict["securityDefinitions"]
        self.assertEqual(py27_dict.keys(), ["info", "paths", "openapi", "components"])

        py27_dict = copy.deepcopy(py27_dict)
        self.assertEqual(py27_dict.keys(), ["info", "paths", "components", "openapi"])

    def test_py27_iteration_order_07(self):
        """"""
        input_order = ["get", "post", "patch", "delete", "put"]
        expected_order = ["put", "delete", "post", "patch", "get"]
        expected_copied_orders = [
            [0, 2, 3, 4, 1],
            [0, 1, 2, 4, 3],
            [0, 3, 2, 4, 1],
            [0, 1, 2, 4, 3],
        ]
        py27_dict = Py27Dict()
        py27_dict_setdefault = Py27Dict()
        for key in input_order:
            py27_dict[key] = {}
            py27_dict_setdefault.setdefault(key, {})

        self.assertEqual(py27_dict, py27_dict_setdefault)
        self.assertEqual(py27_dict.keys(), py27_dict_setdefault.keys())

        self._validate_iteration_order(py27_dict, expected_order, expected_copied_orders)
        self._validate_iteration_order(py27_dict_setdefault, expected_order, expected_copied_orders)

    def _validate_iteration_order(self, py27_dict, expected_order, expected_copied_orders=[]):
        """
        Validates iteration order of a Py27Dict with given input_order
        If expected_copied_orders is supplied, validate also the iteration order after each deepcopy
        """
        self.assertEqual(py27_dict.keys(), expected_order)

        for expected_copied_order in expected_copied_orders:
            py27_dict = copy.deepcopy(py27_dict)
            key_idx_order = [expected_order.index(i) for i in py27_dict]
            self.assertEqual(key_idx_order, expected_copied_order)

    def test_dict_with_any_hashable_keys(self):
        py27_dict = Py27Dict()
        py27_dict["a"] = "b"
        py27_dict[1] = 2
        py27_dict[1.1] = 2.2
        py27_dict[("c", "d")] = ""
        self.assertEqual(py27_dict, {"a": "b", 1: 2, 1.1: 2.2, ("c", "d"): ""})

    def test_dict_create_fail_with_unhashable_key(self):
        with self.assertRaises(TypeError):
            py27_dict = Py27Dict()
            py27_dict[[1, 2]] = ""

    def test_dict_str_output(self):
        py27_dict = Py27Dict()
        py27_dict["a"] = "b"
        self.assertEqual(str(py27_dict), "{'a': 'b'}")
        self.assertEqual(py27_dict.__repr__(), "{'a': 'b'}")

    def test_dict_str_output_nested_dict(self):
        py27_dict = Py27Dict({"a": {"b": "c"}, 1: ""})
        self.assertEqual(str(py27_dict), "{'a': {'b': 'c'}, 1: ''}")
        self.assertEqual(py27_dict.__repr__(), "{'a': {'b': 'c'}, 1: ''}")

    def test_dict_py27unistr_output(self):
        py27_dict = Py27Dict()
        py27_dict[Py27UniStr("a")] = Py27UniStr("b")
        self.assertEqual(str(py27_dict), "{u'a': u'b'}")
        self.assertEqual(py27_dict.__repr__(), "{u'a': u'b'}")

    def test_dict_len(self):
        py27_dict = Py27Dict({"a": "", "b": "", "c": ""})
        self.assertEqual(len(py27_dict), 3)

    def test_update_dict_with_dict(self):
        py27_dict = Py27Dict({"a": ""})
        py27_dict.update({"b": ""})
        self.assertEqual(py27_dict, {"a": "", "b": ""})

        py27_dict.update({})
        self.assertEqual(py27_dict, {"a": "", "b": ""})

    def test_update_dict_with_tuple(self):
        py27_dict = Py27Dict({"a": ""})
        py27_dict.update([("b", "")])
        self.assertEqual(py27_dict, {"a": "", "b": ""})

    def test_update_dict_with_kwargs(self):
        py27_dict = Py27Dict({"a": ""})
        py27_dict.update(c="d", foo="bar")
        self.assertEqual(py27_dict, {"a": "", "c": "d", "foo": "bar"})

    def test_clear_dict(self):
        py27_dict = Py27Dict({"a": ""})
        py27_dict.clear()
        self.assertEqual(py27_dict, {})

    def test_copy_dict(self):
        py27_dict = Py27Dict({"a": ""})
        self.assertEqual(py27_dict.copy(), {"a": ""})

    def test_pop(self):
        py27_dict = Py27Dict({"a": "b"})
        self.assertEqual(py27_dict.pop("a"), "b")
        self.assertEqual(py27_dict.pop("c", "some_default_val"), "some_default_val")

    def test_popitem(self):
        py27_dict = Py27Dict({"a": "b"})
        self.assertEqual(py27_dict.popitem(), ("a", "b"))
        self.assertEqual(py27_dict.popitem(), None)

    def test_values(self):
        py27_dict = Py27Dict({"a": "b", "c": "d"})
        self.assertEqual(py27_dict.values(), ["b", "d"])

    def test_setdefault(self):
        py27_dict = Py27Dict({"a": "b"})
        # Existing key
        self.assertEqual(py27_dict.setdefault("a", "c"), "b")
        # Non-existent key
        self.assertEqual(py27_dict.setdefault("d", "c"), "c")
        self.assertEqual(py27_dict, {"a": "b", "d": "c"})


class TestConvertToPy27Dict(TestCase):
    def test_with_string_input(self):
        original = "aaa"
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted, Py27UniStr)
        self.assertEqual(converted, "aaa")

    def test_with_simple_dict(self):
        original = {"a": "b"}
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted, Py27Dict)
        self.assertEqual(converted, {"a": "b"})
        self.assertEqual(str(converted), "{u'a': u'b'}")

        for key, val in converted.items():
            if isinstance(key, str):
                self.assertIsInstance(key, Py27UniStr)
            if isinstance(val, str):
                self.assertIsInstance(val, Py27UniStr)

    def test_with_nested_dict(self):
        original = {"a": {"b": "c"}}
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted, Py27Dict)
        self.assertIsInstance(converted["a"], Py27Dict)

    def test_with_list(self):
        original = [{"a": "b"}, {"c": "d"}]
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted, list)
        for item in converted:
            self.assertIsInstance(item, Py27Dict)

    def test_with_other_type(self):
        original = [("a", "b"), set(["a", "b"]), 123, 123.123]
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted[0], tuple)
        self.assertIsInstance(converted[1], set)
        self.assertIsInstance(converted[2], int)
        self.assertIsInstance(converted[3], float)
        self.assertEqual(original, converted)

    def test_with_long_int_input(self):
        original = 9223372036854775810
        converted = _convert_to_py27_type(original)
        self.assertIsInstance(converted, Py27LongInt)
        self.assertEqual(converted, original)

    def test_with_normal_int_input(self):
        original = 99
        converted = _convert_to_py27_type(original)
        self.assertNotIsInstance(converted, Py27LongInt)
        self.assertIsInstance(converted, int)
        self.assertEqual(converted, original)


class TestToPy27CompatibleTemplate(TestCase):
    def test_all(self):
        input_template = {
            "Globals": {"Api": {}},
            "Parameters": {"Param1": {"Default": "Value"}, "Param2": {"Default": {}}},
            "Resources": {
                "Api": {"Type": "AWS::Serverless::Api", "Properties": {}},
                "Function": {"Type": "AWS::Serverless::Function", "Properties": {}},
                "StateMachine": {"Type": "AWS::Serverless::StateMachine", "Properties": {}},
                "Other": {"Type": "AWS::S3::Bucket", "Properties": {}},
            },
        }
        param_values = {"paramA": "valueA", "paramB": ["valueB1", "valueB2", "valueB3"]}
        to_py27_compatible_template(input_template, param_values)
        self.assertEqual(str(input_template["Globals"]), "{'Api': {}}")
        self.assertEqual(
            str(input_template["Parameters"]), "{u'Param2': {'Default': {}}, u'Param1': {'Default': u'Value'}}"
        )
        self.assertEqual(
            str(input_template["Resources"]),
            "{u'Function': {'Type': 'AWS::Serverless::Function', 'Properties': {}}, u'Api': {'Type': '"
            "AWS::Serverless::Api', 'Properties': {}}, u'Other': {'Type': 'AWS::S3::Bucket', 'Properti"
            "es': {}}, u'StateMachine': {'Type': 'AWS::Serverless::StateMachine', 'Properties': {}}}",
        )
        self.assertEqual(str(param_values), "{'paramA': u'valueA', 'paramB': [u'valueB1', u'valueB2', u'valueB3']}")

    def test_empty_dict_fails_validation(self):
        input_template = {}
        with self.assertRaises(InvalidDocumentException):
            to_py27_compatible_template(input_template)

    def test_only_globals_fails_validation(self):
        input_template = {
            "Globals": {
                "Api": {"Name": "123"},
                "Function": {"Handler": "handler.handler"},
            }
        }
        with self.assertRaises(InvalidDocumentException):
            to_py27_compatible_template(input_template)

    def test_only_parameters_fails_validation(self):
        template = {
            "Parameters": {
                "Param1": {"Description": "description", "Default": "default value"},
                "Param2": {"Description": "description"},
            }
        }
        with self.assertRaises(InvalidDocumentException):
            to_py27_compatible_template(template)

    def test_resources_api(self):
        template = {
            "Resources": {
                "Api": {"Type": "AWS::Serverless::Api", "Properties": {"Name": "MyApi"}},
                "HttpApi": {"Type": "AWS::Serverless::HttpApi"},
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": {"Ref": "MyFunctionName"},
                        "Events": {
                            "ApiEvent": {"Type": "Api", "Properties": {"Path": "/user", "Method": "GET"}},
                            "SecondApiEvent": {"Type": "Api", "Properties": {"Path": "/admin", "Method": "GET"}},
                        },
                    },
                },
                "StateMachine": {
                    "Type": "AWS::Serverless::StateMachine",
                    "Condition": "ShouldAddStateMachine",
                    "Properties": {
                        "Event": {
                            "ApiEvent": {"Type": "Api", "Properties": {"Path": "/state-machine", "Method": "GET"}}
                        }
                    },
                },
            }
        }
        to_py27_compatible_template(template)
        self.assertIsInstance(template["Resources"], Py27Dict)
        self.assertNotIsInstance(template["Resources"]["Api"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Api"]["Properties"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Api"]["Properties"]["Name"], Py27UniStr)

    def test_comprehensive_resources(self):
        template = {
            "Resources": {
                "Api": {"Type": "AWS::Serverless::Api", "Properties": {"Name": "MyApi"}},
                "HttpApi": {"Type": "AWS::Serverless::HttpApi"},
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": {"Ref": "MyFunctionName"},
                        "Events": {
                            "ApiEvent": {"Type": "Api", "Properties": {"Path": "/user", "Method": "GET"}},
                            "SecondApiEvent": {"Type": "Api", "Properties": {"Path": "/admin", "Method": "GET"}},
                        },
                    },
                },
                "StateMachine": {
                    "Type": "AWS::Serverless::StateMachine",
                    "Condition": "ShouldAddStateMachine",
                    "Properties": {
                        "Name": "statemachine",
                        "Events": {
                            "ApiEvent": {"Type": "Api", "Properties": {"Path": "/state-machine", "Method": "GET"}}
                        },
                    },
                },
            }
        }
        to_py27_compatible_template(template)

        self.assertNotIsInstance(template, Py27Dict)
        self.assertIsInstance(template["Resources"], Py27Dict)

        self.assertNotIsInstance(template["Resources"]["Api"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Api"]["Properties"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Api"]["Properties"]["Name"], Py27UniStr)

        self.assertNotIsInstance(template["Resources"]["HttpApi"], Py27Dict)

        self.assertNotIsInstance(template["Resources"]["Function"], Py27Dict)
        self.assertNotIsInstance(template["Resources"]["Function"]["Properties"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Function"]["Properties"]["FunctionName"], Py27Dict)
        self.assertIsInstance(template["Resources"]["Function"]["Properties"]["Events"], Py27Dict)

        self.assertNotIsInstance(template["Resources"]["StateMachine"], Py27Dict)
        self.assertNotIsInstance(template["Resources"]["StateMachine"]["Properties"], Py27Dict)
        self.assertIsInstance(template["Resources"]["StateMachine"]["Condition"], Py27UniStr)
        self.assertNotIsInstance(template["Resources"]["StateMachine"]["Properties"]["Name"], Py27UniStr)
        self.assertIsInstance(template["Resources"]["StateMachine"]["Properties"]["Events"], Py27Dict)

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_no_conversion_happens(self, _convert_to_py27_type_mock):
        template = {"Resources": {"S3Bucket": {"Type": "AWS::S3::Bucket", "Properties": {}}}}
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_not_called()

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_explicit_api(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Api": {"Type": "AWS::Serverless::Api", "Properties": {"Name": "MyApi"}},
            }
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_called_once_with({"Name": "MyApi"})

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_implicit_api(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": {"Ref": "MyFunctionName"},
                        "Events": {
                            "ApiEvent": {"Type": "Api", "Properties": {"Path": "/user", "Method": "GET"}},
                            "SecondApiEvent": {"Type": "Api", "Properties": {"Path": "/admin", "Method": "GET"}},
                        },
                    },
                },
            }
        }
        to_py27_compatible_template(template)
        self.assertEqual(_convert_to_py27_type_mock.call_count, 2)

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_invalid_function_events(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": {"Ref": "MyFunctionName"},
                        "Events": {"Fn::If": ["Condition", {}, {}]},
                    },
                },
            }
        }
        to_py27_compatible_template(template)
        _convert_to_py27_type_mock.assert_not_called()

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_explit_httpapi_with_default_authorizer(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Api": {
                    "Type": "AWS::Serverless::HttpApi",
                    "Properties": {
                        "Stage": "myStage",
                        "Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"},
                    },
                },
            }
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_called_once_with(
            {"Stage": "myStage", "Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"}}
        )

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_explit_httpapi_with_global_default_authorizer(self, _convert_to_py27_type_mock):
        template = {
            "Globals": {"HttpApi": {"Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"}}},
            "Resources": {
                "Api": {
                    "Type": "AWS::Serverless::HttpApi",
                    "Properties": {
                        "Stage": "myStage",
                    },
                },
            },
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_called_once_with(
            {
                "Stage": "myStage",
            }
        )

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_explit_httpapi_with_no_default_authorizer(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Api": {
                    "Type": "AWS::Serverless::HttpApi",
                    "Properties": {
                        "Stage": "myStage",
                    },
                },
            }
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_not_called()

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_explicit_httpapi_with_httpapi_event(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Api": {
                    "Type": "AWS::Serverless::HttpApi",
                    "Properties": {
                        "Stage": "myStage",
                        "Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"},
                    },
                },
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": "MyFunctionName",
                        "Events": {
                            "ApiEvent": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "GET"}},
                            "ApiEvent2": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "POST"}},
                        },
                    },
                },
            }
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_any_call(
            {"Stage": "myStage", "Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"}}
        )
        _convert_to_py27_type_mock.assert_any_call("MyFunctionName")
        _convert_to_py27_type_mock.assert_any_call(
            {
                "ApiEvent": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "GET"}},
                "ApiEvent2": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "POST"}},
            }
        )

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_implicit_httpapi(self, _convert_to_py27_type_mock):
        template = {
            "Globals": {"HttpApi": {"Auth": {"Authorizers": {"Authorizer1": {}}, "DefaultAuthorizer": "Authorizer1"}}},
            "Resources": {
                "Function1": {
                    "Type": "AWS::S3::Bucket",
                },
                "Function2": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": "MyFunctionName2",
                    },
                },
                "Function3": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": "MyFunctionName3",
                        "Events": {
                            "ApiEvent3": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "GET"}},
                        },
                    },
                },
            },
        }
        to_py27_compatible_template(template)

        _convert_to_py27_type_mock.assert_any_call("MyFunctionName2")
        _convert_to_py27_type_mock.assert_any_call("MyFunctionName3")
        _convert_to_py27_type_mock.assert_any_call(
            {
                "ApiEvent3": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "GET"}},
            }
        )

    @patch("samtranslator.utils.py27hash_fix._convert_to_py27_type")
    def test_implicit_httpapi_with_no_globals(self, _convert_to_py27_type_mock):
        template = {
            "Resources": {
                "Function": {
                    "Type": "AWS::Serverless::Function",
                    "Properties": {
                        "FunctionName": "MyFunctionName",
                        "Events": {
                            "ApiEvent": {"Type": "HttpApi", "Properties": {"Path": "/user", "Method": "GET"}},
                        },
                    },
                },
            }
        }

        to_py27_compatible_template(template)
        _convert_to_py27_type_mock.assert_not_called()


def _reordering_dict():
    """A 5-key Py27Dict whose deepcopy has a different key order."""
    d = Py27Dict()
    for k in ["x-amazon-apigateway-authtype", "type", "name", "x-amazon-apigateway-authorizer", "in"]:
        d[k] = k
    return d


def _readd(keys):
    """Py27Keys.__deepcopy__ as upstream has it: every key re-added in iteration order."""
    ret = Py27Keys()
    for k in keys:
        ret.add(k)
    return ret


def _table(keys):
    return (keys.keyorder, keys.size, keys.fill, keys.mask)


class TestPy27KeysCopyTable(TestCase):
    def test_reordering_table_is_not_copied(self):
        keys = _reordering_dict().keylist
        self.assertNotEqual(list(_readd(keys)), list(keys))
        for _ in range(3):
            expected = _table(_readd(keys))
            keys = copy.deepcopy(keys)
            self.assertEqual(_table(keys), expected)

    def test_same_table_after_any_edits(self):
        rng = random.Random(27)
        names = [f"k{i}" for i in range(40)] + [Py27UniStr(f"u{i}") for i in range(10)] + ["type", "in", "name"]
        for _ in range(300):
            keys = Py27Keys()
            present = []
            for _ in range(rng.randrange(1, 60)):
                op = rng.random()
                if op < 0.6 or not present:
                    k = rng.choice(names)
                    keys.add(k)
                    present.append(k)
                elif op < 0.8:
                    k = rng.choice(present)
                    keys.remove(k)
                    present = [p for p in present if p != k]
                elif op < 0.9:
                    keys.merge(rng.sample(names, rng.randrange(0, 5)))
                else:
                    keys = copy.deepcopy(keys)
                # whatever the cache says, a deepcopy is upstream's re-add, slot for slot
                expected = _table(_readd(keys))
                copied = copy.deepcopy(keys)
                self.assertEqual(_table(copied), expected)
                self.assertEqual(_table(copy.deepcopy(copied)), _table(_readd(copied)))

    def test_copy_is_a_new_table(self):
        keys = Py27Keys()
        for k in ["a", "b", "c"]:
            keys.add(k)
        first = copy.deepcopy(keys)
        self.assertTrue(keys._readd_is_same)
        second = copy.deepcopy(keys)
        self.assertIsNot(second.keyorder, keys.keyorder)
        second.add("d")
        self.assertEqual(list(keys), list(first))
        self.assertIsNone(second._readd_is_same)
        self.assertTrue(keys._readd_is_same)

    def test_keys_a_deepcopy_would_copy_are_not_shortcut(self):
        keys = Py27Keys()
        keys.add(("a", "b"))
        copy.deepcopy(keys)
        self.assertFalse(keys._readd_is_same)

    def test_every_write_resets(self):
        writes = {
            "add": lambda keys: keys.add("d"),
            "remove": lambda keys: keys.remove("a"),
            "pop": lambda keys: keys.pop(),
            "merge": lambda keys: keys.merge(["d", "e"]),
            "_resize": lambda keys: keys._resize(100),
            "__setstate__": lambda keys: keys.__setstate__(dict(keys.__dict__)),
        }
        for name, write in writes.items():
            with self.subTest(name):
                keys = Py27Keys()
                for k in ["a", "b", "c"]:
                    keys.add(k)
                copy.deepcopy(keys)
                self.assertTrue(keys._readd_is_same)  # precondition
                write(keys)
                self.assertIsNone(keys._readd_is_same)
                self.assertEqual(_table(copy.deepcopy(keys)), _table(_readd(keys)))

    def test_resize_of_a_table_without_keys_resets(self):
        keys = Py27Keys()
        copy.deepcopy(keys)
        self.assertTrue(keys._readd_is_same)  # precondition
        keys._resize(100)  # no key to re-add, so no add() call resets it
        self.assertIsNone(keys._readd_is_same)
        self.assertEqual(_table(copy.deepcopy(keys)), _table(_readd(keys)))

    def test_resize_without_new_keys_resets(self):
        keys = Py27Keys()
        for k in ["a", "b", "c", "d", "e"]:
            keys.add(k)
        copy.deepcopy(keys)
        self.assertTrue(keys._readd_is_same)  # precondition
        keys.merge(["a", "b", "c", "d", "e"])  # PyDict_Merge pre-sizes the table: same keys, new mask
        self.assertEqual(_table(copy.deepcopy(keys)), _table(_readd(keys)))


class TestPy27KeysAddAll(TestCase):
    """Py27Keys._add_all is add() one key at a time on a new table, slot for slot."""

    def test_matches_add_one_by_one(self):
        rng = random.Random(46)
        pool = (
            [f"/path{i}" for i in range(3000)]
            + [Py27UniStr(f"/u{i}") for i in range(500)]
            + [Py27LongInt(i) for i in range(50)]
            + [0.5, 2.5]
        )
        # 5/6, 21/22, 85/86, 341/342: either side of a resize
        for n in [0, 1, 5, 6, 21, 22, 85, 86, 341, 342, 1000, 2500]:
            for _ in range(3):
                keys = rng.sample(pool, n)
                got = Py27Keys()
                got._add_all(keys)
                self.assertEqual(_table(got), _table(_readd(keys)), n)
                self.assertEqual(list(got), list(_readd(keys)), n)

    def test_large_table_grows_by_two(self):
        keys = [f"k{i}" for i in range(60000)]  # above _LARGE_DICT_SIZE_THRESHOLD
        got = Py27Keys()
        got._add_all(keys)
        self.assertEqual(_table(got), _table(_readd(keys)))

    def test_deepcopy_of_a_table_with_dummies(self):
        rng = random.Random(7)
        for _ in range(50):
            keys = Py27Keys()
            names = [f"/p{i}" for i in range(rng.randrange(1, 400))]
            for k in names:
                keys.add(k)
            for k in rng.sample(names, len(names) // 3):
                keys.remove(k)
            self.assertEqual(_table(copy.deepcopy(keys)), _table(_readd(keys)))


def _state(x):
    """Everything a later reader can see: types, values, iteration order and every Py27Keys table."""
    if isinstance(x, Py27Dict):
        k = x.keylist
        return (
            "Py27Dict",
            k.keyorder,
            k.size,
            k.fill,
            k.mask,
            list(x.keys()),
            list(dict.keys(x)),
            [_state(dict.__getitem__(x, key)) for key in dict.keys(x)],
        )
    if isinstance(x, dict):
        return ("dict", list(x.keys()), [_state(v) for v in x.values()])
    if isinstance(x, list):
        return ("list", [_state(v) for v in x])
    return (type(x).__name__, x)


def _api_doc():
    doc = Py27Dict()
    doc["swagger"] = "2.0"
    doc["paths"] = Py27Dict()
    doc["paths"]["/a"] = Py27Dict()
    doc["paths"]["/a"]["get"] = _reordering_dict()
    doc["paths"]["/b"] = {"plain": [1, Py27UniStr("u"), None, {"x": True}], "n": Py27LongInt(2**70)}
    doc["list"] = [_reordering_dict(), [], 1.5]
    return doc


@skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
class TestDeepcopyInPlace(TestCase):
    def test_same_as_deepcopy(self):
        doc = _api_doc()
        expected = _state(copy.deepcopy(doc))
        self.assertNotEqual(_state(doc), expected)  # the copy would change key order
        self.assertTrue(deepcopy_in_place(doc))
        self.assertEqual(_state(doc), expected)
        expected2 = _state(copy.deepcopy(doc))  # and again, as a second editor would
        self.assertTrue(deepcopy_in_place(doc))
        self.assertEqual(_state(doc), expected2)

    def test_shared_inside_stays_shared(self):
        doc = _api_doc()
        inner = {"k": [1]}
        doc["a"] = inner
        doc["b"] = [inner]
        del inner
        expected = _state(copy.deepcopy(doc))
        self.assertTrue(deepcopy_in_place(doc))
        self.assertEqual(_state(doc), expected)
        self.assertIs(doc["a"], doc["b"][0])

    def test_known_same_tables_stay_and_others_are_re_added(self):
        doc = Py27Dict()
        doc["a"] = Py27Dict({"x": 1, "y": 2})
        doc["b"] = _reordering_dict()
        copy.deepcopy(doc)  # finds out which tables re-add to themselves
        self.assertTrue(doc["a"].keylist._readd_is_same)
        self.assertFalse(doc["b"].keylist._readd_is_same)
        a_keys, b_keys = weakref.ref(doc["a"].keylist), weakref.ref(doc["b"].keylist)  # no references
        expected = _state(copy.deepcopy(doc))
        self.assertTrue(deepcopy_in_place(doc))
        self.assertEqual(_state(doc), expected)
        self.assertIs(doc["a"].keylist, a_keys())
        self.assertIsNone(b_keys())  # replaced by the re-added table


class TestDeepcopyInPlaceRefuses(TestCase):
    # These tests keep no reference into `doc` (only weakrefs) except the outside reference under
    # test, and check that the same document is accepted once that reference is gone.

    @skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
    def test_no_outside_reference(self):
        doc = _api_doc()  # held once, by this variable, as the editors hold it
        self.assertTrue(deepcopy_in_place(doc))

    @skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
    def test_any_outside_reference(self):
        def outside_refs(doc):
            return [
                doc["paths"],
                doc["paths"]["/a"]["get"],
                doc["paths"]["/a"]["get"].keylist,
                doc["paths"]["/b"]["plain"],
                doc["paths"]["/b"]["plain"][3],
                doc["list"],
                doc["list"][0],
                doc["list"][1],
            ]

        for i in range(len(outside_refs(_api_doc()))):
            doc = _api_doc()
            held = outside_refs(doc)[i]
            before = _state(doc)
            keylists = [weakref.ref(x.keylist) for x in [doc, doc["paths"], doc["list"][0]]]  # no references
            self.assertFalse(deepcopy_in_place(doc), i)
            self.assertEqual(_state(doc), before, i)
            # the same tables (Py27Keys.__eq__ compares only key order); no loop variable keeps a node
            same = [x.keylist is keys() for x, keys in zip([doc, doc["paths"], doc["list"][0]], keylists)]
            self.assertEqual(same, [True, True, True], i)
            del held
            self.assertTrue(deepcopy_in_place(doc), i)  # refused for that reference alone

    @skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
    def test_root_held_elsewhere(self):
        doc = _api_doc()
        other = doc
        self.assertFalse(deepcopy_in_place(doc))
        del other
        self.assertTrue(deepcopy_in_place(doc))

    def test_other_types(self):
        # each value is made in the loop, so only `doc` holds it (a list of values would hold them too)
        odd_types = [tuple, set, bytes, object, type("S", (str,), {}), type("D", (dict,), {})]
        for odd_type in odd_types:
            doc = _api_doc()
            doc["paths"]["/b"]["plain"].append(odd_type())
            self.assertFalse(deepcopy_in_place(doc), odd_type)
        doc = _api_doc()
        doc["paths"]["/a"]["get"].extra = 1
        self.assertFalse(deepcopy_in_place(doc))
        self.assertFalse(deepcopy_in_place((1,)))

    def test_switched_off(self):
        with patch("samtranslator.utils.py27hash_fix._EXACT_REFCOUNTS", False):
            self.assertFalse(deepcopy_in_place(_api_doc()))


class TestOwnershipWalk(TestCase):
    """The walk behind both proofs. It does not count references, so it runs on every interpreter."""

    def _doc(self):
        doc = Py27Dict()
        doc["p"] = Py27Dict({"x": [1, "s"]})
        shared = {"k": None}
        doc["a"] = shared
        doc["l"] = [shared, []]
        return doc

    def test_every_container_and_key_table_with_its_inside_references(self):
        doc = self._doc()
        nodes, inside = _containers(doc, None)
        expected = [doc.keylist, doc["p"], doc["p"].keylist, doc["p"]["x"], doc["a"], doc["l"], doc["l"][1]]
        self.assertEqual(nodes, {id(x): x for x in expected})
        self.assertEqual(inside, {id(x): 2 if x is doc["a"] else 1 for x in expected})

    def test_skip_leaves_out_one_item_of_the_root(self):
        doc = self._doc()
        nodes, _ = _containers(doc, "p")
        self.assertEqual(nodes, {id(x): x for x in [doc.keylist, doc["a"], doc["l"], doc["l"][1]]})

    def test_refuses_anything_a_deepcopy_could_change(self):
        for odd in [(1,), {1}, b"x", object(), type("S", (str,), {})("s"), type("D", (dict,), {})()]:
            doc = self._doc()
            doc["l"].append(odd)
            self.assertIsNone(_containers(doc, None))
            self.assertIsNone(_exclusive_containers(doc))
        doc = self._doc()
        doc["p"].extra = 1
        self.assertIsNone(_containers(doc, None))
        doc = self._doc()
        doc["a"][(1, 2)] = 1  # a key that copy.deepcopy copies
        self.assertIsNone(_containers(doc, None))


def _paths_doc(plain_paths=False):
    doc = Py27Dict()
    doc["swagger"] = "2.0"
    doc["info"] = Py27Dict({"title": "t"})
    doc["paths"] = {} if plain_paths else Py27Dict()
    for p in ["/a", "/b", "/c"]:
        item = Py27Dict()
        item["get"] = Py27Dict()
        item["get"]["responses"] = Py27Dict({"200": [1, {"x": None}]})
        doc["paths"][p] = item
    return doc


@skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
class TestDeepcopyExceptPath(TestCase):
    def test_same_as_deepcopy_and_shares_the_other_paths(self):
        for plain in [False, True]:
            doc = _paths_doc(plain)
            expected = _state(copy.deepcopy(doc))
            got = deepcopy_except_path(doc, "/b")
            self.assertEqual(_state(got), expected)
            self.assertIsNot(got, doc)
            self.assertIsNot(got["paths"], doc["paths"])
            self.assertIsNot(got["info"], doc["info"])
            self.assertIsNot(got["paths"]["/b"], doc["paths"]["/b"])
            self.assertIs(got["paths"]["/a"], doc["paths"]["/a"])
            self.assertIs(got["paths"]["/c"], doc["paths"]["/c"])
            # editing the copy where the caller promised to leaves `doc` alone
            got["paths"]["/b"]["get"]["x"] = 1
            got["paths"]["/d"] = Py27Dict()
            got["info"]["v"] = 2
            self.assertEqual(_state(doc), _state(_paths_doc(plain)))

    def test_the_edited_path_is_copied_whatever_it_holds(self):
        doc = _paths_doc()
        doc["paths"]["/b"]["get"]["security"] = _reordering_dict()
        doc["paths"]["/b"]["t"] = (1, [2])
        expected = _state(copy.deepcopy(doc))
        self.assertEqual(_state(deepcopy_except_path(doc, "/b")), expected)

    def test_items_shared_with_each_other_stay_shared(self):
        doc = _paths_doc()
        doc["paths"]["/c"]["get"] = doc["paths"]["/a"]["get"]
        got = deepcopy_except_path(doc, "/b")
        self.assertEqual(_state(got), _state(copy.deepcopy(doc)))
        self.assertIs(got["paths"]["/c"]["get"], got["paths"]["/a"]["get"])


class TestDeepcopyExceptPathRefuses(TestCase):
    def test_a_path_a_deepcopy_would_reorder(self):
        doc = _paths_doc()
        doc["paths"]["/a"]["get"]["security"] = _reordering_dict()
        self.assertIsNone(deepcopy_except_path(doc, "/b"))

    @skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
    def test_outside_references(self):
        def outside_refs(doc):
            item = doc["paths"]["/a"]
            return [
                doc["paths"],
                item,
                item.keylist,
                item["get"],
                item["get"]["responses"]["200"],
                item["get"]["responses"]["200"][1],
                doc["paths"]["/c"]["get"].keylist,
            ]

        self.assertIsNotNone(deepcopy_except_path(_paths_doc(), "/b"))  # no outside reference
        for i in range(len(outside_refs(_paths_doc()))):
            doc = _paths_doc()
            held = outside_refs(doc)[i]
            self.assertIsNone(deepcopy_except_path(doc, "/b"), i)
            del held
            self.assertIsNotNone(deepcopy_except_path(doc, "/b"), i)  # refused for that reference alone

    def test_shared_with_the_copied_path_or_outside_paths(self):
        doc = _paths_doc()
        doc["paths"]["/b"]["alias"] = doc["paths"]["/a"]["get"]  # shared with the copied path
        self.assertIsNone(deepcopy_except_path(doc, "/b"))
        doc = _paths_doc()
        doc["x-item"] = doc["paths"]["/a"]  # shared with a key outside "paths"
        self.assertIsNone(deepcopy_except_path(doc, "/b"))
        doc = _paths_doc()
        doc["x-paths"] = doc["paths"]
        self.assertIsNone(deepcopy_except_path(doc, "/b"))

    def test_other_types_and_no_path(self):
        doc = _paths_doc()
        doc["paths"]["/a"]["get"]["t"] = (1,)
        self.assertIsNone(deepcopy_except_path(doc, "/b"))
        self.assertIsNone(deepcopy_except_path({"paths": [1]}, "/b"))
        self.assertIsNone(deepcopy_except_path([], "/b"))
        self.assertIsNone(deepcopy_except_path(_paths_doc(), None))
        with patch("samtranslator.utils.py27hash_fix._EXACT_REFCOUNTS", False):
            self.assertIsNone(deepcopy_except_path(_paths_doc(), "/b"))
