# Krino Kubernetes agent

Tells [Krino](https://krinosec.com) which container images a Kubernetes cluster runs, so findings on
live images come first.

Every 15 minutes it lists the cluster's pods and sends them to Krino over HTTPS. It accepts no
connections, changes nothing, scans nothing and pulls no images. It is Python's standard library and
the few files in `src/`, so it can be read in one sitting.

## Install

1. In Krino, add a Kubernetes connection. It gives you an address and an audience.
2. Download `agent.yaml` from the [latest release](https://github.com/krino-sec/kubernetes-agent/releases),
   and put both where it says CHANGE.
3. Run `kubectl apply -f agent.yaml`.

The connection says when the first inventory arrives. If it doesn't, `kubectl logs -n krino
deployment/krino-agent` says why.

### With Helm

The chart installs the same things, except that you choose the namespace.

```sh
helm install krino-agent oci://ghcr.io/krino-sec/charts/kubernetes-agent --version <version> \
  --namespace krino --create-namespace --set address=<address> --set audience=<audience>
```

The namespace, and `serviceAccount` if you change it, must match the connection in Krino. The rest of
the chart's values are in [values.yaml](deploy/chart/values.yaml). If the agent was installed from
`agent.yaml`, delete that first with `kubectl delete -f agent.yaml`. That deletes its namespace too, so
check nothing else is in it.

## What leaves the cluster

For each pod, only these.

| Sent | Why |
| --- | --- |
| Namespace and name | To say where an image runs |
| The workload that owns it, such as a Deployment | To count a workload once, however many pods it has |
| The labels `app`, `env`, `environment`, `team`, `tier`, and `app.kubernetes.io/` `name`, `instance`, `component` and `part-of` | To say what the workload is |
| Whether it is being deleted or has ended | To tell what is live |
| Each container's image ID, state, last exit code and restart policy, and whether it is an init container | To match the image to its scan, and tell what is live |

Environment variables, arguments, commands, annotations, other labels and volumes are never sent. Pods
that Jobs own and pods in left-out namespaces are never sent either. The agent has no right to read
Secrets or ConfigMaps.

## How it signs in

There is no secret to store. Kubernetes gives the agent a token that lasts ten minutes and is good
only for its own connection in Krino. Krino checks it against the cluster's public keys. The agent
follows no redirects, so the token goes only to Krino's address.

## Settings

Set these as environment variables on the container.

| Name | Meaning |
| --- | --- |
| `KRINO_ADDRESS` | Where to send the inventory, from the connection in Krino. Required |
| `KRINO_NAMESPACES` | The only namespaces to read, separated by commas. All of them if unset |
| `KRINO_EXCLUDE_NAMESPACES` | Namespaces to leave out, separated by commas |
| `KRINO_SYSTEM_NAMESPACES` | `true` to include those Kubernetes and GKE run their own parts in, such as `kube-system` |
| `HTTPS_PROXY` | A proxy to reach Krino through |
| `SSL_CERT_FILE` | A file of certificate authorities to trust for Krino, if a proxy needs its own |

### Reading only some namespaces

The agent can do without any right to the rest of the cluster. With Helm, set `namespaces`, such as
`--set 'namespaces={shop,billing}'`, and the chart does all of this.

1. Download `namespace-role.yaml` from the same release as `agent.yaml`.
2. Run `kubectl apply -n <namespace> -f namespace-role.yaml` for each namespace it should read. If
   the agent doesn't run as `krino-agent` in `krino`, change the file's `subjects` first.
3. Delete the ClusterRole and ClusterRoleBinding from `agent.yaml`, and add `KRINO_NAMESPACES` to the
   container's `env`, naming the same namespaces.
4. Apply `agent.yaml`. If the agent was already installed, applying it removes nothing, so also run
   `kubectl delete clusterrolebinding,clusterrole krino-agent`.

If one of the namespaces has no Role, the agent sends nothing and its log names the namespace.

## Development

```sh
uv sync
uv run prek install
uv run pytest
```

The chart's tests are skipped if you don't have Helm. CI runs every test in the image's own Python,
with Helm.

```sh
docker build --target test --tag agent-test . && docker run --rm --network none agent-test
```

## Releases

Every merge to `main` is released from its Conventional Commits. `fix` and `perf` give a patch
release, and `feat` a minor one. Other types release nothing.

Releases stay on 0.x until the agent is stable. Until then a breaking change is a minor release too, so
read the notes before upgrading.

Each release is an image for amd64 and arm64 at `ghcr.io/krino-sec/kubernetes-agent`, with signed
provenance, an `agent.yaml` that pins it by digest, and `namespace-role.yaml`. Check where an image
was built with this. The chart has the same version and its own provenance, and names the image by
digest.

```sh
gh attestation verify --owner krino-sec oci://ghcr.io/krino-sec/kubernetes-agent@sha256:...
```

## Licence

Apache 2.0. See [LICENSE](LICENSE).
