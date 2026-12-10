# ImmichPeopleMerge <!-- omit from toc -->

Find and merge similar people in Immich using face-embedding distance.

ImmichPeopleMerge is a self-hosted web app for Immich users.
It finds every person and unassigned face similar to a chosen person and lets you visually verify the candidates and merge them in bulk.
It also explains Immich's face recognition settings.
It runs as a container beside Immich, and the [Setup][setup] section below gives every step.

## Build and Distribution <!-- omit from toc -->

- **Source Code**: [GitHub][github-link] for source, issues, and the CI/CD pipelines.
- **Versioned Releases**: [GitHub Releases][releases-link] for tagged releases.
- **Docker Images**: [Docker Hub][docker-hub-link] for container images.

### Build Status <!-- omit from toc -->

[![Release Status][release-status-shield]][actions-link]\
[![Docker Status][docker-status-shield]][actions-link]\
[![Last Commit][last-commit-shield]][commits-link]\
[![Codecov][codecov-shield]][codecov-link]

### Releases <!-- omit from toc -->

[![GitHub Release][release-version-shield]][releases-link]\
[![GitHub Pre-Release][pre-release-version-shield]][releases-link]\
[![Docker Latest][docker-latest-version-shield]][docker-hub-link]\
[![Docker Develop][docker-develop-version-shield]][docker-hub-link]

### Release Notes <!-- omit from toc -->

**Version 0.1**:

**Summary**:

- First release.
- Finds every person and loose face within a chosen distance of one person, using Immich's face embeddings.
- Lets you check the candidates visually and merge them into the person in bulk, with dry run on by default.
- Keeps a journal of every merge run.
- Explains Immich's face recognition settings, and changes them only once you allow it.
- Tested against Immich 3.4.2 and a 4.0.0 release candidate.

See [Release History][history] for complete release notes and older versions.

## Table of Contents <!-- omit from toc -->

- [Setup](#setup)
  - [Requirements](#requirements)
  - [1. Create the Read-Only Database Role](#1-create-the-read-only-database-role)
  - [2. Create the API Key](#2-create-the-api-key)
  - [3. Prepare the Files](#3-prepare-the-files)
  - [4. Start It](#4-start-it)
  - [5. Turn Off Dry Run](#5-turn-off-dry-run)
  - [Configuration](#configuration)
- [How This Project Is Built](#how-this-project-is-built)
- [Questions or Issues](#questions-or-issues)
- [Contributing](#contributing)
- [3rd Party Tools](#3rd-party-tools)
- [License](#license)

## Setup

ImmichPeopleMerge has no login of its own.
Anyone who can reach its port can browse your people and merge them.
Run it only on a trusted network, behind a reverse proxy that does its own authentication.
The example below publishes the port on loopback only for that reason.

It reads face embeddings straight from Immich's database through a read-only role, and it sends every change through the Immich API with your key.
It never writes to the database.

### Requirements

- Immich 3.4.2 to 4.0.0, the range the tool writes to Immich on.
  It was tested on 3.4.2 and on a 4.0.0 release candidate.
  On another version you can browse and dry-run, but a live merge or a settings change is refused until you set `PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true`.
- Docker with Compose, on the host that runs Immich's own compose project.
- An Immich API key, and access to Immich's Postgres to create a read-only role.

### 1. Create the Read-Only Database Role

Open `psql` in Immich's database container, from the directory holding Immich's `docker-compose.yml`.
The user and database names below are Immich's defaults, `DB_USERNAME` and `DB_DATABASE_NAME` in its `.env`.

```shell
docker compose exec database psql -U postgres -d immich
```

Create the role with `SELECT` on the tables the tool reads, and nothing else.
Choose your own password.

```sql
CREATE ROLE peoplemerge_ro LOGIN PASSWORD '<password>';
GRANT CONNECT ON DATABASE immich TO peoplemerge_ro;
GRANT USAGE ON SCHEMA public TO peoplemerge_ro;
GRANT SELECT ON face_search, asset_face, person, asset, asset_edit, system_metadata TO peoplemerge_ro;
```

A role created for an earlier version of the tool also needs `GRANT SELECT ON asset_edit TO peoplemerge_ro;`, since the tool reads rotate edits to show faces upright.
The Status page names any table the role cannot read.

### 2. Create the API Key

In Immich, open Account Settings, then API Keys, and create a key with these permissions.
The key belongs to your account, and the tool only reads and merges that account's people and faces.

| Permission | What it is for |
| --- | --- |
| `user.read` | Finds the account the key belongs to |
| `person.read`, `face.read` | Read people and faces |
| `asset.read`, `asset.view` | Show the face crops and photos |
| `person.merge` | Merges people. Without it every merge is a dry run |
| `face.update` | Puts a loose face on a person. Without it loose faces are view-only |
| `asset.download` | Zooms to the original resolution |
| `userPreference.read`, `userPreference.update` | Show and change your People preferences on the Settings page |

An optional second key, from an admin account, lets the Settings page show Immich's face recognition settings and job queues.
Give it `adminConfig.read` and `queue.read`.
Add `adminConfig.update` only if you want the tool to change those settings.

The tool changes no Immich setting, your People preferences included, until you tick "Allow this tool to change Immich settings" on its Settings page.
A server setting that Immich's own config file manages stays read-only.

### 3. Prepare the Files

Work in the directory holding Immich's `docker-compose.yml`, and save the example [`compose.yml`][compose] there as `immich-people-merge.yml`.
Do not keep the name `compose.yml`, since Compose would then load it in place of Immich's own file for every plain `docker compose` command.
The container runs as uid 1000 on a read-only root filesystem, so create its directories owned by uid 1000.
The example compose file refuses to start while either directory is missing, rather than letting Docker create it owned by root.

```shell
mkdir -p config cache .secrets
sudo chown 1000:1000 config cache
```

Write each secret to its own file, one value per file.
A password with characters such as `@`, `:`, or `/` must be percent-encoded in the URL.

```shell
printf '%s\n' '<api key>' > .secrets/immich_api_key
printf '%s\n' 'postgresql://peoplemerge_ro:<password>@database:5432/immich' > .secrets/immich_database_url
chmod 600 .secrets/*
sudo chown 1000:1000 .secrets/*
```

For the optional admin key, write `.secrets/immich_admin_api_key` the same way.
Then uncomment the `IMMICH_ADMIN_API_KEY_FILE` line and both `immich_admin_api_key` entries in `immich-people-merge.yml`.

### 4. Start It

Start it as part of Immich's project, so the service names `immich-server` and `database` resolve.

```shell
docker compose -f docker-compose.yml -f immich-people-merge.yml up -d
```

Open `http://127.0.0.1:8080`, or the address your reverse proxy gives it.
The Status page shows whether the tool reached Immich and the database, which permissions the key carries, and whether merges are live.

### 5. Turn Off Dry Run

The tool starts in dry run, so a merge only simulates and sends nothing to Immich.
Try a few merges that way first.
Then set `"dry_run": false` in `config/settings.json`, which the tool creates the first time the page loads and applies without a restart.
The file belongs to uid 1000, so edit it with `sudo` if that is not your user.
A merge in Immich cannot be undone.
The tool keeps a journal of every run, listed under Recent merges on the Status page.

### Configuration

| Variable | Meaning | Default |
| --- | --- | --- |
| `IMMICH_URL` | Immich's base URL as the container reaches it, without `/api` | unset |
| `IMMICH_EXTERNAL_URL` | Immich's address in your browser, for the links the tool opens | unset |
| `IMMICH_API_KEY_FILE` | File holding the API key | unset |
| `IMMICH_ADMIN_API_KEY_FILE` | File holding the optional admin key | unset |
| `DATABASE_URL_FILE` | File holding the read-only `postgresql://` URL | unset |
| `PEOPLEMERGE_PORT` | Listen port inside the container | `8080` |
| `PEOPLEMERGE_CONFIG_DIR` | Directory for `settings.json` and `state.db` | `/config` |
| `PEOPLEMERGE_CACHE_DIR` | Face crop cache directory | `/cache` |
| `PEOPLEMERGE_STATIC_DIR` | Directory the app serves the built frontend from | `/app/static` |
| `PEOPLEMERGE_ALLOW_UNTESTED_VERSION` | `true` allows live merges and settings changes on an Immich version outside the tested range | unset |

`/config` holds `settings.json` and the `state.db` journal, and `/cache` holds the face crop cache.
Stop the tool while you upgrade Immich across a major version, and check the Status page once it is back.

`settings.json` holds the tool's own settings.
The tool applies a hand edit without a restart, and keeps the last good settings while the file cannot be read.

| Field | Meaning | Default |
| --- | --- | --- |
| `dry_run` | Simulates merges instead of sending them | `true` |
| `default_distance_cap` | Initial distance cap for a candidate search, above 0 and at most 1 | `0.6` |
| `merge_chunk_size` | People per merge call | `50` |
| `theme` | `dark` or `light` | `dark` |
| `allow_immich_config_writes` | Lets the tool change Immich settings, set by the Settings page checkbox | `false` |

## How This Project Is Built

ImmichPeopleMerge is built mostly by an AI coding agent, [Claude Code][claude-code-link], working under a human maintainer.
It is the maintainer's first project built this way, and this section says so plainly rather than leaving it to be guessed.

- **The maintainer writes the specification.** The problem, the requirements, the design decisions, and the [design document][design] come from the maintainer.
- **The agent writes most of the code, tests, and documentation.** It works from that specification and the rules in [AGENTS.md][agents].
- **The maintainer validates the result.** Each feature is tested by hand against a disposable copy of a real Immich library before it is trusted.
- **Automated gates check every change.** Linters, strict mypy and TypeScript type checks, and tests run on every change, and an independent agent review runs before each pull request.

A change is not merged because an agent wrote it or because the gates pass.
It is merged once the maintainer has tested it and accepts it.

## Questions or Issues

Report bugs and ask questions in [GitHub Issues][issues-link].

## Contributing

Contributions from people and from AI agents are welcome, and both are held to the same bar.
[CONTRIBUTING.md][contributing] explains how to write an issue and a pull request, with guidance for agents doing either.

## 3rd Party Tools

The third-party tools, libraries, and actions this project depends on.

- [actionlint][actionlint-link]: GitHub Actions workflow linter.
- [Claude Code][claude-code-link]: AI coding agent that writes most of this project.
- [Codecov][codecov-link]: Coverage reporting service.
- [cspell][cspell-link]: Spell checker.
- [Docker][docker-link]: Container build and runtime platform.
- [editorconfig-checker][editorconfig-checker-link]: Line-ending and whitespace linter.
- [ESLint][eslint-link]: JavaScript and TypeScript linter, with [typescript-eslint][typescript-eslint-link] and the React Hooks plugin.
- [FastAPI][fastapi-link]: Web framework for the backend.
- [GitHub Actions][github-actions-link]: CI and automation runner.
- [GitHub Dependabot][dependabot-link]: Dependency update bot.
- [Hatchling][hatchling-link]: Python build backend.
- [HTTPX][httpx-link]: HTTP client for the Immich API.
- [Immich][immich-link]: Self-hosted photo and video management platform.
- [jsdom][jsdom-link]: Browser environment for the frontend unit tests.
- [markdownlint-cli2][markdownlint-link]: Markdown linter.
- [mypy][mypy-link]: Static type checker for Python, the one CI runs.
- [Nerdbank.GitVersioning][nbgv-link]: Version computation from git height.
- [Node.js][nodejs-link]: JavaScript runtime and npm, which build and test the frontend.
- [NumPy][numpy-link]: Array math for the face embeddings.
- [Paths Filter][paths-filter-link]: GitHub action that filters jobs by changed paths.
- [Pillow][pillow-link]: Image library that cuts the face crops.
- [Playwright][playwright-link]: Browser test runner for the end-to-end tests.
- [PostgreSQL][postgresql-link]: Immich's database, which the tool reads through a read-only role.
- [pre-commit][pre-commit-link]: Git hook manager.
- [psycopg][psycopg-link]: PostgreSQL driver.
- [Pydantic][pydantic-link]: Data validation for settings and requests.
- [pyright][pyright-link]: Static type checker for Python, run in the editor through Pylance.
- [pytest][pytest-link]: Python test runner, with [pytest-cov][pytest-cov-link] for coverage.
- [Python][python-link]: Backend language and runtime.
- [React][react-link]: UI library for the frontend.
- [ruff][ruff-link]: Python linter and formatter.
- [ShellCheck][shellcheck-link]: Shell script linter.
- [shfmt][shfmt-link]: Shell script formatter.
- [SQLite][sqlite-link]: Embedded database that holds the tool's state.
- [Tailwind CSS][tailwindcss-link]: Utility-first CSS framework for the frontend.
- [TanStack Virtual][tanstack-virtual-link]: Virtualized rendering for the long grids and lists.
- [Testing Library][testing-library-link]: Component test helpers for React.
- [TypeScript][typescript-link]: Typed language of the frontend.
- [uv][uv-link]: Python package and project manager.
- [Uvicorn][uvicorn-link]: ASGI server that runs the backend.
- [Vite][vite-link]: Frontend build tool and development server.
- [Vitest][vitest-link]: Frontend unit test runner.

## License

Licensed under the [MIT License][license]\
![GitHub License][license-shield]

<!-- Sections -->

[setup]: #setup

<!-- Shields -->

[codecov-shield]: https://img.shields.io/codecov/c/github/ptr727/ImmichPeopleMerge?logo=codecov&label=Coverage
[docker-develop-version-shield]: https://img.shields.io/docker/v/ptr727/immichpeoplemerge/develop?label=Docker%20Develop&logo=docker&color=orange
[docker-latest-version-shield]: https://img.shields.io/docker/v/ptr727/immichpeoplemerge/latest?label=Docker%20Latest&logo=docker
[docker-status-shield]: https://img.shields.io/github/actions/workflow/status/ptr727/ImmichPeopleMerge/publish-release.yml?event=schedule&logo=github&label=Docker%20Build
[last-commit-shield]: https://img.shields.io/github/last-commit/ptr727/ImmichPeopleMerge?logo=github&label=Last%20Commit
[license-shield]: https://img.shields.io/github/license/ptr727/ImmichPeopleMerge?label=License
[pre-release-version-shield]: https://img.shields.io/github/v/release/ptr727/ImmichPeopleMerge?include_prereleases&filter=*-g*&label=GitHub%20Pre-Release&logo=github
[release-status-shield]: https://img.shields.io/github/actions/workflow/status/ptr727/ImmichPeopleMerge/publish-release.yml?event=schedule&logo=github&label=Releases%20Build
[release-version-shield]: https://img.shields.io/github/v/release/ptr727/ImmichPeopleMerge?logo=github&label=GitHub%20Release

<!-- Distribution -->

[actions-link]: https://github.com/ptr727/ImmichPeopleMerge/actions
[commits-link]: https://github.com/ptr727/ImmichPeopleMerge/commits/main
[docker-hub-link]: https://hub.docker.com/r/ptr727/immichpeoplemerge
[github-link]: https://github.com/ptr727/ImmichPeopleMerge
[issues-link]: https://github.com/ptr727/ImmichPeopleMerge/issues
[releases-link]: https://github.com/ptr727/ImmichPeopleMerge/releases

<!-- Repo -->

[agents]: ./AGENTS.md
[compose]: ./Docker/compose.yml
[contributing]: ./CONTRIBUTING.md
[design]: ./docs/DESIGN.md
[history]: ./HISTORY.md
[license]: ./LICENSE

<!-- External -->

[actionlint-link]: https://github.com/rhysd/actionlint
[claude-code-link]: https://claude.com/claude-code
[codecov-link]: https://about.codecov.io/
[cspell-link]: https://cspell.org
[dependabot-link]: https://github.com/dependabot
[docker-link]: https://www.docker.com/
[editorconfig-checker-link]: https://github.com/editorconfig-checker/editorconfig-checker
[eslint-link]: https://eslint.org/
[fastapi-link]: https://fastapi.tiangolo.com/
[github-actions-link]: https://github.com/actions
[hatchling-link]: https://hatch.pypa.io/
[httpx-link]: https://www.python-httpx.org/
[immich-link]: https://immich.app
[jsdom-link]: https://github.com/jsdom/jsdom
[markdownlint-link]: https://github.com/DavidAnson/markdownlint-cli2
[mypy-link]: https://mypy-lang.org/
[nbgv-link]: https://github.com/dotnet/Nerdbank.GitVersioning
[nodejs-link]: https://nodejs.org/
[numpy-link]: https://numpy.org/
[paths-filter-link]: https://github.com/dorny/paths-filter
[pillow-link]: https://python-pillow.github.io/
[playwright-link]: https://playwright.dev/
[postgresql-link]: https://www.postgresql.org/
[pre-commit-link]: https://pre-commit.com/
[psycopg-link]: https://www.psycopg.org/
[pydantic-link]: https://docs.pydantic.dev/
[pyright-link]: https://github.com/microsoft/pyright
[pytest-cov-link]: https://github.com/pytest-dev/pytest-cov
[pytest-link]: https://docs.pytest.org/
[python-link]: https://www.python.org/
[react-link]: https://react.dev/
[ruff-link]: https://docs.astral.sh/ruff/
[shellcheck-link]: https://www.shellcheck.net/
[shfmt-link]: https://github.com/mvdan/sh
[sqlite-link]: https://sqlite.org/
[tailwindcss-link]: https://tailwindcss.com/
[tanstack-virtual-link]: https://tanstack.com/virtual
[testing-library-link]: https://testing-library.com/
[typescript-eslint-link]: https://typescript-eslint.io/
[typescript-link]: https://www.typescriptlang.org/
[uv-link]: https://docs.astral.sh/uv/
[uvicorn-link]: https://www.uvicorn.org/
[vite-link]: https://vite.dev/
[vitest-link]: https://vitest.dev/
