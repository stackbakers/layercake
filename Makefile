override NAME := $(value NAME)
override REF := $(value REF)
override OUT := $(value OUT)
override SOURCE := $(value SOURCE)
override VARIANT := $(value VARIANT)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
override PROFILE := $(value PROFILE)
override PROFILE_ROOTS := $(value PROFILE_ROOTS)
override PROFILE_SSH := $(value PROFILE_SSH)
export NAME REF OUT SOURCE VARIANT SSH_AUTH_SOCK PROFILE PROFILE_ROOTS PROFILE_SSH
.PHONY: bootstrap generate release check test test-plain acceptance acceptance-vm acceptance-sandbox
bootstrap generate release check test test-plain:
	@sh tools/template-toolchain.sh $@

acceptance:
	python3 tools/acceptance-runner.py

acceptance-vm:
	python3 tools/acceptance-runner.py --vms

acceptance-sandbox:
	python3 tools/acceptance-runner.py --sandbox
