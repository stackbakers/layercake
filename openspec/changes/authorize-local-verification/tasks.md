# Tasks

## 1. Update and verify the template policy

- [ ] 1.1 Update the English Privileged actions section in `template/AGENTS.md` to authorize necessary regular checks under the work request. Read the Docker host clause together with the new rule and verify that both permit ordinary checks without a separate prompt.
- [ ] 1.2 Authorize the complete provision-vm workflow when required for verification. Check the wording against the skill's project approval fallback and preserve explicit skill authorizations, including docker-out-of-docker.
- [ ] 1.3 Walk through each delta scenario against the final wording, verify that other privileged actions still require applicable approval, and check the diff with git diff --check.
