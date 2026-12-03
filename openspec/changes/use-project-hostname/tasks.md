# Tasks

## 1. Set the development service hostname

- [x] 1.1 Carry the original Copier project name through model generation and profile validation into the dev service defaults. Verify in the generated model that `maintenance` is the hostname and the Compose project identifier still includes the checkout suffix.
- [x] 1.2 Extend workspace profile tests to cover names with underscores, names of 64 and 65 characters, and an explicit Compose hostname override. Run the tests and verify each resolved dev hostname.

## 2. Verify the generated workspace

- [ ] 2.1 Run the template test suite. In a disposable generated tmux workspace with project name `maintenance`, verify that both `hostname` and `tmux display-message -p '#h'` print `maintenance`.
