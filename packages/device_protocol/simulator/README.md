# Fingerprint Device Simulator

Simulates fingerprint enrollment and verification without physical hardware.
Enrollment records are stored in memory and lost when the instance is discarded.

## Usage

```python
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice

device = MockFingerprintDevice(device_id="demo-device")
device.enroll(user_id="demo-user")

assert device.verify("demo-user", scan_success=True) is True
assert device.verify("demo-user", scan_success=False) is False
assert device.verify("unknown-user", scan_success=True) is False
```

## Tests

Run from the repository root:

```powershell
python -m pytest tests/unit/test_mock_device.py -v
```

## Limitations

- No real fingerprints are collected or matched.
- Scan results are supplied by the caller for simulation.
- A successful result alone must not grant session or vault access.
- Finger slots, digital signatures and challenge-response were added by later tasks.
- A future hardware adapter will obtain scan results from the device instead of the caller.
