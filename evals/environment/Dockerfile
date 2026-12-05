# Reproducible multi-language benchmark environment for The Polyglot Protocol.
# Installs Python 3.14, Node.js 24 LTS, Rust stable (clippy + rustfmt),
# GCC/G++ 14 (C23/C++23 + ASan/UBSan), CMake, Go (+ cgo), JDK 21 + Maven,
# .NET 10 SDK, SQLite3, and PostgreSQL 16 (client + server).
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    CGO_ENABLED=1 \
    CARGO_HOME=/opt/cargo \
    RUSTUP_HOME=/opt/rustup \
    DOTNET_ROOT=/opt/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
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
    sqlite3 \
    postgresql-16 \
    postgresql-client-16 \
    openjdk-21-jdk \
    maven \
    libicu74 \
    && update-alternatives --install /usr/bin/gcc gcc /usr/bin/gcc-14 100 \
    && update-alternatives --install /usr/bin/g++ g++ /usr/bin/g++-14 100 \
    && rm -rf /var/lib/apt/lists/*

# Python 3.14 + pinned dev tools via uv (interpreter under /opt so the
# non-root evaluser can run the venv)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
    && /root/.local/bin/uv python install 3.14 \
    && /root/.local/bin/uv venv /opt/venv --python 3.14

COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN /root/.local/bin/uv pip install --python /opt/venv/bin/python -r /tmp/requirements-dev.txt \
    && rm -f /tmp/requirements-dev.txt

# Node.js 24 LTS
RUN curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Rust 1.88.0 (clippy + rustfmt)
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | sh -s -- -y --default-toolchain 1.88.0 --component clippy,rustfmt

# Go 1.24.3 (multi-arch)
RUN ARCH="$(dpkg --print-architecture)" \
    && curl -fsSL "https://go.dev/dl/go1.24.3.linux-${ARCH}.tar.gz" \
    | tar -C /usr/local -xz

# .NET 10 SDK
RUN curl -fsSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh \
    && bash /tmp/dotnet-install.sh --channel 10.0 --install-dir /opt/dotnet \
    && rm -f /tmp/dotnet-install.sh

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
