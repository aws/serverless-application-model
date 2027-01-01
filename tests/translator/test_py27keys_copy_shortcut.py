import os
from unittest import TestCase
from unittest.mock import MagicMock, patch

from parameterized import parameterized
from samtranslator.model.exceptions import InvalidDocumentException
from samtranslator.translator.transform import transform
from samtranslator.utils.py27hash_fix import Py27Keys
from samtranslator.yaml_helper import yaml_parse

from tests.plugins.application.test_serverless_app_plugin import mock_get_region
from tests.translator.helpers import get_template_parameter_values
from tests.translator.test_translator import INPUT_FOLDER, mock_sar_service_call

TEMPLATES = sorted(os.path.splitext(f)[0] for f in os.listdir(INPUT_FOLDER) if f.endswith(".yaml"))


def _table(keys):
    return (dict(keys.keyorder), keys.size, keys.fill, keys.mask)


@patch(
    "samtranslator.plugins.application.serverless_app_plugin.ServerlessAppPlugin._sar_service_call",
    mock_sar_service_call,
)
@patch("samtranslator.translator.arn_generator._get_region_from_session", MagicMock(return_value="us-east-1"))
@patch("boto3.session.Session.region_name", "us-east-1")
@patch("botocore.client.ClientEndpointBridge._check_default_region", mock_get_region)
def _translate_checking_shortcuts(testcase):
    """Translates the test template with a Py27Keys.__deepcopy__ that, each time it takes its shortcut,
    also re-adds the keys. Returns how many shortcuts were taken and every one whose table is not the
    re-added table, slot for slot."""
    real_deepcopy = Py27Keys.__deepcopy__
    shortcuts = 0
    differences = []

    def checked_deepcopy(keys, memo):
        nonlocal shortcuts
        shortcut = keys._readd_is_same
        before = _table(keys)
        ret = real_deepcopy(keys, memo)
        if shortcut:
            shortcuts += 1
            readded = Py27Keys()
            for k in keys:
                readded.add(k)
            if not (_table(ret) == _table(readded) == before == _table(keys)):
                differences.append((before, _table(ret), _table(readded)))
        return ret

    with open(os.path.join(INPUT_FOLDER, testcase + ".yaml")) as f:
        manifest = yaml_parse(f)
    policy_loader = MagicMock()
    policy_loader.load.return_value = {
        name: f"arn:aws:iam::aws:policy/{name}"
        for name in ["AmazonDynamoDBFullAccess", "AmazonDynamoDBReadOnlyAccess", "AWSXrayWriteOnlyAccess"]
    }
    with patch.object(Py27Keys, "__deepcopy__", checked_deepcopy):
        try:
            transform(manifest, get_template_parameter_values(), policy_loader)
        except InvalidDocumentException:
            pass  # the error_ templates
    return shortcuts, differences


class TestPy27KeysCopyShortcut(TestCase):
    """Py27Keys.__deepcopy__ copies a table directly when an earlier deepcopy found that re-adding its
    keys gives the same table, so every write to the table must reset that finding. A write that does
    not reset it fails these checks, whichever test template exercises it."""

    @parameterized.expand(TEMPLATES)
    def test_shortcut_gives_the_re_added_table(self, testcase):
        _, differences = _translate_checking_shortcuts(testcase)
        self.assertEqual(differences, [])

    def test_shortcut_is_taken(self):
        shortcuts, _ = _translate_checking_shortcuts("api_with_auth_all_maximum")
        self.assertGreater(shortcuts, 0)
