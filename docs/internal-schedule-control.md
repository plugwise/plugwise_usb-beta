# Internal schedule control

An administrator can run **Plugwise USB Beta: Disable internal schedule** under **Developer tools → Actions**. Select one or more Plugwise devices. Set **Disable schedule** to on to stop a stored Plugwise Source schedule, or set it to off to re-enable it. Choose the setting explicitly before running the action.
The action processes selected devices one at a time and preserves their schedules. Re-enabling a schedule can switch the relay immediately or at a later scheduled time.

For example, to disable the existing schedule for two selected devices:

```yaml
action: plugwise_usb.set_internal_schedule
data:
  device_id:
    - first_device_id
    - second_device_id
  disabled: true
```

In YAML, `disabled` is required. Set it to `false` to re-enable the schedule.

The library checks device support and validates the node acknowledgement.
A successful response, when requested, lists the confirmed device names (or ZigBee Mac when no mname is available). If any device fails, Home Assistant reports those devices and how many succeeded.
A command acknowledgement confirms the operation. The current schedule status cannot be read. The integration publishes a fresh relay observation when the library obtains one, without sending a second USB query.

English and Dutch labels are provided. Home Assistant falls back to English for other languages. See the [underlying library validation](https://github.com/plugwise/python-plugwise-usb/pull/517).
The 2 December 2026 hardware retest used the earlier button implementation on Home Assistant OS (amd64), Core 2026.11.3, integration 0.59.4 at `fe5e6fbf2f94be5758a26a82fec0dbe135aff700` and library commit `07e3cf3d8c38a798e6d71eac3e5c8b5053aaa020`. Across a Circle and a Circle+, all 18 actions were confirmed on the first attempt, with 17 fresh relay readbacks captured. Both devices ended with a confirmed disable.
The available restart log contained no schedule traffic and showed 24 loaded nodes. The trace starts after Core startup had already begun.
Subsequent regular traffic confirmed reachability of all 19 active devices. Loaded and reachable are distinct observations.

No timeout occurred in the hardware retest. The library regression test covers the retry race seen before the per-node serialization fix.
The wire log showed correct order without independent per-call timestamps for all HA actions. See the [complete physical validation and limits](https://github.com/blb4github/python-plugwise-usb/blob/feature/internal-schedule-control/docs/internal-schedule-control.md#physical-validation).

## Test with the released dependency

The [integration manifest](../custom_components/plugwise_usb/manifest.json) pins `plugwise-usb==0.48.0` from PyPI. Use this same release for local tests.
The tests expect a Core-style component path, matching `scripts/ci-core-testing.sh`. With the PyPI test harness, expose the checkout's component under that path in the disposable environment only.

```sh
uv venv --python 3.14 --seed .venv
. .venv/bin/activate
uv pip install -r requirements_test.txt 'plugwise-usb==0.48.0'
ha_components=$(python -c 'from pathlib import Path; import homeassistant; print(Path(homeassistant.__file__).parent / "components")')
ln -s "$PWD/custom_components/plugwise_usb" "$ha_components/plugwise_usb"
python -c 'import plugwise_usb, pytest; raise SystemExit(pytest.main(["--import-mode=importlib", "--no-cov", "tests"]))'
```

## Install temporarily on a HACS-managed system

1. On a Home Assistant version supported by the integration, make a backup and note the currently installed HACS version
   and its `plugwise-usb` requirement. Keep the existing config entry, device
   registry and entity registry. During the test, do not use **Update** or
   **Redownload** for this HACS repository. Pause any automation that installs
   its updates. HACS can otherwise replace the files under
   `custom_components/plugwise_usb`.
2. From a terminal with `git` and `jq` and access to the HA configuration
   directory, stage and verify a local copy. The example uses `/config`.
   The staged manifest installs the released PyPI dependency.

   ```sh
   plugwise_config=/config
   plugwise_stage=$(mktemp -d)
   plugwise_backup=$(mktemp -d "$plugwise_config/plugwise-usb-schedule-backup.XXXXXX")
   plugwise_active="$plugwise_config/custom_components/plugwise_usb"

   git clone --depth 1 --branch feature/internal-schedule-control \
     https://github.com/blb4github/plugwise_usb-beta.git "$plugwise_stage/repo" &&
   jq -e '.requirements | index("plugwise-usb==0.48.0") != null' \
     "$plugwise_stage/repo/custom_components/plugwise_usb/manifest.json" &&
   cp -a "$plugwise_stage/repo/custom_components/plugwise_usb" "$plugwise_backup/test" &&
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
   proceeding. If HA cannot install the release, use the rollback procedure below.

## Physical test

1. Confirm normal setup, the existing relay and energy entities, and the same
   device and entity IDs for existing entities. Find **Disable internal schedule**
   in **Developer tools → Actions** and verify its device selection.
2. Select a non-critical Circle with a known stored schedule and a load such
   as a test lamp. Record the initial relay reading. Run the action with
   **Disable schedule** on, then off. Compare HA's relay switch with the test
   load after each call and through a known scheduled transition, if possible.
   Finish with **Disable schedule** on.
3. Review the HA log. During the test, debug logging for `plugwise_usb`
   can show request `0040` and ACK `00E4` or `00E5`. For an unavailable
   non-critical node, verify the action reports a failure. Repeat with
   multiple selected devices and verify that reachable devices still receive
   the command if one fails. Redact local identifiers before sharing logs.
4. Restart HA and verify the devices and entities return. Observe the USB
   log for initiation and discovery and verify that no schedule request
   `0040` is sent during startup. This check covers HA behavior. To
   check a Circle's own schedule persistence, observe the load at a
   known scheduled transition after a separate device restart.
5. Where safe, repeat on a Circle+. Skip this step if the coordinator's
   relay controls critical equipment.

## Roll back to HACS

Restore the saved integration directory with Core stopped, then start Core
and verify the original entities. Home Assistant will use the dependency
from the restored manifest.

If the earlier Git-based test library identifying itself as `0.47.9` is
still installed, a matching version pin can leave that build installed.
Use a one-start direct reference to the original PyPI wheel in that case.
For another original library version, use the wheel URL and SHA-256
published for that exact version on PyPI.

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

Resume HACS updates after checking the original integration. Leave the
existing entity and device registry entries in place so automations retain
their references.

## Return to an official HACS release

Once the upstream HA integration is released with the official PyPI dependency, restore the original HACS component and library as described above.
Then use HACS to install the official integration release and restart Core. Keep the existing config entry and registries. Verify the official manifest dependency and existing entity IDs.
In **Developer tools → Actions**, verify that `plugwise_usb.set_internal_schedule` lets you select a supported device and set **Disable schedule** (`disabled`) on or off.
Keep the rollback backup until these checks pass.
