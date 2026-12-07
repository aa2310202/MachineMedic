## Summary

<!-- What does this change and why? -->

## Checklist

- [ ] Firmware compiles (`arduino-cli compile --fqbn arduino:mbed_nano:nano33ble firmware/MachineMedic`)
- [ ] Host tests pass (`firmware/tests/run_tests.sh` or `.bat`)
- [ ] Tools and desktop tests pass (`python tools/test_mmproto.py`, `python -I desktop/tests/run_all.py`)
      if the desktop app, tools or protocol changed
- [ ] `docs/protocol.md` updated and the golden frames regenerated (`firmware/tests/comms_golden/README.md`)
      if the wire protocol, a payload or a setting changed (firmware + dashboard + tools together)
- [ ] Docs / wiring updated if pins or hardware changed (`BoardConfig.h` is the source of truth)
- [ ] Tested on hardware (describe below) or explain why not

## Testing notes
