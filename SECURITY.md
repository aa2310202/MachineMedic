# Security policy

MachineMedic is a hobby-grade measuring instrument. It is **not a safety device** and must not be the only
protection of a machine or a person (see *Safety* in the [README](README.md)).

## Supported versions

Only the latest release receives fixes.

## What counts as a security problem

* The firmware's Bluetooth LE and USB interfaces: both accept commands without pairing or authentication, by
  design, so anyone in radio range can read measurements and change settings. Do not use the device where that
  matters. A way to crash the device, corrupt its stored settings or run code through a crafted command or frame
  is a vulnerability.
* The desktop app and the Python tools: a crafted frame, recording or settings file that makes them run code,
  write outside the folder you chose, or leak data.

## Reporting

Please do not open a public issue for a vulnerability. Use **Security ▸ Report a vulnerability** on the
[repository's GitHub page](https://github.com/aa2310202/MachineMedic/security) (private vulnerability reporting). Include the firmware or app version, the steps to
reproduce it and what you expected. You will get an answer as soon as the maintainers can look at it; this is a
volunteer project without a guaranteed response time.

Ordinary bugs, wrong diagnoses and documentation errors belong in the normal
[issue tracker](https://github.com/aa2310202/MachineMedic/issues).
