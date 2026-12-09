# Reproducible multi-language benchmark environment for The Polyglot Protocol.
# Installs Python 3.14, Node.js 26 LTS, Rust stable (clippy + rustfmt),
# GCC/G++ 14 (C23/C++23 + ASan/UBSan), CMake, Go (+ cgo), JDK 21 + Maven,
# .NET 10 SDK, SQLite3, PostgreSQL 16 (client + server), and, for the Tier-2
# smoke tasks, Bash with ShellCheck, PHP 8.3, and Ruby 3.2 from Ubuntu 24.04's
# signed archive (older than the cards' baselines; the tasks need nothing newer).
#
# Node.js, Go, and Rust versions follow docs/language-guidelines.md. Every
# download is pinned and checked against its publisher's checksum before use.
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    CGO_ENABLED=1 \
    CARGO_HOME=/opt/cargo \
    RUSTUP_HOME=/opt/rustup \
    DOTNET_ROOT=/opt/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    POLYGLOT_ALLOW_UNJAILED=1 \
    PATH="/opt/venv/bin:/opt/cargo/bin:/opt/dotnet:/usr/local/go/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    build-essential \
    gcc-14 \
    g++-14 \
    cmake \
    make \
    xz-utils \
    sqlite3 \
    postgresql-16 \
    postgresql-client-16 \
    openjdk-21-jdk \
    maven \
    libicu74 \
    shellcheck \
    php-cli \
    ruby \
    && update-alternatives --install /usr/bin/gcc gcc /usr/bin/gcc-14 100 \
    && update-alternatives --install /usr/bin/g++ g++ /usr/bin/g++-14 100 \
    && rm -rf /var/lib/apt/lists/*

# Python 3.14 + pinned dev tools via uv (interpreter under /opt so the
# non-root evaluser can run the venv)
ARG UV_VERSION=0.13.13
ARG UV_SHA256_AMD64=f5721ccf97321af0b405ca7d615a830a332848e3dfb293bcd93e95c829ab37a9
ARG UV_SHA256_ARM64=0fde2c32458c8679c6abfd391a99a3c313527d777859ac2331aa9882bff0aa9e
RUN case "$(dpkg --print-architecture)" in \
         amd64) TARGET=x86_64-unknown-linux-gnu; SHA="$UV_SHA256_AMD64" ;; \
         arm64) TARGET=aarch64-unknown-linux-gnu; SHA="$UV_SHA256_ARM64" ;; \
         *) echo "unsupported architecture" >&2; exit 1 ;; \
       esac \
    && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/uv.tar.gz \
      "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${TARGET}.tar.gz" \
    && echo "${SHA}  /tmp/uv.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/uv.tar.gz -C /usr/local/bin --strip-components=1 --no-same-owner \
    && rm /tmp/uv.tar.gz \
    && uv python install 3.14 \
    && uv venv /opt/venv --python 3.14

COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN uv pip install --python /opt/venv/bin/python --require-hashes -r /tmp/requirements-dev.txt \
    && rm -f /tmp/requirements-dev.txt

# Node.js 26 LTS
ARG NODE_VERSION=26.14.0
ARG NODE_SHA256_AMD64=9d71dc178e15eb59247e7acfc863b1ad501d0c8feffbec81ff775d43cfb0e8f1
ARG NODE_SHA256_ARM64=99064162db575e6a4cf77a6c34ea278b41d535808078766ec6ebd833915e872b
RUN case "$(dpkg --print-architecture)" in \
         amd64) ARCH=x64; SHA="$NODE_SHA256_AMD64" ;; \
         arm64) ARCH=arm64; SHA="$NODE_SHA256_ARM64" ;; \
         *) echo "unsupported architecture" >&2; exit 1 ;; \
       esac \
    && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/node.tar.xz \
      "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${ARCH}.tar.xz" \
    && echo "${SHA}  /tmp/node.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
    && rm /tmp/node.tar.xz

# Rust (clippy + rustfmt); rustup checks the toolchain it downloads
ARG RUST_VERSION=1.100.1
ARG RUSTUP_VERSION=1.29.3
ARG RUSTUP_SHA256_AMD64=b1c8cb14e30889e7e2999e6b69e62d9e9b9ffc0f4df8180564d306d9680e6c55
ARG RUSTUP_SHA256_ARM64=9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282
RUN case "$(dpkg --print-architecture)" in \
         amd64) TARGET=x86_64-unknown-linux-gnu; SHA="$RUSTUP_SHA256_AMD64" ;; \
         arm64) TARGET=aarch64-unknown-linux-gnu; SHA="$RUSTUP_SHA256_ARM64" ;; \
         *) echo "unsupported architecture" >&2; exit 1 ;; \
       esac \
    && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/rustup-init \
      "https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/${TARGET}/rustup-init" \
    && echo "${SHA}  /tmp/rustup-init" | sha256sum -c - \
    && chmod +x /tmp/rustup-init \
    && /tmp/rustup-init -y --default-toolchain "${RUST_VERSION}" --component clippy,rustfmt \
    && rm /tmp/rustup-init

# Go (multi-arch)
ARG GO_VERSION=1.27.4
ARG GO_SHA256_AMD64=7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840
ARG GO_SHA256_ARM64=3392582988a273a87ab5043ee1b2c9c17a2c3c00580bf9326c47a2e0aaaeac92
RUN case "$(dpkg --print-architecture)" in \
         amd64) ARCH=amd64; SHA="$GO_SHA256_AMD64" ;; \
         arm64) ARCH=arm64; SHA="$GO_SHA256_ARM64" ;; \
         *) echo "unsupported architecture" >&2; exit 1 ;; \
       esac \
    && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/go.tar.gz \
      "https://go.dev/dl/go${GO_VERSION}.linux-${ARCH}.tar.gz" \
    && echo "${SHA}  /tmp/go.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/go.tar.gz -C /usr/local \
    && rm /tmp/go.tar.gz

# .NET 10 SDK (Microsoft publishes SHA-512)
ARG DOTNET_SDK_VERSION=10.0.404
ARG DOTNET_SHA512_AMD64=577d0eb17fec33d029104c5c63a1ab0accc3e28776274abef2218dbac5af18d2109b5406d26b31d76f5c245215e3ba0926a94c20246c672c41847c9e1eb1dc50
ARG DOTNET_SHA512_ARM64=3533a3869da219cac45c567aadac3d8e96cdf1c6a04fe1c1d5fdeefea5d45af8424488f0144730d11b4a751f7ad546fb11e4c2b2725cd8401efee726711f8f11
RUN case "$(dpkg --print-architecture)" in \
         amd64) ARCH=x64; SHA="$DOTNET_SHA512_AMD64" ;; \
         arm64) ARCH=arm64; SHA="$DOTNET_SHA512_ARM64" ;; \
         *) echo "unsupported architecture" >&2; exit 1 ;; \
       esac \
    && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/dotnet.tar.gz \
      "https://builds.dotnet.microsoft.com/dotnet/Sdk/${DOTNET_SDK_VERSION}/dotnet-sdk-${DOTNET_SDK_VERSION}-linux-${ARCH}.tar.gz" \
    && echo "${SHA}  /tmp/dotnet.tar.gz" | sha512sum -c - \
    && mkdir -p /opt/dotnet \
    && tar -xzf /tmp/dotnet.tar.gz -C /opt/dotnet \
    && rm /tmp/dotnet.tar.gz

# Non-root eval runner user
RUN useradd -m -s /bin/bash evaluser \
    && mkdir -p /workspace /opt/eval-deps \
    && chown -R evaluser:evaluser /workspace /opt/eval-deps /opt/cargo /opt/rustup

WORKDIR /workspace
COPY --chown=evaluser:evaluser . /workspace

# Pre-install every Node task's locked dependencies offline-ready via npm ci
RUN for scaffold in /workspace/evals/tasks/*/scaffold; do \
      if [ -f "$scaffold/package-lock.json" ]; then \
        task_id="$(basename "$(dirname "$scaffold")")"; \
        mkdir -p "/opt/eval-deps/$task_id" && \
        cp "$scaffold/package.json" "$scaffold/package-lock.json" "/opt/eval-deps/$task_id/" && \
        (cd "/opt/eval-deps/$task_id" && npm ci --no-audit --no-fund) || exit 1; \
      fi; \
    done \
    && chown -R evaluser:evaluser /opt/eval-deps

USER evaluser
CMD ["python", "scripts/grade-eval.py", "--verify-self", "--strict"]
