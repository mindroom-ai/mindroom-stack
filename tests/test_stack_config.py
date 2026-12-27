from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "config.yaml"
CREDENTIALS_KEY = "MINDROOM_CREDENTIALS_ENCRYPTION_KEY"
sys.path.insert(0, str(ROOT / "scripts"))

import quickstart  # noqa: E402
from stack_smoke_test import _is_meaningful_assistant_body  # noqa: E402


def _load_compose_config(test_case: unittest.TestCase, env_text: str = "") -> dict:
    docker = shutil.which("docker")
    if docker is None:
        test_case.skipTest("docker executable not available in PATH")

    # Render the shipped defaults, not the operator's .env or shell overrides of compose variables.
    variables = set(re.findall(r"\$\{([A-Z0-9_]+)", (ROOT / "compose.yaml").read_text(encoding="utf-8")))
    variables.add(CREDENTIALS_KEY)  # A pass-through, not an interpolation.
    environment = {key: value for key, value in os.environ.items() if key not in variables}
    with tempfile.NamedTemporaryFile("w", suffix=".env") as env_file:
        env_file.write(env_text)
        env_file.flush()
        result = subprocess.run(
            [docker, "compose", "--env-file", env_file.name, "config", "--format", "json"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
    test_case.assertNotIn(CREDENTIALS_KEY, result.stderr)
    return json.loads(result.stdout)


def _parse_scalar(value: str) -> object:
    if value == "[]":
        return []
    if value in {"true", "false"}:
        return value == "true"
    try:
        return int(value)
    except ValueError:
        return value


def _load_stack_config() -> dict:
    lines = []
    for raw_line in CONFIG_PATH.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append((len(raw_line) - len(raw_line.lstrip(" ")), stripped))

    def parse_block(index: int, indent: int) -> tuple[object, int]:
        if lines[index][1].startswith("- "):
            items = []
            while index < len(lines) and lines[index][0] == indent and lines[index][1].startswith("- "):
                item = lines[index][1][2:].strip()
                index += 1
                key, separator, value = item.partition(": ")
                if separator:
                    entry = {key: _parse_scalar(value)}
                    if index < len(lines) and lines[index][0] > indent:
                        rest, index = parse_block(index, lines[index][0])
                        entry.update(rest)
                    items.append(entry)
                else:
                    items.append(_parse_scalar(item))
            return items, index

        data = {}
        while index < len(lines) and lines[index][0] == indent and not lines[index][1].startswith("- "):
            key, separator, value = lines[index][1].partition(":")
            if not separator:
                raise ValueError(f"Expected YAML mapping entry, got {lines[index][1]!r}")
            value = value.strip()
            index += 1
            if value:
                data[key] = _parse_scalar(value)
            elif index < len(lines) and lines[index][0] > indent:
                data[key], index = parse_block(index, lines[index][0])
            else:
                data[key] = None
        return data, index

    config, index = parse_block(0, 0)
    if index != len(lines) or not isinstance(config, dict):
        raise ValueError("Could not parse stack config")
    return config


class StackConfigTest(unittest.TestCase):
    def test_quickstart_persists_host_runtime_identity(self) -> None:
        env_file = ROOT / ".env.test-runtime-identity"
        self.addCleanup(env_file.unlink, missing_ok=True)
        env_file.write_text("ANTHROPIC_API_KEY=test\n", encoding="utf-8")
        env_values = {"ANTHROPIC_API_KEY": "test"}

        with (
            patch.object(quickstart, "ENV_FILE", env_file),
            patch.object(quickstart.os, "getuid", return_value=1234),
            patch.object(quickstart.os, "getgid", return_value=5678),
        ):
            quickstart._ensure_runtime_identity(env_values)

        self.assertEqual(env_values["MINDROOM_RUNTIME_UID"], "1234")
        self.assertEqual(env_values["MINDROOM_RUNTIME_GID"], "5678")
        self.assertIn("MINDROOM_RUNTIME_UID=1234", env_file.read_text(encoding="utf-8"))
        self.assertIn("MINDROOM_RUNTIME_GID=5678", env_file.read_text(encoding="utf-8"))

    def test_quickstart_requires_a_dashboard_api_key_compose_passes(self) -> None:
        if shutil.which("docker") is None:
            self.skipTest("docker executable not available in PATH")
        env_file = ROOT / ".env.test-dashboard-key"
        other_env_file = ROOT / ".env.test-dashboard-other"
        self.addCleanup(env_file.unlink, missing_ok=True)
        self.addCleanup(other_env_file.unlink, missing_ok=True)
        other_env_file.write_text("ANTHROPIC_API_KEY=test\n", encoding="utf-8")
        environment = {key: value for key, value in os.environ.items() if key != "MINDROOM_API_KEY"}

        # Only a key compose resolves to a non-blank value passes; quickstart generates one when none is set.
        for env_text, shell, expect_generated, expect_error in (
            ("ANTHROPIC_API_KEY=test\n", {}, True, False),
            ("MINDROOM_API_KEY=secret\n", {}, False, False),
            ("MINDROOM_API_KEY=\n", {}, False, True),
            ("MINDROOM_API_KEY=${UNSET_DASHBOARD_SECRET}\n", {}, False, True),
            ("ANTHROPIC_API_KEY=test\n", {"MINDROOM_API_KEY": ""}, False, True),
            # Compose reads another env file here, so the generated key never reaches MindRoom.
            ("ANTHROPIC_API_KEY=test\n", {"COMPOSE_ENV_FILES": str(other_env_file)}, True, True),
        ):
            with self.subTest(env_text=env_text, shell=shell):
                env_file.write_text(env_text, encoding="utf-8")
                env_values = quickstart._load_env_file(env_file)
                # Compose reads the env file quickstart writes unless the case selects another, as `up -d` would.
                compose_env = {**environment, "COMPOSE_ENV_FILES": str(env_file), **shell}
                with (
                    patch.object(quickstart, "ENV_FILE", env_file),
                    patch.dict(os.environ, compose_env, clear=True),
                ):
                    if expect_error:
                        with self.assertRaises(quickstart.QuickstartError):
                            quickstart._ensure_dashboard_api_key(env_values)
                    else:
                        quickstart._ensure_dashboard_api_key(env_values)

                generated = quickstart._load_env_file(env_file).get("MINDROOM_API_KEY", "")
                self.assertEqual(len(generated) >= 32, expect_generated)

    def test_mindroom_reads_dashboard_api_key_from_env(self) -> None:
        services = _load_compose_config(self, "MINDROOM_API_KEY=secret\n")["services"]

        self.assertEqual(services["mindroom"]["environment"]["MINDROOM_API_KEY"], "secret")

    def test_matrix_account_sign_in_compose_wiring(self) -> None:
        services = _load_compose_config(self)["services"]
        self.assertEqual(services["mindroom"]["environment"]["MATRIX_PUBLIC_HOMESERVER"], "http://localhost:8008")
        self.assertEqual(services["tuwunel"]["environment"]["TUWUNEL_WELL_KNOWN__CLIENT"], "http://localhost:8008")
        self.assertIsNone(services["mindroom"]["environment"].get(CREDENTIALS_KEY))

        public_url = "https://matrix.example.test"
        services = _load_compose_config(
            self, f"CLIENT_HOMESERVER_URL={public_url}\n{CREDENTIALS_KEY}=test\n"
        )["services"]
        self.assertEqual(services["tuwunel"]["environment"]["TUWUNEL_AUTHENTICATION__OIDC__NATIVE_AUTH"], "true")
        self.assertEqual(services["tuwunel"]["environment"]["TUWUNEL_WELL_KNOWN__CLIENT"], public_url)
        self.assertEqual(services["mindroom"]["environment"]["MATRIX_PUBLIC_HOMESERVER"], public_url)
        self.assertEqual(services["mindroom"]["environment"]["MATRIX_HOMESERVER"], "http://tuwunel:8008")
        self.assertEqual(services["mindroom"]["environment"][CREDENTIALS_KEY], "test")

    def test_matrix_user_is_deferred_and_only_its_writes_gain_approval(self) -> None:
        config = _load_stack_config()

        self.assertIn({"name": "matrix_user", "defer": True}, config["agents"]["mind"]["tools"])
        self.assertEqual(config["agents"]["assistant"]["tools"], [])
        self.assertEqual(
            config["tool_approval"], {"rules": [{"match": "matrix_user_write", "action": "require_approval"}]}
        )

    def test_stack_config_documents_model_provider_alternatives(self) -> None:
        config_text = CONFIG_PATH.read_text(encoding="utf-8")

        expected_snippets = [
            "Default stack model: Anthropic Claude Opus.",
            "openai_gpt:",
            "provider: openai",
            "id: gpt-6-astra",
            "openrouter_sonnet:",
            "provider: openrouter",
            "id: anthropic/claude-sonnet-5.5",
            "codex_gpt:",
            "provider: codex",
            "id: gpt-6.1-sol",
            "reasoning_effort: medium",
            "ollama_gemma:",
            "provider: ollama",
            "id: gemma4",
            "num_ctx: 32768",
            "ollama_qwen:",
            "id: qwen3.8:27b",
            "llama_cpp_gemma:",
            "provider: llama_cpp",
            "base_url: http://host.docker.internal:8081/v1",
            "llama_cpp_qwen:",
            "id: unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_XL",
            "azure_openai_deployment:",
            "provider: azure",
            "id: your-azure-openai-deployment",
            "bedrock_claude_opus:",
            "provider: bedrock_claude",
            "id: anthropic.claude-opus-5-5",
            "vertex_claude_sonnet:",
            "provider: vertexai_claude",
            "anthropic_fable:",
            "id: claude-fable-5-1",
            "anthropic_sonnet:",
            "id: claude-sonnet-5-5",
            "anthropic_haiku:",
            "id: claude-haiku-5-5",
        ]

        for snippet in expected_snippets:
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, config_text)
        self.assertNotIn("# default:", config_text)

    def test_stack_config_tracks_current_mindroom_starter_defaults(self) -> None:
        config = _load_stack_config()
        mind_tools = config["agents"]["mind"]["tools"]

        self.assertEqual(config["models"]["default"]["id"], "claude-opus-5-5")
        self.assertEqual(config["models"]["default"]["context_window"], 1000000)
        self.assertTrue(config["agents"]["assistant"]["accept_invites"])
        self.assertTrue(config["agents"]["mind"]["accept_invites"])
        self.assertTrue(config["router"]["accept_invites"])
        self.assertNotIn("matrix_delivery", config)
        self.assertTrue(config["defaults"]["compaction"]["enabled"])
        # Mind's shell runs in the MindRoom container, which has no worker.
        self.assertTrue(config["defaults"]["allow_shell_without_worker"])
        self.assertNotIn("knowledge_bases", config)
        self.assertNotIn("knowledge_bases", config["agents"]["mind"])
        self.assertIn("memory", mind_tools)
        self.assertIn("thread_tags", mind_tools)
        # The bundled AGENTS.md tells Mind to inspect and change the setup with config_manager.
        self.assertIn("config_manager", mind_tools)
        self.assertNotIn("mind_memory", mind_tools)
        self.assertEqual(config["memory"]["embedder"]["provider"], "sentence_transformers")
        self.assertEqual(
            config["memory"]["embedder"]["config"]["model"],
            "sentence-transformers/all-MiniLM-L6-v2",
        )
        self.assertEqual(set(config["rooms"]), {"lobby", "personal"})
        self.assertTrue(all(room["description"] for room in config["rooms"].values()))
        self.assertEqual(config["memory"]["search"]["mode"], "semantic")
        self.assertEqual(config["memory"]["search"]["include"], ["memory/**/*.md"])
        self.assertFalse(config["memory"]["search"]["include_entrypoint"])

    def test_stack_config_uses_membership_access_schema(self) -> None:
        config = _load_stack_config()

        self.assertNotIn("matrix_room_access", config)
        self.assertNotIn("authorization", config)
        self.assertEqual(
            config["room_defaults"],
            {"join_policy": "public", "listed": True},
        )
        self.assertTrue(config["agents"]["assistant"]["access"]["current_room_members"])
        self.assertTrue(config["agents"]["mind"]["access"]["current_room_members"])
        self.assertTrue(config["router"]["access"]["current_room_members"])

    def test_stack_config_documents_owner_authorization_choice(self) -> None:
        config_text = CONFIG_PATH.read_text(encoding="utf-8")

        expected_snippets = [
            "Stack default: open local dev lobby.",
            "Any registered user on this local homeserver can join managed rooms and talk to agents.",
            "Owner-only template for this Docker stack:",
            "mindroom config init",
            "mindroom connect",
            "administrators:",
            "invite_users:",
            "current_room_members: false",
            "credential_managers:",
            '"@your-user:matrix.localhost"',
        ]

        for snippet in expected_snippets:
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, config_text)

    def test_mindroom_waits_for_writable_storage_preparation(self) -> None:
        config = _load_compose_config(self)

        services = config["services"]
        self.assertIn("mindroom-permissions", services)
        self.assertEqual(
            services["mindroom"]["depends_on"]["mindroom-permissions"]["condition"],
            "service_completed_successfully",
        )

    def test_permissions_service_owner_is_configurable(self) -> None:
        config = _load_compose_config(self)
        permissions = config["services"]["mindroom-permissions"]

        self.assertEqual(permissions["environment"]["MINDROOM_RUNTIME_UID"], "1000")
        self.assertEqual(permissions["environment"]["MINDROOM_RUNTIME_GID"], "1000")
        self.assertIn("MINDROOM_RUNTIME_UID", " ".join(permissions["command"]))
        self.assertIn("MINDROOM_RUNTIME_GID", " ".join(permissions["command"]))

    def test_config_directory_is_writable_for_atomic_updates(self) -> None:
        config = _load_compose_config(self)
        permissions = config["services"]["mindroom-permissions"]
        mindroom = config["services"]["mindroom"]

        self.assertEqual(mindroom["environment"]["MINDROOM_CONFIG_PATH"], "/app/config/config.yaml")
        self.assertTrue(any(volume["target"] == "/app/config" for volume in permissions["volumes"]))
        self.assertTrue(any(volume["target"] == "/app/config" for volume in mindroom["volumes"]))
        self.assertIn("/app/config", " ".join(permissions["command"]))

    def test_connections_from_chat_need_no_mindroom_settings(self) -> None:
        config = _load_compose_config(self)
        services = config["services"]
        client_config = json.loads((ROOT / "client-config.json").read_text(encoding="utf-8"))

        self.assertEqual(services["tuwunel"]["environment"]["TUWUNEL_MINDROOM_OPENID_AUDIENCE"], "true")
        self.assertEqual(services["mindroom"]["environment"]["MINDROOM_PUBLIC_URL"], "")
        self.assertEqual(client_config["mindroom"]["computers"]["apiUrl"], "${MINDROOM_DASHBOARD_URL}")
        self.assertEqual(services["client"]["environment"]["MINDROOM_DASHBOARD_URL"], "http://localhost:8765")

    def test_client_mindroom_url_is_both_chats_server_and_mindrooms_public_url(self) -> None:
        # Chat binds tokens to the address it opens, so MindRoom must check them for the same one.
        services = _load_compose_config(self, "CLIENT_MINDROOM_URL=http://10.42.0.6:8765\n")["services"]

        self.assertEqual(services["mindroom"]["environment"]["MINDROOM_PUBLIC_URL"], "http://10.42.0.6:8765")
        self.assertEqual(services["client"]["environment"]["MINDROOM_DASHBOARD_URL"], "http://10.42.0.6:8765")

    def test_client_runs_image_entrypoint_scripts(self) -> None:
        # The image's /docker-entrypoint.d scripts apply APP_BASE_PATH and APP_ENABLE_SERVICE_WORKER.
        command = " ".join(_load_compose_config(self)["services"]["client"]["command"])

        self.assertIn("exec /docker-entrypoint.sh nginx", command)

    def test_quickstart_refuses_the_earlier_client_app(self) -> None:
        if shutil.which("docker") is None:
            self.skipTest("docker executable not available in PATH")
        env_file = ROOT / ".env.test-retired-client"
        self.addCleanup(env_file.unlink, missing_ok=True)
        environment = {key: value for key, value in os.environ.items() if key != "MINDROOM_CLIENT_IMAGE"}
        cinny = "ghcr.io/mindroom-ai/mindroom-cinny:latest"
        chat = "ghcr.io/mindroom-ai/mindroom-chat"

        # The client compose resolves decides, with its own quoting, comment and interpolation rules.
        for env_text, shell, refused in (
            (f"MINDROOM_CLIENT_IMAGE={cinny}\n", {}, True),
            (f'MINDROOM_CLIENT_IMAGE="{cinny}" # old default\n', {}, True),
            (f"MINDROOM_CLIENT_IMAGE: {cinny}\n", {}, True),
            (f"OLD={cinny}\nMINDROOM_CLIENT_IMAGE=${{OLD}}\n", {}, True),
            ("ANTHROPIC_API_KEY=test\n", {"MINDROOM_CLIENT_IMAGE": cinny}, True),
            ("ANTHROPIC_API_KEY=test\n", {}, False),
            (f"MINDROOM_CLIENT_IMAGE={chat}:latest\n", {}, False),
            (f"MINDROOM_CLIENT_IMAGE={chat}:2026.11.0\n", {}, False),
        ):
            with self.subTest(env_text=env_text, shell=shell):
                env_file.write_text(env_text, encoding="utf-8")
                compose_env = {**environment, "COMPOSE_ENV_FILES": str(env_file), **shell}
                with patch.dict(os.environ, compose_env, clear=True):
                    if refused:
                        with self.assertRaises(quickstart.QuickstartError):
                            quickstart._refuse_retired_client_image()
                    else:
                        quickstart._refuse_retired_client_image()
                self.assertEqual(env_file.read_text(encoding="utf-8"), env_text)

    def test_quickstart_stops_when_the_mindroom_image_rejects_the_config(self) -> None:
        rejected = subprocess.CalledProcessError(
            1,
            ["docker", "compose", "run"],
            output="  * defaults -> allow_shell_without_worker: Unknown key 'allow_shell_without_worker'\n",
            stderr=" Container mindroom-stack-tuwunel-1  Started\n",
        )

        # mindroom-permissions runs first, then the check, which starts nothing else.
        with patch.object(quickstart, "_compose_output", side_effect=["", rejected]) as compose:
            with self.assertRaises(quickstart.QuickstartError) as raised:
                quickstart._validate_config_with_image()

        self.assertEqual(
            [entry.args for entry in compose.call_args_list],
            [
                ("run", "--rm", "-T", "mindroom-permissions"),
                ("run", "--rm", "--no-deps", "-T", "--entrypoint", "mindroom", "mindroom", "config", "validate"),
            ],
        )

        self.assertIn("Unknown key 'allow_shell_without_worker'", str(raised.exception))
        self.assertIn("Container mindroom-stack-tuwunel-1  Started", str(raised.exception))
        self.assertIn("docker compose pull", str(raised.exception))

    def test_mindroom_reaches_local_model_servers_on_the_docker_host(self) -> None:
        mindroom = _load_compose_config(self)["services"]["mindroom"]

        self.assertEqual(mindroom["environment"]["OLLAMA_HOST"], "http://host.docker.internal:11434")
        self.assertEqual(mindroom["extra_hosts"], ["host.docker.internal=host-gateway"])

    def test_smoke_test_rejects_provider_error_replies(self) -> None:
        provider_error = (
            "ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN not set. "
            "Please set the ANTHROPIC_API_KEY environment variable."
        )

        self.assertFalse(_is_meaningful_assistant_body(provider_error, "MARKER-123"))
        self.assertTrue(_is_meaningful_assistant_body("done MARKER-123", "MARKER-123"))


class CredentialsKeyTest(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        shutil.copyfile(ROOT / "compose.yaml", root / "compose.yaml")
        self.env_file = root / ".env"
        self.env_file.write_text("COMPOSE_PROJECT_NAME=matrix-sign-in-test\n", encoding="utf-8")
        for patcher in (
            patch.object(quickstart, "STACK_ROOT", root),
            patch.object(quickstart, "ENV_FILE", self.env_file),
            patch.dict(os.environ, {"PATH": os.environ["PATH"], "HOME": str(Path.home())}, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _ensure_key(self) -> None:
        quickstart._ensure_credentials_encryption_key(quickstart._load_env_file(self.env_file))

    def _stub_volume_listing(self, output: str = "", *, returncode: int = 0):
        if shutil.which("docker") is None:
            self.skipTest("docker executable not available in PATH")
        run = subprocess.run

        def run_except_volume_listing(args, **kwargs):
            if args[:2] == ["docker", "volume"]:
                self.assertEqual(args[2:], ["ls", "--quiet", "--filter", "name=matrix-sign-in-test_mindroom_data"])
                if returncode:
                    raise subprocess.CalledProcessError(returncode, args)
                return subprocess.CompletedProcess(args, returncode, stdout=output)
            return run(args, **kwargs)

        return patch.object(subprocess, "run", side_effect=run_except_volume_listing)

    def test_new_install_generates_a_key_once(self) -> None:
        with self._stub_volume_listing("another-matrix-sign-in-test_mindroom_data\n") as run:
            self._ensure_key()
            key = quickstart._load_env_file(self.env_file)[CREDENTIALS_KEY]
            self.assertEqual(len(base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))), 32)
            saved = self.env_file.read_text(encoding="utf-8")
            self._ensure_key()

        self.assertTrue(self.env_file.read_text(encoding="utf-8") == saved)
        self.assertEqual(run.call_count, 2)  # One Compose render and one volume check, both on the first run.

    def test_existing_volume_does_not_get_a_key(self) -> None:
        with self._stub_volume_listing("matrix-sign-in-test_mindroom_data\n"):
            self._ensure_key()

        self.assertNotIn(CREDENTIALS_KEY, quickstart._load_env_file(self.env_file))

    def test_failed_volume_check_does_not_generate_a_key(self) -> None:
        with self._stub_volume_listing(returncode=1):
            self._ensure_key()

        self.assertNotIn(CREDENTIALS_KEY, quickstart._load_env_file(self.env_file))

    def test_explicit_key_in_shell_or_env_file_is_kept(self) -> None:
        original = self.env_file.read_text(encoding="utf-8")
        with patch.dict(os.environ, {CREDENTIALS_KEY: "test"}):
            self._ensure_key()
        self.assertEqual(self.env_file.read_text(encoding="utf-8"), original)

        configured = f"{original}{CREDENTIALS_KEY}=\n"  # An explicit blank is respected too.
        self.env_file.write_text(configured, encoding="utf-8")
        self._ensure_key()
        self.assertEqual(self.env_file.read_text(encoding="utf-8"), configured)


if __name__ == "__main__":
    unittest.main()
