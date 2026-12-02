# Internal schedule control

On a supported Circle or Circle+, open the Plugwise device page and look under
**Configuration** for **Enable internal schedule** and **Disable internal
schedule**. Each button acts on the schedule already stored in that device.
Enabling can switch the relay immediately or at a later scheduled time. These
buttons cannot program a schedule. The current schedule status is unavailable.
The timestamp shown for a button is its last press time.

The library decides which devices support the actions. A confirmed disable is
a successful result even though the library returns `False`. Home Assistant
reports command failures through its normal button error handling. The
existing relay switch displays the latest observed relay state. When the
library obtains a fresh relay observation after a command, the integration
publishes it to the existing coordinator without a second USB query.

English and Dutch labels are provided. Home Assistant falls back to English
for other languages. See the [underlying library validation](https://github.com/blb4github/python-plugwise-usb/pull/1).
The integrated hardware retest on 2 December 2026 used Home Assistant OS
(amd64), Core 2026.11.3, integration 0.59.4 at
`fe5e6fbf2f94be5758a26a82fec0dbe135aff700` and library commit
`07e3cf3d8c38a798e6d71eac3e5c8b5053aaa020`. Across a Circle and a Circle+,
all 18 actions were confirmed on the first attempt, with 17 fresh relay
readbacks captured. Both devices ended with a confirmed disable.
The available restart log contained no schedule traffic and showed
24 loaded nodes. The trace starts after Core startup had already begun.
Subsequent regular traffic confirmed reachability of
all 19 active devices. Loaded and reachable are distinct observations.

No timeout occurred in the hardware retest. The library regression test
covers the retry race seen before the per-node serialization fix. The
wire log showed correct order without independent per-call timestamps
for all HA actions. See the [complete physical validation and limits](https://github.com/blb4github/python-plugwise-usb/blob/feature/internal-schedule-control/docs/internal-schedule-control.md#physical-validation).

## Temporary dependency for development

The integration manifest retains its released PyPI dependency. When the
installed library has no `SCHEDULE_CONTROL` capability, the schedule buttons
are absent and the existing buttons continue to work.

Use the physically validated library revision
`07e3cf3d8c38a798e6d71eac3e5c8b5053aaa020` for development or automated
testing. This revision includes the per-node serialization fix.

In a disposable Python 3.14 environment, install the repository test
requirements and use the exact library commit. The tests expect a Core-style
component path, matching `scripts/ci-core-testing.sh`. With the PyPI test
harness, expose the checkout's component under that path in the disposable
environment only.

```sh
uv venv --python 3.14 --seed .venv
. .venv/bin/activate
uv pip install -r requirements_test.txt
uv pip install --reinstall --no-deps \
  'plugwise-usb @ git+https://github.com/blb4github/python-plugwise-usb.git@07e3cf3d8c38a798e6d71eac3e5c8b5053aaa020'
ha_components=$(python -c 'from pathlib import Path; import homeassistant; print(Path(homeassistant.__file__).parent / "components")')
ln -s "$PWD/custom_components/plugwise_usb" "$ha_components/plugwise_usb"
python -c 'import plugwise_usb, pytest; raise SystemExit(pytest.main(["--import-mode=importlib", "--no-cov", "tests"]))'
```

With a Core development checkout, use the standard Core test harness and
install the same pinned revision after any test setup step that installs
the released manifest dependency. Before submitting the upstream HA PR,
replace `plugwise-usb==0.47.9` in
[`manifest.json`](../custom_components/plugwise_usb/manifest.json) with an
exact pin to the first published PyPI version containing the reviewed API.
Run the integration tests and a clean HA install with that release. Remove
the fork-specific development and temporary installation instructions from
the upstream change once a published dependency is available. Home Assistant
[documents direct requirements for development](https://contributors.home-assistant.io/core/integrations/manifest/#requirements).

## Install temporarily on a HACS-managed system

1. On a Home Assistant version supported by the integration, make a backup and note the currently installed HACS version
   and its `plugwise-usb` requirement. Keep the existing config entry, device
   registry and entity registry. During the test, do not use **Update** or
   **Redownload** for this HACS repository. Pause any automation that installs
   its updates. HACS can otherwise replace the files under
   `custom_components/plugwise_usb`.
2. From a terminal with `git` and `jq` and access to the HA configuration
   directory, stage and verify a local copy. The example uses `/config`.
   The manifest override is confined to that copy. The ZIP URL pins the
   source while avoiding a Git executable dependency inside Home Assistant.

   ```sh
   plugwise_config=/config
   plugwise_stage=$(mktemp -d)
   plugwise_backup=$(mktemp -d "$plugwise_config/plugwise-usb-schedule-backup.XXXXXX")
   plugwise_active="$plugwise_config/custom_components/plugwise_usb"
   plugwise_requirement='plugwise-usb @ https://github.com/blb4github/python-plugwise-usb/archive/07e3cf3d8c38a798e6d71eac3e5c8b5053aaa020.zip'

   git clone --depth 1 --branch feature/internal-schedule-control \
     https://github.com/blb4github/plugwise_usb-beta.git "$plugwise_stage/repo" &&
   jq --arg requirement "$plugwise_requirement" \
     '.requirements |= map(if startswith("plugwise-usb==") then $requirement else . end)' \
     "$plugwise_stage/repo/custom_components/plugwise_usb/manifest.json" \
     > "$plugwise_stage/manifest.json" &&
   jq -e --arg requirement "$plugwise_requirement" \
     '.requirements | index($requirement) != null' "$plugwise_stage/manifest.json" &&
   cp -a "$plugwise_stage/repo/custom_components/plugwise_usb" "$plugwise_backup/test" &&
   cp "$plugwise_stage/manifest.json" "$plugwise_backup/test/manifest.json" &&
   printf 'Save this backup directory for rollback: %s\n' "$plugwise_backup"
   ```

3. After successful staging, stop Home Assistant Core. Move the original
   integration outside `custom_components`, then activate the staged copy
   and start Core again. These commands apply to Home Assistant OS. For
   Container or Core use the equivalent stop and start commands for the
   instance. Keep the already configured USB device attached to HA and
   close any standalone USB test program.

   ```sh
   ha core stop &&
   mv "$plugwise_active" "$plugwise_backup/original" &&
   mv "$plugwise_backup/test" "$plugwise_active" &&
   ha core start
   ```

   On startup, HA installs the pinned dependency from the staged manifest.
   Check its log for dependency installation and integration start before
   proceeding. If HA cannot fetch or build the pinned source, use the
   rollback procedure below.

## Physical test

1. Confirm normal setup, the existing relay and energy entities, and the same
   device and entity IDs for existing entities. Verify that both new buttons
   are enabled by default under **Configuration** for a supported Circle.
   Check that a device without the capability has neither button.
2. Select a non-critical Circle with a known stored schedule and a load such
   as a test lamp. Record the initial relay reading. Press **Disable internal
   schedule**, then **Enable internal schedule**. Compare HA's relay switch
   with the test load after each action and through a known scheduled
   transition, if possible. Finish with **Disable internal schedule**.
3. Review the HA log. During the test, debug logging for `plugwise_usb`
   can show request `0040` and ACK `00E4` or `00E5`. For an unavailable
   non-critical node, verify the buttons show unavailable when HA detects
   the loss. Any reported command failure should remain visible. Redact
   local identifiers before sharing logs.
4. Restart HA and verify the devices and entities return. Observe the USB
   log for initiation and discovery and verify that no schedule request
   `0040` is sent during startup. This check covers HA behavior. To
   check a Circle's own schedule persistence, observe the load at a
   known scheduled transition after a separate device restart.
5. Where safe, repeat on a Circle+. Skip this step if the coordinator's
   relay controls critical equipment.

## Roll back to HACS

Restore the saved integration directory. The tested fork and the released
wheel both identify themselves as `0.47.9`, so restoring a version pin
alone can leave the fork installed. Use a one-start direct reference to the
original PyPI wheel to restore the dependency, then restore the original
manifest. For another original library version, use the wheel URL and
SHA-256 published for that exact version on PyPI.

The commands below assume the original manifest pinned `plugwise-usb==0.47.9`.
If using a new shell, first restore the `plugwise_config`, `plugwise_active`
and `plugwise_backup` variables from the installation steps.

```sh
plugwise_release='plugwise-usb @ https://files.pythonhosted.org/packages/80/3e/4ed917be19110cddc80f610e177031c3752a746e0fd41ef4b0b0f942a948/plugwise_usb-0.47.9-py3-none-any.whl#sha256=5fd30b38d16f898bed2b0ed597085be7be4e0bf16a8c21607a784a844fca4f03'

jq -e '.requirements | index("plugwise-usb==0.47.9") != null' \
  "$plugwise_backup/original/manifest.json" &&
jq --arg requirement "$plugwise_release" \
  '.requirements |= map(if . == "plugwise-usb==0.47.9" then $requirement else . end)' \
  "$plugwise_backup/original/manifest.json" > "$plugwise_backup/rollback-manifest.json" &&
ha core stop &&
if [ -d "$plugwise_active" ]; then
  mv "$plugwise_active" "$plugwise_backup/test-finished"
fi &&
mv "$plugwise_backup/original" "$plugwise_active" &&
cp -a "$plugwise_active/manifest.json" "$plugwise_backup/original-manifest.json" &&
cp "$plugwise_backup/rollback-manifest.json" "$plugwise_active/manifest.json" &&
ha core start
```

Wait for HA to install the wheel and load Plugwise. Verify the original
entities are present. Restore the original manifest and restart Core again.

```sh
ha core stop &&
cp -a "$plugwise_backup/original-manifest.json" "$plugwise_active/manifest.json" &&
ha core start
```

Resume HACS updates after checking the original integration. HA can retain
registry entries for the two test buttons. Leave the existing entity and
device registry entries in place so automations retain their references.

## Return to an official HACS release

Once the upstream HA integration is released with the official PyPI
dependency, restore the original HACS component and library as described
above. Then use HACS to install the official integration release and
restart Core. Keep the existing config entry and registries. Verify the
official manifest dependency, existing entity IDs, and both configuration
buttons on a supported device before removing the rollback backup.
