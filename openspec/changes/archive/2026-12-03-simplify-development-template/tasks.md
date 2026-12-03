# Tasks

## 1. Project structure and base images

- [x] 1.1 Switch the generator to project-owned Compose and Dockerfile configuration and shared template files. Generate Debian and Alpine projects in separate empty directories and validate Compose.
- [x] 1.2 Install base tools including Git, sudo, tmux, SSH and OpenSpec. Start both variants with the project user and check the tools as that user.
- [x] 1.3 Remove the component manager, preinstalled agents and obsolete default configuration from the output. Test generation without neighboring repositories and explain the two central files in the quickstart.

## 2. Sessions and host integration

- [x] 2.1 Introduce a small Makefile and host preparation for the user, socket paths and local secrets. Check headless startup, ignored local files and clear errors for unavailable integrations explicitly requested.
- [x] 2.2 Implement a persistent home, default tmux target, direct shell entry and initialization of missing defaults. Reconnect with an alternative shell and verify a modified file persists after container recreation.
- [x] 2.3 Connect the SSH socket, local X11 and Xauthority. Document tmux copy via OSC 52 and paste through the terminal.
- [x] 2.4 Point the VS Code adapter at the same service. Check the service, workspace, UID and home against terminal entry.

## 3. Extensions and skills

- [x] 3.1 Supply build and rebuild targets with separate cache behavior. Use an updatable package source to demonstrate that a rebuild fetches the new version and normal startup still works offline.
- [x] 3.2 Supply examples for agents, project runtimes, OS packages, user tools and an additional Dockerfile with a dotfile hook. Check an independent example and the personal vcsh extension in a disposable project.
- [x] 3.3 Document and test OpenSpec setup and updates for configured agent IDs. Check empty selection and all five agreed workflows for the selected supported agents.
- [x] 3.4 Adopt provision-vm with its history and prerequisites. Check ancestry with Git and perform a VM dry run in the generated container. Document how to obtain commit and delegate-change separately, including Telegram.

## 4. Derived project updates

- [x] 4.1 Extend template-update to consider the latest stable release from the project source. Test release selection with a prerelease, a new major version and an already current project.
- [x] 4.2 Implement the transition from the previous layout in a derived fixture. Check custom packages, mounts, skills, dotfiles and local secrets. On conflicts preserve the starting branch and identify the affected file.
- [x] 4.3 Test a successful update between two new releases using the documented skill workflow. Report the source release, verified project commit and required restart steps.

## 5. Integration and operator acceptance

- [x] 5.1 Check fresh Debian and Alpine projects through terminal startup with Compose 5.0.0 and the regular test version. Record variants, agent versions and results.
- [x] 5.2 Verify the SSH agent, tmux reattachment and VS Code against the same workspace on a Linux desktop. Record the current clipboard check in the acceptance matrix.
- [x] 5.3 Start the four documented agent examples up to the interactive interface or login. Use a fresh home and record results per supported platform.
- [x] 5.4 Review the acceptance record and final diff. Once checks pass, verify the template's local version commit and tag.

## Workflow follow-up

- After approval, generate a new maintenance container from the verified release.
