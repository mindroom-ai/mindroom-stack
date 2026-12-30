# MindRoom Stack (Full Docker Compose)

<picture>
  <source media="(prefers-reduced-motion: no-preference)" srcset="https://raw.githubusercontent.com/mindroom-ai/mindroom/main/assets/logo/logo-mark-animated.svg" />
  <img src="https://raw.githubusercontent.com/mindroom-ai/mindroom/main/assets/logo/logo-mark.svg" alt="MindRoom Logo" align="right" width="120" />
</picture>

This repo starts a complete MindRoom stack in one command:
- MindRoom runtime with bundled dashboard
- Matrix Tuwunel homeserver
- MindRoom web client from a published image

## Quick Start

```bash
git clone https://github.com/mindroom-ai/mindroom-stack
cd mindroom-stack
docker compose pull
./scripts/quickstart.py
```

`docker compose pull` fetches the newest images; without it, compose reuses
older ones already on the machine, which can reject this stack's config.

On first run, `./scripts/quickstart.py` will:
- create `.env` from `.env.example` if it does not exist
- record the invoking host UID/GID in `.env` so bind-mounted files remain editable
- stop with a clear error until at least one provider key is configured
- generate a `MINDROOM_API_KEY` in `.env`, which the MindRoom UI login asks for
- generate a `MINDROOM_CREDENTIALS_ENCRYPTION_KEY` in `.env` for [Matrix account sign-in](#matrix-account-sign-in) if the MindRoom data volume does not exist
- check that the MindRoom image accepts `config/config.yaml`, and say to run `docker compose pull` when it is older
- start `docker compose`
- wait until MindRoom, the client, and the managed rooms are actually ready
- tell you exactly which `.env` settings to change if the default host ports are busy
- surface common startup problems with an explicit fix instead of a raw compose health failure
- print the exact URLs to open

Recommended fastest path:

```bash
cp .env.example .env
$EDITOR .env  # set ANTHROPIC_API_KEY
docker compose pull
./scripts/quickstart.py
```

Manual fallback:

```bash
docker compose pull &&
  MINDROOM_RUNTIME_UID=$(id -u) MINDROOM_RUNTIME_GID=$(id -g) docker compose up -d
```

Open:
- MindRoom UI: http://localhost:8765 (sign in with `MINDROOM_API_KEY` from `.env`)
- MindRoom client: http://localhost:8080
- Matrix homeserver: http://localhost:8008

If those host ports are already in use, change `HOST_HOMESERVER_PORT`,
`HOST_CLIENT_PORT`, and/or `HOST_DASHBOARD_PORT` in `.env` before starting. If
you change the homeserver or dashboard port, also keep `CLIENT_HOMESERVER_URL`
and `CLIENT_MINDROOM_URL` aligned with the new host ports.

The stack uses published images by default:
- `ghcr.io/mindroom-ai/mindroom:latest`
- `ghcr.io/mindroom-ai/mindroom-chat:latest`
- `ghcr.io/mindroom-ai/mindroom-tuwunel:latest`

If you want to pin or override the MindRoom, client, or homeserver image, set
`MINDROOM_IMAGE`, `MINDROOM_CLIENT_IMAGE`, or `MINDROOM_TUWUNEL_IMAGE` in
`.env` before starting the stack.

`ghcr.io/mindroom-ai/mindroom-chat:latest` was the earlier MindRoom Chat app,
which gets no updates, until mid-November 2026: run `docker compose pull` once
after updating to this stack version to replace a copy pulled before then. A `.env` copied from a `.env.example` of March to July
2026 sets `MINDROOM_CLIENT_IMAGE=ghcr.io/mindroom-ai/mindroom-cinny:latest`, the
same earlier app; delete that line, then run `docker compose pull` (see
[Update](#update)). `./scripts/quickstart.py` stops until you delete it.

If you access from another device, set these in `.env` before starting:

```bash
CLIENT_HOMESERVER_URL=http://<host-ip>:8008
CLIENT_MINDROOM_URL=http://<host-ip>:8765
```

MindRoom then expects to be opened at `CLIENT_MINDROOM_URL`, including from the
machine running the stack.

### Running Docker in a Linux VM

The Docker daemon must see the checkout's bind mounts: `config/` must be writable and support the permissions service's `chown`, `mind_data/` must be writable by the MindRoom runtime UID/GID, and `client-config.json` must be readable.
If your shared filesystem cannot meet these requirements, place the checkout on the guest filesystem and run Compose there.
Host and guest loopback are separate, so if the published ports are not forwarded to the host, run quickstart and the smoke test inside the guest with guest-reachable URLs.

## First Login (MindRoom Client)

1) Open the MindRoom client. By default that is http://localhost:8080.
   The client is held back until MindRoom has finished creating the managed rooms.
2) The client should already point at your homeserver via `CLIENT_HOMESERVER_URL`.
   If not, set the server to:
   - Local machine: `http://localhost:8008`
   - From another device: `http://<host-ip>:8008`
3) Create a new account (registration is enabled).
4) You should be auto-joined to:
   - `#lobby:matrix.localhost` for the shared Assistant agent
   - `#personal:matrix.localhost` for the full-profile `Mind` agent
5) Try:
   - `@mindroom_assistant:matrix.localhost hello` in `#lobby:matrix.localhost`
   - `@mindroom_mind:matrix.localhost who are you?` in `#personal:matrix.localhost`
6) Once you give an agent tools that use accounts, such as Google Drive or
   GitHub, save the provider's OAuth client in the MindRoom UI (see
   [OAuth Integration Framework](https://docs.mindroom.chat/oauth-framework/),
   and for Google
   [Google Services OAuth](https://docs.mindroom.chat/deployment/google-services-oauth/)).
   This stack's agents are shared, so their accounts, such as Google Drive, are connected in the MindRoom UI too.
   Google accepts plain HTTP only for `localhost`, so Google accounts connect only while `CLIENT_MINDROOM_URL` is a `localhost` or HTTPS address.
   Each user can connect their own accounts, such as GitHub, from **Settings → Agents & servers → Connected accounts → Open Connections** in Chat.
   The Computer button in agent rooms needs [worker computers](https://docs.mindroom.chat/tools/worker-computer/), which this stack does not set up.

The default `config/config.yaml` is set up for a shared local dev lobby:
- it uses Anthropic Claude Opus by default while following the current MindRoom starter structure
- it includes the full `Mind` agent and mounts the bundled `mind_data/` directory into the canonical Mind workspace
- managed rooms use multi-user/public access
- both `lobby` and `personal` are published to the room directory
- fresh local users are authorized by default

## Matrix Account Sign-In

The `matrix_user` tool lets Mind use your account in unencrypted rooms, and asks for approval before writing as you.
Other members see what Mind posts in a shared room and can also see anything it reads from your account and repeats there, including private messages.
Mind's shell runs inside the MindRoom process, so it can access saved logins and bypass write approval.
Before connecting, apply the entire [owner-only template](#owner-accounts-and-managed-agent-accounts) in `config/config.yaml`, including turning off `access.current_room_members`; just adding yourself to the access list is not enough.
The **Connect** card inside MindRoom Chat requires a recent Chat image.
If the card is missing in Chat, open `/connections/` at your dashboard URL (by default `http://localhost:8765/connections/`) and, if prompted to sign in, use **Open in Browser** from Connections in web Chat.
Open **Connections → Agents & tools**, select **Connect** for your Matrix account, and approve the device code on your homeserver as the same account.

This needs a MindRoom image with Matrix account sign-in and `MATRIX_PUBLIC_HOMESERVER` support, and a Tuwunel image with native OIDC device sign-in.
If you access the stack from another device, use an HTTPS `CLIENT_HOMESERVER_URL` for device sign-in; plain HTTP works only on loopback.

Quickstart generates the credential encryption key only if the current Compose project's MindRoom data volume is absent.
For a second project, use a separate checkout and set a different `COMPOSE_PROJECT_NAME` and different host ports in its `.env`; otherwise both checkouts use the same data volumes.
**Do not set the key on an existing install until you have backed up its data and planned to migrate or re-enter any saved credentials: enabling encryption makes existing plaintext credentials and the plaintext egress broker CA key unreadable.**
See [Matrix Account](https://docs.mindroom.chat/connections-portal/#matrix-account) for the backend requirements.
When ready to opt in, or for a fresh manual install, add `MINDROOM_CREDENTIALS_ENCRYPTION_KEY` to `.env` if neither `.env` nor your shell already sets it:

```bash
printf '\nMINDROOM_CREDENTIALS_ENCRYPTION_KEY=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
```

Keep the key private and back it up with your data, because replacing or losing it makes encrypted credentials unreadable.
Run `docker compose up -d` to apply the new setting.

## Owner Accounts And Managed Agent Accounts

The Docker stack does not run `mindroom config init` or `mindroom connect`.
It ships this repo's `config/config.yaml` and starts a local Tuwunel homeserver with open registration for local development.
That can make the standard owner-account flow easy to miss.

In the normal hosted/local onboarding flow, `mindroom config init` writes owner placeholders into membership access fields.
Then `mindroom connect --pair-code ...` replaces those placeholders with the Matrix account you paired.
That covers using your ordinary human Matrix account as the MindRoom owner.

Because stack users edit this repo's `config/config.yaml` directly, the owner-only template is documented in that file beside the active membership access blocks.
Replace `@your-user:matrix.localhost` with your Matrix account if you want to lock the stack to one owner.

This stack takes a different local-dev default: each responder allows current room members.
Any fresh local user on the stack homeserver can join the published managed rooms and talk to the agents.
That includes Mind's `shell`, which runs commands in the MindRoom container as MindRoom's own user, so they can read MindRoom's config, provider keys, dashboard key, and data, change its config, its data, and keys saved in the UI, act as its Matrix accounts, and reach whatever the container can: the Docker host, your network, and the internet.
Anyone who can reach the homeserver port can register, so make the stack owner-only before other people can reach it.
To make the stack owner-only, follow the template in `config/config.yaml` to switch rooms to invite-only and grant the owner explicitly.

Agent accounts are separate managed Matrix users.
MindRoom creates and persists them in the stack `mindroom_data` Docker volume.
Importing pre-existing agent account credentials is not part of this stack quickstart.

With only `ANTHROPIC_API_KEY` set, the chat flow works end to end. The default
stack config now prefers a local `sentence_transformers` embedder for semantic
search over the Mind workspace `memory/` directory, so no separate embedding
API key is required by default.

If your installed MindRoom image predates that embedder support, the quickstart
script will tell you to update `MINDROOM_IMAGE` or temporarily switch the
embedder back to `openai` or `ollama`.

If `matrix.localhost` doesn’t resolve on your device, either:
- use `http://<host-ip>:8008`, or
- add a hosts entry for `matrix.localhost` pointing at your host IP.

## Smoke Test

After starting the stack with a working provider key, run the smoke test from the stack checkout.
With the default URLs:

```bash
python3 scripts/stack_smoke_test.py --restart-check
```

If you set `CLIENT_HOMESERVER_URL`, configure it without a trailing slash and pass that exact URL as `--homeserver`.
The address must be reachable from where you run the test and must match the URL in the client's served `config.json` literally, so `localhost` and `127.0.0.1` are not interchangeable here.
For example, with `CLIENT_HOMESERVER_URL=http://127.0.0.1:8008`:

```bash
python3 scripts/stack_smoke_test.py --restart-check --homeserver http://127.0.0.1:8008
```

If you change `HOST_CLIENT_PORT` or `HOST_DASHBOARD_PORT`, use `--client-url` or `--dashboard-url`, respectively, to pass the corresponding reachable URLs.
If you change `MATRIX_SERVER_NAME`, use it instead of `matrix.localhost` in `--assistant-room-alias`, `--mind-room-alias`, `--assistant-user-id`, and `--mind-user-id`.

This checks:
- homeserver, dashboard, and client reachability
- fresh-user auto-join into `#lobby:matrix.localhost` and `#personal:matrix.localhost`
- a real `assistant` reply in the lobby
- a real `mind` reply in the personal room
- a full `docker compose restart` followed by another successful `mind` reply

## Configure Models

Edit `config/config.yaml` and restart MindRoom:

```bash
docker compose restart mindroom
```

Example OpenAI-compatible base URL:

```yaml
models:
  main:
    provider: openai
    id: your-model-id
    extra_kwargs:
      base_url: http://your-openai-compatible-server/v1
```

Example embedding config:

```yaml
memory:
  embedder:
    provider: openai
    config:
      model: embeddinggemma:300m
      host: http://your-embeddings-server/v1
```

Ensure `.env` has a valid API key for the provider you use, then run
`docker compose up -d` so MindRoom starts with it.

Local model servers running on the Docker host are reachable from MindRoom at
`host.docker.internal`, not `localhost`. The commented Ollama and llama.cpp
presets in `config/config.yaml` already use that address. On Linux, make the
server listen beyond loopback (for example `OLLAMA_HOST=0.0.0.0 ollama serve`)
and let the host firewall accept its port from Docker networks. A `.env` copied
from an older `.env.example` still sets `OLLAMA_HOST=http://localhost:11434`;
change it to `http://host.docker.internal:11434`.

## API Keys

API keys can be configured in two ways:

1. **`.env` file** -- set keys before starting the stack, or run `docker compose up -d` after editing.
2. **MindRoom UI** -- go to the dashboard URL from `.env` (default `http://localhost:8765`) and configure keys in the integrations settings.

MindRoom reads the `.env` keys from its environment on every start and stores no
copy, so removing a key from `.env` and running `docker compose up -d` stops
MindRoom from using it. `docker compose restart` keeps the old values.
A key saved in the UI takes precedence over the `.env` value for the same provider.

> **Note:** The default `config/config.yaml` uses `provider: anthropic`, so you need
> `ANTHROPIC_API_KEY` set in `.env` (or configured via the UI) for the assistant
> to work.

## Dashboard Login

The MindRoom UI listens on every interface of the host, so `./scripts/quickstart.py`
protects it with a random `MINDROOM_API_KEY` in `.env`. Its login page names
`/app/config/.env`, the path inside the container; in this stack the key is in
the stack's `.env`. Quickstart refuses to start MindRoom without a key; the
manual `docker compose up -d` leaves the UI open to anyone who can reach its
port unless you set `MINDROOM_API_KEY` in `.env` yourself. Open the UI at
`CLIENT_MINDROOM_URL`: once signed in, changes made from any other address are
refused.

## Update

```bash
docker compose down &&
  git pull &&
  docker compose pull &&
  ./scripts/quickstart.py
```

Stop the stack first: MindRoom reloads `config/config.yaml` as soon as it
changes. If `git pull` refuses because of changes of yours, such as
`config/config.yaml` saved from the MindRoom UI or Mind's notes in
`mind_data/`, run `git stash`, `git pull` and `git stash pop`, resolve any
conflict, then run `docker compose pull && ./scripts/quickstart.py`.
`docker compose pull` matters because `docker compose up -d` keeps the `latest`
images it pulled before, and a config from a newer stack can need a newer
MindRoom image. With an image that exists only on your machine set in `.env`,
use `docker compose pull --ignore-pull-failures`.

Quickstart stops while neither `.env` nor your shell holds a provider key. If
your keys are saved in the MindRoom UI, or you use only local models, delete a
`MINDROOM_CLIENT_IMAGE=ghcr.io/mindroom-ai/mindroom-cinny:latest` line if `.env`
has one, and end with the [manual fallback](#quick-start) instead of
`./scripts/quickstart.py`.

## Stop

```bash
docker compose down
```

## Troubleshooting

- Port already in use: update `HOST_HOMESERVER_PORT`, `HOST_CLIENT_PORT`, and/or
  `HOST_DASHBOARD_PORT` in `.env`. If you change the homeserver or dashboard
  port, also update `CLIENT_HOMESERVER_URL` or `CLIENT_MINDROOM_URL` to match.
- The stack is taking a while to come up: rerun `./scripts/quickstart.py --wait-only`
  to block until the dashboard, client, and managed rooms are ready.
- `docker compose up -d` keeps waiting for `mindroom` and `docker compose logs mindroom`
  shows `Unknown key` or another config error: the MindRoom image is older or newer than
  the stack's config. Run `docker compose pull` (or move a `MINDROOM_IMAGE` you pinned
  in `.env` to a newer release), or follow [Update](#update) when the stack checkout is
  the older one, then rerun. `./scripts/quickstart.py` checks this
  before it starts the stack.
- The dashboard shows a config error: ensure MindRoom is running and `config/config.yaml` is valid.
- Agents don't respond: set a real API key in `.env` (or via the UI) and run `docker compose up -d`.
- If you changed `.env` after first startup, run `docker compose up -d`; `docker compose restart` does not reread `.env`.
- To test a different MindRoom, client, or homeserver build, point `MINDROOM_IMAGE`, `MINDROOM_CLIENT_IMAGE`, or `MINDROOM_TUWUNEL_IMAGE` at another image tag before starting the stack.

## Production Notes

This stack is optimized for quick local setup. For production:
- Set `TUWUNEL_ALLOW_REGISTRATION=false` or configure `TUWUNEL_REGISTRATION_TOKEN`, and remove the open-registration override used for local development.
- Use TLS and a reverse proxy.
- Make the stack owner-only (see [Owner Accounts And Managed Agent Accounts](#owner-accounts-and-managed-agent-accounts)) or remove `shell` from Mind: its commands run in the MindRoom container with MindRoom's config, keys, and data.
