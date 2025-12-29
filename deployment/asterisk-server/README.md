# Asterisk

## Asterisk server

### Installing `docker` and `docker-compose`

Install `docker`:
```bash
sudo yum -y install docker

# Start Docker service
sudo systemctl start docker

# Enable Docker to start on boot (optional but recommended)
sudo systemctl enable docker

# Add your user to the docker group so you don't need sudo for docker commands
sudo usermod -aG docker $USER

# Log out and back in, or run this to apply the group change immediately
newgrp docker
```

Install `docker-compose`:
```bash
# Download the latest docker-compose binary
sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose

# Make it executable
sudo chmod +x /usr/local/bin/docker-compose

# Verify installation
docker-compose --version
```

### Running and stopping Asterisk server

From within `deployment/asterisk-server/`, run:
```bash
docker-compose up -d
```

Stop:
```bash
docker-compose down  # or: docker stop asterisk-server
```

### Asterisk CLI

Once the server is running, view logs and access the Asterisk CLI via:
```bash
docker exec -it asterisk-server asterisk -rvvvvv
```

### Setting up configuration files

Ensure the files in `deployment/asterisk-server/asterisk-config/` are configured properly: 
- <ins>`ari.conf`:</ins> Asterisk REST Interface (ARI) configuration for external API access. To be used by shim server.
  - Configure ARI username/password and allowed origins.
- <ins>`asterisk.conf`:</ins> Core Asterisk daemon settings and directory paths.
- <ins>`extensions.conf`:</ins> Dialplan configuration defining call routing logic.
  - Configure inbound/outbound call handling and contexts.
- <ins>`http.conf`:</ins> HTTP server settings for ARI and web interfaces.
  - Configure bind address and port for HTTP access.
- <ins>`logger.conf`:</ins> Logging configuration for console and syslog output.
- <ins>`modules.conf`:</ins> Module loading configuration specifying which Asterisk modules to load.
- <ins>`pjsip.conf`:</ins> PJSIP stack configuration for SIP endpoints and transports.
  - Configure TLS certificates, Chime endpoints, Chime phone number, media encryption, etc.
- <ins>`rtp.conf`:</ins> RTP media configuration for audio/video transport .

### TLS certs with Let's Encrypt (for Asterisk SIP/TLS)

Our Asterisk server needs a valid TLS certificate for SIP over TLS (TCP/5061). We use **Let's Encrypt** with the **HTTP-01** challenge. The EC2 VM manages certs; certs are mounted read-only into the Dockerized Asterisk. Renewal is handled by **systemd's `certbot-renew.timer`** on Amazon Linux 2023.

#### 1. Install Certbot (Amazon Linux 2023)

```bash
sudo yum update -y
sudo yum install -y certbot
```

#### 2. One-time setup (HTTP-01)

* In the EC2 VM's Security Group, allow inbound **TCP 80** from `0.0.0.0/0`.
* Ensure `sip.client0.vectorly.app` points to the EC2 VM's Elastic IP (EIP).
* Stop anything bound to port 80 (usually nothing on this box):

  ```bash
  sudo systemctl stop asterisk || true
  ```

#### 3. Issue/convert the cert to HTTP-01

```bash
sudo certbot certonly --standalone \
  --preferred-challenges http \
  -d sip.client0.vectorly.app \
  --agree-tos -m admin@vectorly.app \
  --force-renewal
```

Cert paths (mounted into the container):

```
/etc/letsencrypt/live/sip.client0.vectorly.app/fullchain.pem
/etc/letsencrypt/live/sip.client0.vectorly.app/privkey.pem
```

#### 4. Enable auto-renewal (systemd timer)

```bash
sudo systemctl enable --now certbot-renew.timer
systemctl list-timers --all | grep certbot
```

- Note: No cron needed on Amazon Linux 2023.

#### 5. Reload or restart Asterisk when certs rotate

Create a **deploy hook** so Asterisk picks up new certs only when they actually change.

Reload (preferred; no container bounce):

```bash
sudo mkdir -p /etc/letsencrypt/renewal-hooks/deploy
sudo tee /etc/letsencrypt/renewal-hooks/deploy/reload-asterisk.sh > /dev/null <<'EOF'
#!/bin/sh
docker exec asterisk-server asterisk -rx "core reload"
EOF
sudo chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-asterisk.sh
```

Or, if you prefer a full container restart:

```bash
sudo tee /etc/letsencrypt/renewal-hooks/deploy/restart-asterisk.sh > /dev/null <<'EOF'
#!/bin/sh
docker restart asterisk-server
EOF
sudo chmod +x /etc/letsencrypt/renewal-hooks/deploy/restart-asterisk.sh
```

Test end-to-end:

```bash
sudo certbot renew --dry-run
```

#### 6. Mount certs into the container (Compose)

See `docker-compose.yml`; the Asterisk service mounts `/etc/letsencrypt:/etc/letsencrypt:ro`.

In `pjsip.conf`:

```ini
[transport-tls]
type=transport
protocol=tls
bind=0.0.0.0:5061
method=tlsv1_2
cert_file=/etc/letsencrypt/live/sip.client0.vectorly.app/fullchain.pem
priv_key_file=/etc/letsencrypt/live/sip.client0.vectorly.app/privkey.pem
```

#### 7. Health check (optional)

We include a Compose **healthcheck** that runs:

```
asterisk -rx 'core show uptime'
```

This keeps orchestration honest and surfaces if Asterisk is responsive.

### Restarting server

To restart the Asterisk server:
```bash
docker exec -it asterisk-server asterisk -rvvvvv
...
*CLI> core restart now
```

### Setting verbose logging

```bash
docker exec -it asterisk-server asterisk -rvvvvv
...
*CLI> core set verbose 10
*CLI> pjsip set logger on
*CLI> rtp set debug on
```

### Initiating outbound calls from CLI

Initiate outbound call and play audio:
```bash
docker exec -it asterisk-server asterisk -rvvvvv
*CLI> channel originate PJSIP/+1XXXXXXXXXX@chime-out application Statsis voice-agent
```

## FastAPI shim server

Build:
```bash
docker build -t asterisk_shim_server -f deployment/shim-server/Dockerfile .
```

Run in the background:
```bash
docker run -d --env-file .env --network host --name asterisk-shim asterisk_shim_server
```
- `-d`: Runs image in background (no attached terminal).
- `--network host`: Puts the container on the host's network stack. This means:
  - It shares the host's IP.
  - Ports inside the container are directly accessible on the host (no need for `-p` port mappings).
  - Useful for SIP/RTP because you don't have to map a giant range of UDP ports; Asterisk can just use host networking.
  - One downside is that the container can see all host interfaces, and you can't run two host-mode containers that bind the same ports.

View logs of the container:
```bash
docker logs -f asterisk-shim
```
