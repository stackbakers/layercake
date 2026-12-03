# Acceptance record

| Check | Result |
| --- | --- |
| Generate, build and enter the shell in a fresh project | Debian and Alpine with Compose 5.0.0 and 5.7.1. |
| Host integration | Test SSH agent, local X11 with Xvfb, reattachment and alternative `/bin/sh`. |
| Clipboard | Send text from tmux copy mode to a compatible terminal via OSC 52. Paste into the active pane using the terminal's paste function. Check the same steps in an SSH session without X11. |
| X11 over SSH | Open two SSH sessions with different loopback displays using Linux host networking. Start X11 clients on each display with `make shell` or a new tmux pane. VS Code entry over SSH does not use SSH X11 cookies. The automated test uses synthetic displays and cookies. |
| Persistence | Edited tmux configuration preserved after container recreation. |
| Editor entry | Dev Containers CLI starts a fresh project and reaches the same Compose service as `dev` in `/workspace` with home `/home/dev`. |
| Tools | Cached build retains npm test package 1.0.0, rebuild adopts 2.0.0. Additional Dockerfile context and personal stage with ten vcsh sources verified. |
| OpenSpec and VM | Adapters checked without an agent preset and with four selected IDs. OpenSpec 2.1.0, VM preview in the dev service. |
| Agent startup | Debian and Alpine. Codex 0.170.0 and Claude Code 2.1.327 reached their welcome screens, OpenCode 2.3.2 the input field, and DSH 0.2.2-rc.1 the web interface on container loopback. |
| Template update | Migrated the v1 layout including custom packages, mounts, skills and local secrets. In a separate fixture, locally integrated an update from `v1.0.3` to `v1.1.0` (source commit `3e84944`, project commit `fba63ad`). Verified Compose. Apply the image changes with `make rebuild` and `make up`. |
| Automated checks | 68 tests, including four additional opt-in toolchain Docker tests skipped. OpenSpec validation with `--strict`. |

Before the transition to OSC 52, the operator confirmed copy/paste through the X11 PRIMARY and CLIPBOARD selections using the tmux configuration then in place, SSH and VS Code on the Linux desktop in the `.local/desktop-acceptance` project.

The final Debian and Alpine container checks verified that the image default loaded, the configured shell worked and the mouse bindings were present. An existing `~/.tmux.conf` remained byte-for-byte identical. The system loaded an existing configuration from `XDG_CONFIG_HOME` without a file in the home directory masking it.
