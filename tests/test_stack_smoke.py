from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import stack_smoke_test as smoke

CLIENT_TEMPLATE = Path(__file__).resolve().parents[1] / "client-config.json"


class StackSmokeTest(unittest.TestCase):
    def _check_client_config(self, configured_url: str, argv: list[str]) -> None:
        template = CLIENT_TEMPLATE.read_text(encoding="utf-8")
        config = json.loads(
            template.replace("${CLIENT_HOMESERVER_URL}", configured_url)
        )
        with (
            patch.object(sys, "argv", ["stack_smoke_test.py", *argv]),
            patch.object(smoke, "_request_json", return_value=config) as request,
        ):
            args = smoke.parse_args()
            smoke._assert_client_config(args.client_url, args.homeserver)
        request.assert_called_once_with("GET", "http://localhost:8080/config.json")

    def test_accepts_default_client_config(self) -> None:
        self._check_client_config("http://localhost:8008", [])

    def test_numeric_loopback_must_match_literally(self) -> None:
        configured_url = "http://127.0.0.1:8008"
        self._check_client_config(configured_url, ["--homeserver", configured_url])
        with self.assertRaisesRegex(smoke.SmokeTestError, "Client config mismatch"):
            self._check_client_config(configured_url, [])
