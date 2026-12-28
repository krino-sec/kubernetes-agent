ARG TARGETARCH

# The only place that says which Python the image has. Every stage below follows it.
FROM python:3.15.2-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS python

FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/krino UV_PYTHON=/usr/local/bin/python3 UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY src src
RUN uv sync --frozen --no-dev --no-editable

# Helm, for testing the chart and releasing it. It is never in the image.
FROM python AS helm-amd64
ADD --checksum=sha256:6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 \
    https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz /helm.tar.gz
FROM python AS helm-arm64
ADD --checksum=sha256:4df87b2eb63600185b960efb3eb16524e4cc50a0165555943639fae4ca462637 \
    https://get.helm.sh/helm-v4.3.3-linux-arm64.tar.gz /helm.tar.gz
FROM helm-${TARGETARCH} AS helm-unpacked
RUN tar --extract --file /helm.tar.gz --strip-components 1 --wildcards '*/helm'
FROM scratch AS helm
COPY --from=helm-unpacked /helm /

# The tests, on the same Python as the image.
FROM build AS test
ENV REQUIRE_HELM=1
COPY --from=helm /helm /usr/local/bin/helm
RUN uv sync --frozen --no-editable
COPY deploy deploy
COPY tests tests
CMD ["/opt/krino/bin/pytest", "-p", "no:cacheprovider"]

FROM python
COPY --from=build /opt/krino /opt/krino
COPY LICENSE /usr/share/licenses/krino-kubernetes-agent/LICENSE
# A number, so Kubernetes can tell that it isn't root.
USER 65532:65532
ENTRYPOINT ["/opt/krino/bin/krino-kubernetes-agent"]
ARG VERSION=dev REVISION=unknown
LABEL org.opencontainers.image.title="Krino Kubernetes agent" \
      org.opencontainers.image.source="https://github.com/krino-sec/kubernetes-agent" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="$VERSION" \
      org.opencontainers.image.revision="$REVISION"
