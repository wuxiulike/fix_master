from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.vision_client import (
    MAX_API_RESPONSE_BYTES,
    NoRedirectHandler,
    VisionClient,
    post_json,
)


class VisionClientTests(TestCase):
    def test_transport_refuses_redirects_so_authorization_cannot_cross_origin(self):
        handler = NoRedirectHandler()

        self.assertIsNone(
            handler.redirect_request(
                Mock(),
                None,
                302,
                "Found",
                {},
                "https://other.example/collect",
            )
        )

    def test_transport_bounds_api_response_before_json_decode(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload
                self.read_size = None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, size):
                self.read_size = size
                return self.payload

        response = Response(b"{}")
        opener = Mock(open=Mock(return_value=response))

        self.assertEqual(post_json({}, {}, opener=opener), {})
        self.assertEqual(response.read_size, MAX_API_RESPONSE_BYTES + 1)

        oversized = Response(b"x" * (MAX_API_RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "过大"):
            post_json({}, {}, opener=Mock(open=Mock(return_value=oversized)))

    def test_request_uses_confirmed_model_and_image_block(self):
        transport = Mock(
            return_value={
                "choices": [
                    {
                        "message": {
                            "content": '{"page_type":"bios","confidence":0.9,"actions":[]}'
                        }
                    }
                ]
            }
        )
        client = VisionClient("secret", transport)

        client.analyze("prompt", "data:image/png;base64,AAAA")

        body = transport.call_args.args[1]
        self.assertEqual(body["model"], "deepseek-v4-flash-vision-exp")
        self.assertEqual(body["messages"][1]["content"][1]["type"], "image_url")
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_api_key_is_only_in_authorization_header(self):
        transport = Mock(
            return_value={"choices": [{"message": {"content": "{}"}}]}
        )

        VisionClient("secret", transport).analyze(
            "prompt", "data:image/png;base64,AAAA"
        )

        headers = transport.call_args.args[0]
        body = transport.call_args.args[1]
        self.assertEqual(headers["Authorization"], "Bearer secret")
        self.assertNotIn("secret", repr(body))

    def test_verify_uses_separate_strict_result_contract(self):
        transport = Mock(
            return_value={
                "choices": [
                    {
                        "message": {
                            "content": '{"achieved":true,"confidence":0.93,"evidence":["Boot menu visible"]}'
                        }
                    }
                ]
            }
        )
        client = VisionClient("secret", transport)

        result = client.verify(
            "焦点移动到 USB 启动项",
            "data:image/png;base64,AAAA",
        )

        self.assertTrue(result["achieved"])
        body = transport.call_args.args[1]
        self.assertEqual(body["model"], "deepseek-v4-flash-vision-exp")
        self.assertIn("焦点移动到 USB 启动项", body["messages"][1]["content"][0]["text"])

    def test_verify_rejects_extra_or_invalid_fields(self):
        invalid = (
            '{"achieved":true,"confidence":0.9,"evidence":[],"actions":[]}',
            '{"achieved":"yes","confidence":0.9,"evidence":[]}',
            '{"achieved":true,"confidence":2,"evidence":[]}',
        )
        for content in invalid:
            with self.subTest(content=content):
                transport = Mock(
                    return_value={"choices": [{"message": {"content": content}}]}
                )
                with self.assertRaises(ValueError):
                    VisionClient("secret", transport).verify(
                        "expected",
                        "data:image/png;base64,AAAA",
                    )
