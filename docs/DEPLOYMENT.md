# Deployment

## Table of Contents

- [Supported Installation Methods](#supported-installation-methods)
- [Requirements](#requirements)
- [Local Installation](#local-installation)
- [System Packages](#system-packages)
- [Container Deployment](#container-deployment)
- [Reverse Proxy with TLS](#reverse-proxy-with-tls)
- [Systemd Service](#systemd-service)
- [Hardening Checklist](#hardening-checklist)
- [Upgrades](#upgrades)
- [Uninstall](#uninstall)

---

## Supported Installation Methods

| Method | Best for | Notes |
|--------|----------|-------|
| `pip install bastron` | Workstations, air-gapped labs | The reference installation, installs the `bastron` command |
| Source checkout with a virtual environment | Development, contributing | `pip install -e ".[dev,web]"` |
| Debian package | Kali Linux, Debian, Ubuntu | `apt install ./bastron_*.deb`, installs the `bastron` command |
| RPM package | Fedora, RHEL, openSUSE | `dnf install ./bastron-*.rpm`, installs the `bastron` command |
| Container image | Servers, CI runners, sidecars | Non-root user, read-only filesystem compatible |
| Systemd unit | Long-running dashboard on a server | Supervised process with restart policy |
| Reverse proxy in front of the dashboard | Shared or remote access | TLS termination, authentication, audit logging |

Every method installs the same entry point, `bastron`. The legacy
`python main.py` invocation still works from a checkout, because `main.py` is
a thin shim that calls `bastron.cli:main`.

## Requirements

| Component | Version | Required |
|-----------|---------|----------|
| Python | 3.10 or newer | yes |
| Ollama | any current release | only for natural-language routing |
| A local model | for example `llama3` | only for natural-language routing |
| Docker | 24 or newer | only for the container deployment |
| `fastapi`, `uvicorn`, `python-multipart` | latest | only for the web dashboard |

Disk space depends on the model weights. The agent itself is under 5 MB.

## Local Installation

```bash
git clone https://github.com/divyanshakya966/Bastron.git
cd Bastron

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -e ".[web]"

# Optional extras
pip install -e ".[sast]"        # Bandit and Semgrep
pip install -e ".[audit]"       # pip-audit
pip install -e ".[vector]"      # faiss-cpu (ChromaDB is detected if installed manually)
pip install -e ".[all]"         # web, sast and audit (does not include vector or dev)

ollama pull llama3
bastron
```

`pyproject.toml` is the single source of dependency truth. The old
`requirements.txt`, `requirements-web.txt` and `requirements-dev.txt` files
have been removed; use `pip install -e ".[dev,web]"` for the development
environment.

## System Packages

Bastron ships native packages for the two major Linux package formats.
Both install the same `bastron` command, the bash and zsh completion scripts
and a hardened systemd unit, so the tool behaves like the other security tools
that come with the distribution. The unit loads `/etc/default/bastron` and
`/etc/sysconfig/bastron` when present; the Debian package ships the former and
the RPM package ships the latter.

| Distribution | Format | Command | Packages |
|-------------|--------|---------|----------|
| Kali Linux, Debian, Ubuntu | `.deb` | `sudo apt install ./bastron_*.deb` | `bastron`, `bastron-web`, `python3-bastron` |
| Fedora, RHEL, openSUSE | `.rpm` | `sudo dnf install ./bastron-*.rpm` | `bastron`, `bastron-web`, `python3-bastron` |

### Building the packages

```bash
make deb       # dist/bastron_<version>_all.deb
make rpm       # dist/bastron-<version>-1.noarch.rpm
make packages  # both
```

The build scripts can also be called directly:

```bash
./packaging/debian/build.sh
./packaging/rpm/build.sh
```

Building the Debian package needs `debhelper`, `dh-python` and
`pybuild-plugin-pyproject`:

```bash
sudo apt install build-essential debhelper dh-python pybuild-plugin-pyproject \
  python3-all python3-setuptools python3-pytest python3-pip fakeroot
```

Building the RPM needs `rpm-build` and a Python 3.10 or newer interpreter:

```bash
sudo dnf install rpm-build python3-pip python3-setuptools python3-wheel
```

Both packaging rules include a test step: Debian runs `pytest` during the
package build, and RPM runs `pytest` in `%check` when pytest is available. A
packaging regression therefore fails the build rather than the install.

### Installing on Kali Linux, Debian and Ubuntu

```bash
sudo apt install ./dist/bastron_*.deb
sudo apt install ./dist/bastron-web_*.deb   # optional, the dashboard
bastron --help
```

The `bastron` package depends on `python3-bastron`, which holds the
Python modules, and provides the `bastron` command itself.

### Installing on Fedora, RHEL and openSUSE

```bash
sudo dnf install ./dist/bastron-*.noarch.rpm
sudo dnf install ./dist/bastron-web-*.noarch.rpm   # optional, the dashboard
bastron --help
```

The `bastron` package depends on `python3-bastron`, which holds the
Python modules, and provides the `bastron` command itself.

### Running the dashboard as a service

Both packages install the `bastron` systemd unit. The unit loads
`/etc/default/bastron` and `/etc/sysconfig/bastron` if they exist; the Debian
package installs the former and the RPM package installs the latter.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bastron
sudo journalctl -u bastron -f
```

The unit runs as the `bastron` user and group. The RPM `%pre` scriptlet creates
that account; the Debian package does not, so on Debian installs create a
system user and group named `bastron` before starting the service. The unit
keeps state in `/var/lib/bastron`, writes its log to
`/var/log/bastron/bastron.log`, and the dashboard refuses to bind to a
non-loopback address without a token.

Verify the installation:

```bash
bastron --version
bastron --show-config
```

## Container Deployment

### Build and run

```bash
docker build -t bastron:1.0.1 .

docker run --rm \
  --name bastron \
  -p 127.0.0.1:8000:8000 \
  -e BASTRON_API_TOKEN="$(openssl rand -hex 32)" \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  --add-host host.docker.internal:host-gateway \
  -v bastron-data:/app/data \
  -v bastron-reports:/app/reports \
  bastron:1.0.1
```

The image runs as the unprivileged user `bastron` (uid 10001), ships no model
weights and exposes port 8000.

### Compose

```bash
cat > .env <<'EOF'
BASTRON_API_TOKEN=replace-with-a-long-random-value
EOF

docker compose up -d
docker compose logs -f bastron
```

The compose file applies a hardened profile: read-only root filesystem,
temporary filesystem for `/tmp`, all Linux capabilities dropped,
`no-new-privileges`, resource limits, a health check and persistent volumes
for state and reports.

### Configuration

Mount your own configuration file to override the image defaults:

```bash
docker run --rm \
  -v "$PWD/config.local.json:/app/config.local.json:ro" \
  -e BASTRON_CONFIG_FILE=/app/config.local.json \
  bastron:1.0.1
```

The file is read-only inside the container and holds your model routing. Keep
any token in it out of the image.

### Published image tags

| Tag | Points to |
|-----|-----------|
| `1.0.1` | The released image, immutable |
| `1.0` | The latest patch of the `1.0` series |
| `latest` | The latest release |
| `main` | The latest build of the default branch |

Pull a released image by its full version and pin it in production:

```bash
docker pull ghcr.io/divyanshakya966/bastron:1.0.1
```

The build of every commit records its source revision in the
`org.opencontainers.image.revision` label, so a build stays traceable without
publishing an extra tag per commit. The container workflow removes the
versions that no published tag points to once they fall out of the retention
window, which keeps the registry free of superseded builds. Release versions
and the moving tags are never removed.

### Health checks

The image defines a health check that polls `GET /health`. For a Kubernetes
deployment use:

```yaml
livenessProbe:
  httpGet:
    path: /health
    port: 8000
  initialDelaySeconds: 10
  periodSeconds: 30
readinessProbe:
  httpGet:
    path: /ready
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10
```

## Reverse Proxy with TLS

The dashboard speaks plain HTTP. Terminate TLS in a reverse proxy and keep the
application bound to localhost.

```nginx
server {
    listen 443 ssl http2;
    server_name bastron.internal.example;

    ssl_certificate     /etc/letsencrypt/live/bastron.internal.example/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/bastron.internal.example/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
        client_max_body_size 6m;
    }
}
```

Points to check:

- Keep `BASTRON_HOST=127.0.0.1`. Only the proxy should reach the application.
- Set `BASTRON_API_TOKEN`. Do not rely on network location as an access control.
- `client_max_body_size` must be at least `BASTRON_MAX_UPLOAD_BYTES`.
- The rate limiter keys on the client address as seen by the application. With
  a proxy in front, that is the proxy address unless the proxy is configured to
  pass the real address in a header the application trusts. The current build
  does not trust forwarded headers, so put the rate limit in the proxy as well.

## Systemd Service

The Debian and RPM packages ship a unit that runs `/usr/bin/bastron --serve`
with state under `/var/lib/bastron`. For a manual virtualenv installation, an
example unit is below; create the `bastron` system user and group first if you
use it.

```ini
# /etc/systemd/system/bastron.service
[Unit]
Description=Bastron dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=bastron
Group=bastron
WorkingDirectory=/opt/bastron
Environment=BASTRON_HOST=127.0.0.1
Environment=BASTRON_PORT=8000
Environment=BASTRON_API_TOKEN=replace-me
Environment=BASTRON_DATA_DIR=/var/lib/bastron
Environment=BASTRON_REPORTS_DIR=/var/lib/bastron/reports
Environment=BASTRON_LOG_FORMAT=json
Environment=BASTRON_LOG_FILE=/var/log/bastron/bastron.log
ExecStart=/opt/bastron/venv/bin/bastron --serve
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/bastron /var/log/bastron

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bastron
sudo journalctl -u bastron -f
```

## Hardening Checklist

Before exposing the dashboard beyond localhost:

- [ ] `BASTRON_API_TOKEN` is set to a long random value and stored outside the repository.
- [ ] The service binds to `127.0.0.1`, not `0.0.0.0`.
- [ ] TLS is terminated by a reverse proxy.
- [ ] `BASTRON_LOG_FORMAT=json` and log shipping to your SIEM is configured.
- [ ] The container runs as a non-root user with a read-only root filesystem.
- [ ] `BASTRON_MAX_UPLOAD_BYTES` matches the proxy body limit.
- [ ] Rate limiting is enforced in the proxy as well as in the application.
- [ ] The configured data and reports directories are on encrypted volumes with restricted permissions.
- [ ] The Ollama endpoint is not exposed to untrusted networks.
- [ ] Live CVE lookups are disabled where outbound traffic is not permitted.

## Upgrades

For a source checkout:

```bash
git pull --ff-only
source venv/bin/activate
pip install -e ".[web]"          # add any other extras you use, e.g. ".[web,sast,audit]"
```

For a PyPI installation:

```bash
pip install --upgrade "bastron[web]"   # or plain "bastron" / your chosen extras
```

Then restart a managed service:

```bash
sudo systemctl restart bastron
```

The SQLite schema is created with `CREATE TABLE IF NOT EXISTS` and applies
small additive migrations on startup, so an upgrade does not require a manual
schema step. Back up `memory.db` before a major upgrade anyway; the default
path is `~/.local/share/bastron/memory.db` for an installed package,
`<project>/data/memory.db` in a checkout, and `/var/lib/bastron/memory.db`
for the packaged service.

Container upgrades:

```bash
docker compose pull
docker compose up -d
```

## Uninstall

For the Debian package:

```bash
sudo systemctl stop bastron
sudo systemctl disable bastron
sudo apt remove bastron python3-bastron bastron-web
sudo rm -rf /var/lib/bastron /var/log/bastron
```

For the RPM package:

```bash
sudo systemctl stop bastron
sudo systemctl disable bastron
sudo dnf remove bastron bastron-web python3-bastron
sudo rm -rf /var/lib/bastron /var/log/bastron
```

For a manual virtualenv installation:

```bash
sudo systemctl stop bastron
sudo systemctl disable bastron
sudo rm /etc/systemd/system/bastron.service
sudo systemctl daemon-reload
rm -rf /opt/bastron
sudo rm -rf /var/lib/bastron /var/log/bastron
```

For a pip installation, run `pip uninstall bastron` and remove your data
directory (`~/.local/share/bastron` by default). Remove container volumes
separately if the stored conversations should not be retained.
