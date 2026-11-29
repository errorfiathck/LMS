from pathlib import Path
from tempfile import TemporaryDirectory
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase,override_settings
from .sms_configuration import pishgam_api_key

class SMSCredentialTests(SimpleTestCase):
    @override_settings(PISHGAM_SMS_API_KEY='example-test-key',PISHGAM_SMS_API_KEY_FILE='/missing')
    def test_environment_key_has_priority(self):
        self.assertEqual(pishgam_api_key(),'example-test-key')
    @override_settings(PISHGAM_SMS_API_KEY='')
    def test_secret_file_and_invalid_configuration(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'key';path.write_text('example-file-key\n')
            with override_settings(PISHGAM_SMS_API_KEY_FILE=str(path)):
                self.assertEqual(pishgam_api_key(),'example-file-key')
                path.write_text('bad key')
                with self.assertRaises(ImproperlyConfigured) as error: pishgam_api_key()
                self.assertNotIn('bad key',str(error.exception))
                path.unlink()
                with self.assertRaises(ImproperlyConfigured): pishgam_api_key()
