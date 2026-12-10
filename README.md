# ImmichPeopleMerge <!-- omit from toc -->

Find and merge similar people in Immich using face-embedding distance.

ImmichPeopleMerge is a self-hosted web app for Immich users.
It finds every person and unassigned face similar to a chosen person and lets you visually verify the candidates and merge them in bulk.
It also explains Immich's face recognition settings.
The project is under development and is not yet usable.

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

- Under development and not yet released.

See [Release History][history] for complete release notes and older versions.

## Table of Contents <!-- omit from toc -->

- [How This Project Is Built](#how-this-project-is-built)
- [Questions or Issues](#questions-or-issues)
- [Contributing](#contributing)
- [3rd Party Tools](#3rd-party-tools)
- [License](#license)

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

- [Claude Code][claude-code-link]: AI coding agent that writes most of this project.
- [Codecov][codecov-link]: Coverage reporting service.
- [cspell][cspell-link]: Spell checker.
- [Docker][docker-link]: Container build and runtime platform.
- [editorconfig-checker][editorconfig-checker-link]: Line-ending and whitespace linter.
- [GitHub Actions][github-actions-link]: CI and automation runner.
- [GitHub Dependabot][dependabot-link]: Dependency update bot.
- [Immich][immich-link]: Self-hosted photo and video management platform.
- [markdownlint-cli2][markdownlint-link]: Markdown linter.
- [Nerdbank.GitVersioning][nbgv-link]: Version computation from git height.
- [Paths Filter][paths-filter-link]: GitHub action that filters jobs by changed paths.
- [pre-commit][pre-commit-link]: Git hook manager.
- [pyright][pyright-link]: Static type checker for Python.
- [ruff][ruff-link]: Python linter and formatter.
- [uv][uv-link]: Python package and project manager.

## License

Licensed under the [MIT License][license]\
![GitHub License][license-shield]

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
[contributing]: ./CONTRIBUTING.md
[design]: ./docs/DESIGN.md
[history]: ./HISTORY.md
[license]: ./LICENSE

<!-- External -->

[claude-code-link]: https://claude.com/claude-code
[codecov-link]: https://about.codecov.io/
[cspell-link]: https://cspell.org
[dependabot-link]: https://github.com/dependabot
[docker-link]: https://www.docker.com/
[editorconfig-checker-link]: https://github.com/editorconfig-checker/editorconfig-checker
[github-actions-link]: https://github.com/actions
[immich-link]: https://immich.app
[markdownlint-link]: https://github.com/DavidAnson/markdownlint-cli2
[nbgv-link]: https://github.com/dotnet/Nerdbank.GitVersioning
[paths-filter-link]: https://github.com/dorny/paths-filter
[pre-commit-link]: https://pre-commit.com/
[pyright-link]: https://github.com/microsoft/pyright
[ruff-link]: https://docs.astral.sh/ruff/
[uv-link]: https://docs.astral.sh/uv/
