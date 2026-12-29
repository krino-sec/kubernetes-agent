# AGENTS.md

The public agent that tells Krino what a Kubernetes cluster runs. It runs inside customers' clusters,
so a flaw here is a flaw in theirs.

## Rules

- It reads pods and ReplicaSets, with `get` and `list`, and nothing else. Never Secrets or ConfigMaps.
- Send only what the README's table lists. A new field changes the table in the same commit, and never
  comes from environment variables, arguments or annotations.
- It reports facts and decides nothing. Which workloads are live is Krino's to work out, so a change
  to those rules never needs a new agent. Krino's `docs/kubernetes.md` defines the inventory.
- It accepts no connections, follows no redirects and sends tokens only over HTTPS.
- No runtime dependencies beyond Python's standard library.
- Never log a token. Quote anything another service said.
- Pin every action, image and tool by commit SHA, digest or checksum, to a release at least two weeks
  old.
- No npm package runs in a job that can write to the repository or the registry.
- CI checks the manifest against Kubernetes' schemas, and the ClusterRole against what the code lists.
  It never installs the agent. Before merging a change to `deploy/` or the `Dockerfile`, install it on
  a local cluster such as k3d and see an inventory arrive, since a release can't be changed.
- The chart in `deploy/chart` installs what `agent.yaml` and `namespace-role.yaml` do. Change them
  together, and the tests hold them to each other.
- `tests/contract/` is one example of a cluster and the inventory the agent sends for it. Krino's
  repository has the same two files in `api/tests/contract/`. Change them in both together.
- Tests use real local servers rather than mocks, and invented names.

## Conventions

- British English. Wrap at 100 characters.
- Conventional Commits. Each commit lands on `main` as written and decides the release.
- No squashing. Rebase onto `main` and keep the history linear.
