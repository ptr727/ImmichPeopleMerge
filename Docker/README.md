# ImmichPeopleMerge

Container image for ImmichPeopleMerge, a self-hosted web app that finds and merges similar people in Immich.

## Image Tags

- **`latest`** - the current stable release, built from `main`.
- **`develop`** - the current prerelease, built from `develop`.
- Immutable version tags (NBGV SemVer2): `X.Y.Z` for stable releases, `X.Y.Z-g<sha>` for develop prereleases.

## Platforms

The `latest` and `X.Y.Z` images are built for amd64 and arm64.
The `develop` and `X.Y.Z-g<sha>` images are amd64 only.

## Usage

The tool has no login of its own, so run it only on a trusted network, behind a reverse proxy that does its own authentication.

It runs beside Immich, in Immich's own compose project, and needs three things from it.

- A read-only Postgres role with `SELECT` on `face_search`, `asset_face`, `person`, `asset`, `asset_edit`, and `system_metadata`.
- An Immich API key with `user.read`, `person.read`, `face.read`, `asset.read`, `asset.view`, and `person.merge`, plus `face.update` to assign loose faces and `asset.download` to zoom to full size.
- `./config` and `./cache` directories owned by uid 1000, since the container runs as uid 1000 on a read-only root filesystem.

Save the example [`compose.yml`][compose-link] as `immich-people-merge.yml` in the directory holding Immich's `docker-compose.yml`.
A file named `compose.yml` there would replace Immich's own file for every plain `docker compose` command.
Write the key and the database URL to the secret files it names, and start both together.

```shell
docker compose -f docker-compose.yml -f immich-people-merge.yml up -d
```

The tool starts in dry run, so merges only simulate until you set `"dry_run": false` in `config/settings.json`.
The [Setup section of the README][setup-link] gives every step, including the SQL for the role and what each permission is for.

## Links

- Source, issues, and CI/CD: [GitHub][immichpeoplemerge-link]
- Versioned releases: [GitHub Releases][releases-link]
- License: [MIT][license-link]

<!-- External -->

[compose-link]: https://github.com/ptr727/ImmichPeopleMerge/blob/main/Docker/compose.yml
[immichpeoplemerge-link]: https://github.com/ptr727/ImmichPeopleMerge
[license-link]: https://github.com/ptr727/ImmichPeopleMerge/blob/main/LICENSE
[releases-link]: https://github.com/ptr727/ImmichPeopleMerge/releases
[setup-link]: https://github.com/ptr727/ImmichPeopleMerge#setup
