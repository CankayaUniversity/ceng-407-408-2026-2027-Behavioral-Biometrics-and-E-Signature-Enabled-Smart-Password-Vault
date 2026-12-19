# Desktop release checklist

[Master Plan](master-plan.md) · [MVP scope](mvp-scope.md) · [Architecture](architecture.md)

Checked entries describe the local #138 candidate in the [results](results/device-protocol-attacks.md).
Record the commit, platform, reviewer, date and exceptions for the integrated release separately.

## Candidate evidence

- [x] DEV-14 — Verify forged success, unsigned input, wrong key, device, purpose, expiry, failed scans, duplicates and stale attempts for the applicable flows.
- [x] DEV-15 — Confirm device loss blocks reads, reconnection requires fresh login, and unknown outcomes do not automatically resubmit proofs.
- [x] DEV-16 — Record [simulator limits](device-protocol-limitations.md), storage behavior and deployment assumptions.
- [x] DEV-17 — Compare the [attack table](results/device-protocol-attacks.md) with the focused tests, including positive controls.
- [x] DEV-18 — Record the [hardware roadmap](hardware-roadmap.md) and leave the box PIN decision open.
- [x] DEV-19 — Document the [synthetic demo](demo-script.md#device-demonstration--dev-19) and verify the service-level continuity test.

## Integrated release gates

- [ ] Record the candidate SHA from updated main and rerun the result commands. Include BE-19 findings and investigate any changed error code or state.
- [ ] Run the complete Python and desktop CI checks. Record platform skips, including Windows ACL coverage on a Windows runner if that platform is claimed.
- [ ] Run `bash scripts/demo-rehearsal.sh` on macOS. Require two consecutive clean Electron walks in the [log](results/demo-rehearsal.md) for the candidate. Do not reuse an older pass.
- [ ] Have an independent reviewer repeat failure, disconnect and recovery cases. Verify autofill refusal while restricted and explicit master-password unlock after recovery.
- [ ] Review [SEC-08](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md) and record dispositions for residual findings. Check artifacts for credentials, device keys, raw samples and full proofs.
- [ ] Record reviewer approval and outstanding release blockers. Keep hardware and box PIN decisions outside the desktop acceptance claim.
