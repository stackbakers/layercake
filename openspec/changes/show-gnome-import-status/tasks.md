# Tasks

Implementation prerequisites: `automate-media-imports`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Extension and service client

- [ ] 1.1 Create the GJS ES-module extension and GNOME-50-only metadata; verify it loads in the supported Ubuntu Wayland session.
- [ ] 1.2 Implement the exact service proxy contract and service-owner watching; verify missing service and unsupported protocol versions show explicit unavailable states.
- [ ] 1.3 Implement full-snapshot refresh and ordered signal updates; verify service restart and out-of-order events do not retain stale success.
- [ ] 1.4 Document separate service/extension installation and package the extension zip; verify user install and removal without enabling it automatically.

## 2. Status and controls

- [ ] 2.1 Implement source/target, phase, file/byte counters and issue presentation; verify transferred bytes never imply completed verification.
- [ ] 2.2 Implement indeterminate verification, partial coverage and independent removal status; verify unknown files, pending receipts and busy-unmount snapshots render correctly.
- [ ] 2.3 Implement service-only start/cancel/resume/eject actions with permission reasons; verify no shell commands or media filesystem operations exist in the extension.
- [ ] 2.4 Add plain-text handling, accessible labels and German/English strings; verify markup-like filenames and long errors remain safe and readable.
- [ ] 2.5 Document displayed states and available actions; verify wording against the daemon outcomes.

## 3. Lifecycle and desktop acceptance

- [ ] 3.1 Dispose of every timer, signal, proxy and widget on disable; verify repeated enable/disable creates no duplicate objects and does not stop imports.
- [ ] 3.2 Throttle routine redraws while preserving immediate errors; verify a high-rate progress fixture keeps the shell responsive.
- [ ] 3.3 Run GNOME 50 Wayland acceptance through all phases, cancellations, daemon restarts and unknown-file cases; record actual host results and retain only tested shell-version declarations.
