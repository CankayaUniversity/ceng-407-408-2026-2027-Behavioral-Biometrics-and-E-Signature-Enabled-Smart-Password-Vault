# Master Plan · desktop release references

This page maps the device deliverables in the [Wiki Project Plan](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/wiki/Project-Plan)
to repository evidence for [issue #138](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/issues/138).
The Wiki carries the schedule. This index tracks the desktop scope and acceptance evidence.

| Work item | Implementation or decision | Verification |
| --- | --- | --- |
| DEV-14 | [Signed response contract](../contracts/device_protocol.md) | [Login and recovery rejection matrix](results/device-protocol-attacks.md#proof-rejection-matrix) |
| DEV-15 | [Desktop session handling](../apps/desktop/services/desktop_session.py) | [Disconnect and retry tests](../tests/integration/test_device_acceptance.py) and [worker loss](../apps/desktop/ui/app-ui-kit/tests/device-disconnect.test.cjs) |
| DEV-16 | [Simulator trust limits](device-protocol-limitations.md) | [Cross-module review](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md) |
| DEV-17 | [Attack results and reproduction](results/device-protocol-attacks.md) | Compare the collected test IDs and HTTP results on the release candidate. |
| DEV-18 | [Hardware roadmap and open box PIN decision](hardware-roadmap.md) | Physical assurance remains post-MVP. |
| DEV-19 | [Simulator demonstration](demo-script.md#device-demonstration--dev-19) | [Service continuity](../tests/integration/test_desktop_demo.py) and [APP-07 rehearsal log](results/demo-rehearsal.md) |

Use the [MVP scope](mvp-scope.md) and [architecture](architecture.md) for the
report. Apply the [release checklist](release-checklist.md) to the integrated revision.
