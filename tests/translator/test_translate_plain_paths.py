"""Translator.translate() hands back plain Py27Dict API paths: no copy-on-write paths object (COW_PATHS_TYPES)
and no frozen-item placeholder is reachable from its output or from the input template it edits in place."""

import json
from unittest import TestCase
from unittest.mock import patch

import yaml
from parameterized import parameterized
from samtranslator.parser.parser import Parser
from samtranslator.translator.translator import Translator
from samtranslator.utils import py27hash_fix
from samtranslator.utils.py27hash_fix import Py27Dict, Py27UniStr, to_py27_compatible_template
from samtranslator.yaml_helper import yaml_parse

from tests.plugins.application.test_serverless_app_plugin import mock_get_region

# Implicit and explicit Api and HttpApi events, and an explicit Api with its own DefinitionBody.
_TEMPLATE = """
Transform: AWS::Serverless-2016-10-31
Resources:
  MyApi:
    Type: AWS::Serverless::Api
    Properties:
      StageName: prod
      Auth:
        DefaultAuthorizer: MyCognitoAuth
        Authorizers:
          MyCognitoAuth:
            UserPoolArn: arn:aws:cognito-idp:us-east-1:123456789012:userpool/us-east-1_abc
  MyBodyApi:
    Type: AWS::Serverless::Api
    Properties:
      StageName: prod
      DefinitionBody:
        swagger: "2.0"
        info: {title: body}
        paths:
          /given:
            get:
              responses: {}
  MyHttpApi:
    Type: AWS::Serverless::HttpApi
  RestFn:
    Type: AWS::Serverless::Function
    Properties:
      CodeUri: s3://bucket/a.zip
      Handler: index.handler
      Runtime: python3.12
      Events:
        Implicit1: {Type: Api, Properties: {Path: /a, Method: get}}
        Implicit2: {Type: Api, Properties: {Path: /b, Method: post}}
        Explicit1: {Type: Api, Properties: {RestApiId: !Ref MyApi, Path: /c, Method: get}}
        Explicit2: {Type: Api, Properties: {RestApiId: !Ref MyApi, Path: /d, Method: get}}
        Body1: {Type: Api, Properties: {RestApiId: !Ref MyBodyApi, Path: /e, Method: get}}
  HttpFn:
    Type: AWS::Serverless::Function
    Properties:
      CodeUri: s3://bucket/b.zip
      Handler: index.handler
      Runtime: python3.12
      Events:
        H1: {Type: HttpApi, Properties: {Path: /h1, Method: GET}}
        H2: {Type: HttpApi, Properties: {Path: /h2, Method: GET}}
        H3: {Type: HttpApi, Properties: {ApiId: !Ref MyHttpApi, Path: /h3, Method: GET}}
        H4: {Type: HttpApi, Properties: {ApiId: !Ref MyHttpApi, Path: /h4, Method: GET}}
"""

# The output's API definitions: (logical id, CloudFormation type, whether SAM made its DefinitionBody).
_APIS = [
    ("MyApi", "AWS::ApiGateway::RestApi", True),
    ("MyBodyApi", "AWS::ApiGateway::RestApi", False),
    ("ServerlessRestApi", "AWS::ApiGateway::RestApi", True),
    ("MyHttpApi", "AWS::ApiGatewayV2::Api", True),
    ("ServerlessHttpApi", "AWS::ApiGatewayV2::Api", True),
]
# The input as aws-sam-cli and cfn-lint pass it (plain dicts), and as transform() does (Py27 types first).
_INPUTS = [("plain",), ("py27",)]


def _copy_on_write_objects(root):
    """Every copy-on-write paths object and frozen-item placeholder reachable from `root` through dict storage,
    as (path, what) pairs."""
    found = []
    stack = [(root, "$")]
    while stack:
        x, where = stack.pop()
        if x is py27hash_fix._Lazy.INSTANCE:
            found.append((where, "placeholder"))
            continue
        if type(x) in py27hash_fix.COW_PATHS_TYPES:
            found.append((where, type(x).__name__))
        if isinstance(x, dict):
            stack.extend((v, f"{where}.{k}") for k, v in dict.items(x))
        elif isinstance(x, list):
            stack.extend((v, f"{where}[{i}]") for i, v in enumerate(x))
    return found


def _storage_walk(x):
    """A copy of `x` built with dict's unbound items() and get(), as C code and some serializers read a dict."""
    if isinstance(x, dict):
        return {k: _storage_walk(dict.get(x, k)) for k, _ in dict.items(x)}
    if isinstance(x, list):
        return [_storage_walk(v) for v in x]
    return x


class _ExactPy27DictDumper(yaml.SafeDumper):
    """aws-sam-cli's CfnDumper pattern (samcli/yamlhelper.py): representers registered for exactly Py27Dict and
    Py27UniStr, which PyYAML does not apply to a subclass."""


_ExactPy27DictDumper.add_representer(Py27Dict, lambda dumper, data: dumper.represent_dict(data.items()))
_ExactPy27DictDumper.add_representer(Py27UniStr, lambda dumper, data: dumper.represent_str(str(data)))


@patch("boto3.session.Session.region_name", "ap-southeast-1")
@patch("botocore.client.ClientEndpointBridge._check_default_region", mock_get_region)
class TestTranslateReturnsPlainPaths(TestCase):
    def _translate(self, kind):
        template = yaml_parse(_TEMPLATE)
        if kind == "py27":
            to_py27_compatible_template(template)
        output = Translator({}, Parser()).translate(template, {})
        return template, output

    @parameterized.expand(_INPUTS)
    def test_no_copy_on_write_paths_in_output_or_input(self, kind):
        template, output = self._translate(kind)
        self.assertEqual(_copy_on_write_objects(output), [])
        self.assertEqual(_copy_on_write_objects(template), [])

    @parameterized.expand(_INPUTS)
    def test_api_paths_are_exactly_py27dict(self, kind):
        _, output = self._translate(kind)
        for logical_id, cfn_type, made_by_sam in _APIS:
            # A DefinitionBody the template gave keeps its type: a plain dict unless transform() converted it.
            paths_type = Py27Dict if made_by_sam or kind == "py27" else dict
            resource = output["Resources"][logical_id]
            self.assertEqual(resource["Type"], cfn_type)
            paths = resource["Properties"]["Body"]["paths"]
            self.assertIs(type(paths), paths_type, logical_id)
            self.assertTrue(paths, logical_id)

    @parameterized.expand(_INPUTS)
    def test_storage_reads_work_on_output_and_input(self, kind):
        template, output = self._translate(kind)
        self.assertEqual(json.loads(json.dumps(_storage_walk(template))), json.loads(json.dumps(template)))
        expected = json.loads(json.dumps(output))
        self.assertEqual(json.loads(json.dumps(_storage_walk(output))), expected)

    @parameterized.expand(_INPUTS)
    def test_exact_py27dict_yaml_representer_works_on_output(self, kind):
        _, output = self._translate(kind)
        expected = json.loads(json.dumps(output))
        dumped = yaml.dump(output, Dumper=_ExactPy27DictDumper)
        self.assertEqual(yaml.safe_load(dumped), expected)
