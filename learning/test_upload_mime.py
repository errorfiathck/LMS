from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from .uploads import validate_private_upload


class M4aUploadTests(SimpleTestCase):
    def validate(self, mime, content=b'\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00'):
        upload = SimpleUploadedFile('11 May, 4.00 pm\u200b.m4a', content, content_type=mime)
        result = validate_private_upload(upload, allowed_extensions={'.m4a'},
            allowed_mime_types={'audio/mp4'}, max_bytes=1000)
        self.assertEqual(upload.tell(), 0)
        return result

    def test_recorder_and_browser_mime_variants(self):
        for mime in ('audio/mp4', 'audio/x-m4a', 'audio/m4a', 'video/mp4',
                     'application/mp4', 'application/octet-stream', '', 'audio/mp4; codecs=mp4a.40.2'):
            with self.subTest(mime=mime):
                self.assertEqual(self.validate(mime), '.m4a')

    def test_alias_does_not_bypass_signature_check(self):
        with self.assertRaises(ValidationError):
            self.validate('audio/x-m4a', b'not an audio file')

    def test_unrelated_mime_rejected(self):
        with self.assertRaises(ValidationError):
            self.validate('text/html')

    def test_recorder_padding_before_file_type(self):
        box = b'\x00\x00\x00\x10ftypM4A \x00\x00\x00\x00'
        self.assertEqual(self.validate('audio/x-m4a', b'\x00\x00\x00\x08free' + box), '.m4a')

    def test_invalid_box_size_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.validate('audio/mp4', b'\x00\x00\xff\xfffreejunk')
