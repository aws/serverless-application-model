from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from samtranslator.open_api.open_api import OpenApiEditor
from samtranslator.swagger.swagger import SwaggerEditor
from samtranslator.translator.transform import transform
from samtranslator.utils.py27hash_fix import _EXACT_REFCOUNTS


def _functions_with_events(event_type, method, api_id=None):
    def events(i):
        properties = {"Path": f"/p{i}", "Method": method}
        if api_id:
            properties["RestApiId"] = {"Ref": api_id}
        return {"Api": {"Type": event_type, "Properties": properties}}

    return {
        "Transform": "AWS::Serverless-2016-10-31",
        "Resources": {
            f"Fn{i}": {
                "Type": "AWS::Serverless::Function",
                "Properties": {
                    "CodeUri": f"s3://bucket/key{i}.zip",
                    "Handler": "index.handler",
                    "Runtime": "python3.12",
                    "Events": events(i),
                },
            }
            for i in range(2)
        },
    }


def _explicit_api_with_events():
    template = _functions_with_events("Api", "get", api_id="MyApi")
    template["Resources"]["MyApi"] = {
        "Type": "AWS::Serverless::Api",
        "Properties": {
            "StageName": "prod",
            "Auth": {
                "DefaultAuthorizer": "MyCognitoAuth",
                "Authorizers": {
                    "MyCognitoAuth": {
                        "UserPoolArn": "arn:aws:cognito-idp:us-east-1:123456789012:userpool/us-east-1_abc"
                    }
                },
            },
        },
    }
    return template


@skipUnless(_EXACT_REFCOUNTS, "the proof is switched off on this interpreter")
class TestDocumentHandOver(TestCase):
    """Each take_*() call in a translate hands the editor's own document over, without a copy:
    no caller keeps another reference to the document or to anything in it. And each editor built
    for one event still shares the other path items with its input document when it hands over
    (`_shares_paths_but` is the event's path): a full copy when the editor is built, or a
    copy-on-write before take_*(), would copy every path item again for each event."""

    def _assert_every_take_hands_over(self, editor_class, take, template, shares):
        handed_over = []
        shared_paths = []
        real_take = getattr(editor_class, take)

        def spy(editor):
            own = id(editor._doc)  # only the id: a reference would make take_*() copy
            shared_paths.append(editor._shares_paths_but)  # a path string: no part of the document
            doc = real_take(editor)
            handed_over.append(id(doc) == own)
            return doc

        with patch.object(editor_class, take, spy):
            transform(template, {}, Mock())
        self.assertEqual(shared_paths, shares)
        self.assertEqual(handed_over, [True] * len(shares))

    # 2 events, in the order SAM visits them: 2 add_path calls and 1 path-conditions pass in the
    # implicit API plugin, then 2 event integrations. The path-conditions pass may write under any
    # path, so its editor is built without edits_only_path and shares nothing.
    def test_api_events(self):
        self._assert_every_take_hands_over(
            SwaggerEditor, "take_swagger", _functions_with_events("Api", "get"), ["/p1", "/p0", None, "/p1", "/p0"]
        )

    def test_http_api_events(self):
        self._assert_every_take_hands_over(
            OpenApiEditor, "take_openapi", _functions_with_events("HttpApi", "GET"), ["/p0", "/p1", None, "/p0", "/p1"]
        )

    # 2 events on an explicit Api whose body SAM generates: 2 add_path calls and 2 path-conditions
    # passes in the implicit API plugin, then 2 event integrations (with the API's default authorizer)
    def test_explicit_api_events(self):
        self._assert_every_take_hands_over(
            SwaggerEditor, "take_swagger", _explicit_api_with_events(), ["/p1", "/p0", None, None, "/p1", "/p0"]
        )
