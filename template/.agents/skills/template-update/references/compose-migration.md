# Migrate runtime interface 1 to 2

Start from the verified update plan on a separate update branch. An interface 1
installation may overlook the latest major release. If so, use the update skill,
its checker and `infra/template-update.py` from a verified checkout of the new
source. Keep the existing Copier metadata as the baseline.

1. For comparison, render the verified target with Copier into a temporary
   directory using the original project name and the target's recorded base
   variant. For an interface 1 project with `variant: custom`, the target's
   Copier choices are `debian` and `alpine`. Preserve the custom image, user
   and build settings in the project Compose file and Dockerfile. Compare the
   generated `compose.yaml` and Dockerfile with the project versions.
2. Transfer the new `base` build and `dev.extends` into `compose.yaml`.
   Preserve project and service names, volume name and home path. Carry over
   custom mounts, environment values, runtime commands, build arguments and
   additional services. Move the shell from `.devenv.json` into
   `dev.environment.SHELL`.
3. Transfer project Dockerfile instructions, `project/packages.txt` entries
   and deliberately selected tool packages into the new Dockerfile. Start
   from the new `FROM base` and end with `USER dev`. For a selected personal
   stage or other build contexts, transfer their explicit references and
   include the existing home hook. Check where the dotfiles are built.
   An already compatible Dockerfile can go directly to the test in step 5.
4. Keep old lock files, sources and imported skills as migration references.
   The new runtime commands use Compose and the Dockerfile. Before changing
   an old home path, socket or custom startup mechanism, establish its new
   location or equivalent. If unclear, identify the affected file and setting,
   then stop on the update branch.
5. Review the diff and run `make config`. Verify `make build` and `make up`
   in a test project with a separate Compose name and test home. Confirm
   that custom skills and local secrets survived. Then follow the normal
   update procedure to integrate into the main branch.
