# WezTerm desktop snapshots

This repository keeps reviewed sets of [upstream WezTerm](https://wezterm.org/)
packages available at versioned GitHub release URLs. The original bytes are
preserved, including the macOS app signature and Arch package signature. The
repositories that consume snapshots can advance or roll back their pins
independently of the upstream nightly release.

Each `snapshot-YYYYMMDD` release records the version, checksum, and original
publisher URL for every target in `snapshot.lock`. `SHA256SUMS` verifies the
package files. One release can contain different WezTerm builds because the
publisher builds each platform independently.

Keep published tags and files in place. When a set changes, use a new tag
such as `snapshot-YYYYMMDD` or `snapshot-YYYYMMDD-2`. A scheduled workflow
captures and publishes a fresh snapshot monthly (05:17 UTC on the 23rd, with an idempotent retry on the 26th);
it skips a month that already has a published snapshot (verifying that
release before reporting success), skips an upstream set identical to the
base, and fails without publishing when capture or pre-publish verification
fails. A post-publish verification failure alarms instead: the release is
already immutable, so it must not be adopted until inspected. Publication never changes a consumer's pin: adoption
stays a maintainer decision, repinning as described below.
Keep GitHub's [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)
enabled so existing snapshot URLs retain the same files.

## Capture a new set

1. Open **Actions → Capture WezTerm snapshot → Run workflow**. Enter an
   unused tag and leave `base_tag` empty to use the latest published snapshot.
   `base_tag` can also name a specific earlier release. Leaving `tag` empty
   runs the monthly plan for today, including its same-month and unchanged
   skips.
2. The workflow fetches the current official nightlies for the targets in the
   base manifest and verifies the publisher's checksums. Required targets a
   base predates (currently the Windows portable ZIP, `windows-x86_64`) are
   seeded into the capture, so the first snapshot after a target is added
   differs from its base and is never skipped as unchanged; later captures
   carry it from the manifest like every other target. It checks the
   package versions and carries forward the Arch package and its signature
   because Arch publishes its own build. The result is a draft release. Turn
   off `create_draft` for a verification run that leaves GitHub releases alone,
   or turn on `publish` to publish the verified draft in the same run, as the
   scheduled monthly run does.
3. After the workflow succeeds and confirms the uploaded asset inventory and
   digests, review the embedded versions and test the candidates you will use.
   For a draft, confirm it targets the commit shown in the workflow summary,
   then publish it to make its URLs available to Shdeps. Consumers stay on
   their existing release until you repin.

The same workflow can be started from a shell:

```sh
gh workflow run snapshot.yml --repo cgraf78/wezterm-builds -f tag=snapshot-YYYYMMDD
```

After reviewing the draft, publish it from the Releases page or with:

```sh
gh release edit snapshot-YYYYMMDD --repo cgraf78/wezterm-builds --draft=false
```

If the publisher removes an asset or rotates it during capture, the workflow
stops before creating a draft. Rerun after the assets are available and the
split packages agree on a version.
If GitHub interrupts the upload, a partial draft may remain. Inspect or
discard that draft before retrying the same tag. The workflow refuses to
overwrite an existing draft, release, or tag. A leftover draft from the
current month also blocks the scheduled monthly run, visibly, until it is
published or discarded.

## Move or roll back the dotfiles pin

Download `snapshot.lock` from the selected release and render the shared
WezTerm lock with its release URLs. Run these commands from this repository.

```sh
tag=snapshot-YYYYMMDD
stage=$(mktemp -d)
gh release download "$tag" --repo cgraf78/wezterm-builds --pattern snapshot.lock --dir "$stage"
python3 scripts/snapshot.py lock --manifest "$stage/snapshot.lock" --tag "$tag" > "$stage/wezterm-build.lock"
```

Replace `.github/actions/shell-ci-prereqs/wezterm-build.lock` in
`cgraf78/actions` with the generated file. Review the change and use the shared
consumer sync to update dotfiles and Termnav together. Shdeps uses the
synchronized local lock on the next `dot update`. [Shared pin procedure](https://github.com/cgraf78/actions/blob/main/docs/workflow-api.md#updating-the-managed-wezterm-build)

To roll back between published snapshots, render the lock for the earlier
release and follow the same consumer sync. The older packages must still be
compatible with the system. On Linux the installed check verifies the native
package versions, CLI build, and GUI executable. An explicit reinstall
verifies the archive checksum even when its version is already installed.

## Supporting script

`scripts/snapshot.py` is the workflow's capture and lock generation tool. It
requires Python 3.11 or newer, `gh`, `curl`, `dpkg-deb`, and `rpm` for a full
capture. On Linux, download the base release's `snapshot.lock`, then run:

```sh
mkdir -p dist
python3 scripts/snapshot.py capture \
  --base-manifest snapshot.lock \
  --base-tag snapshot-YYYYMMDD \
  --tag snapshot-YYYYMMDD-2 \
  --output dist/snapshot-YYYYMMDD-2
```

Use `python3 scripts/snapshot.py lock --manifest snapshot.lock --tag TAG` to
render only the consumer lock. Run the script's tests with
`python3 -m unittest discover -s tests`.

## Seed the archive or refresh the Arch base

The initial set uses [`snapshots/20261121.lock`](snapshots/20261121.lock).
Before creating its draft, download the original package files, verify them
against the manifest, and include the manifest as `snapshot.lock` with a
`SHA256SUMS` file for those bytes. Include the upstream license files listed
below. After upload, confirm the draft's tag target and compare every asset's
GitHub digest with the staged bytes before publication.
Verify the seed's Arch package signature with the official Arch keyring,
using the same command as for a later replacement.

Arch builds are published by Arch, so future nightly captures carry the
existing package and signature. To advance Arch, stage a candidate locally,
replace the old pair with the new packages from Arch, and verify the new
signature using `pacman-key --verify SIGNATURE PACKAGE` on an updated Arch
host with its official keyring. Update the two manifest rows and checksums,
then publish the refresh under a tag that advances past the latest published
snapshot (a same-date `-N` revision or a newer date), as a non-prerelease
immutable release. Only then does it become the next monthly base; a
backdated, draft, prerelease, or non-immutable refresh is ignored or blocks
the monthly run, and monthly captures keep carrying the old Arch pair.
Shdeps continues to verify the exact bytes and passes the detached
signature to pacman.

## Upstream notices

WezTerm is distributed under the [MIT license](LICENSE.md). Bundled font
notices are in [licenses/](licenses/). See upstream [WezTerm releases](https://github.com/wezterm/wezterm/releases)
and the [Arch package](https://archlinux.org/packages/extra/x86_64/wezterm/)
for their respective sources.
