#!/bin/bash
# Install the desk quant gate on the website host. Does not open SSH to the trading server.
set -euo pipefail
install -d -m 755 /opt/mom-quant-gate
install -m 644 /tmp/quant_gate.py /opt/mom-quant-gate/quant_gate.py
install -m 644 /tmp/quant-gate.service /etc/systemd/system/quant-gate.service
install -d -m 700 /etc/mom-quant-gate
if [ ! -s /etc/mom-quant-gate/secret ]; then
  umask 077
  openssl rand -hex 32 > /etc/mom-quant-gate/secret
fi
chmod 600 /etc/mom-quant-gate/secret
rm -f /root/.ssh/quant_tunnel /root/.ssh/quant_tunnel.pub
python3 - <<'PY'
from pathlib import Path
path = Path("/etc/nginx/sites-enabled/market_dashboard_website.conf")
text = path.read_text()
if "/api/desk/quant/" not in text:
    needle = "    location / {\n        proxy_pass http://127.0.0.1:3000;"
    block = """    location /api/desk/quant/ {
        proxy_pass http://127.0.0.1:8774/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
        proxy_send_timeout 60s;
    }

"""
    if needle not in text:
        raise SystemExit("nginx anchor missing")
    path.write_text(text.replace(needle, block + needle, 1))
    print("NGINX_INSERTED")
else:
    print("NGINX_PRESENT")
PY
nginx -t
systemctl daemon-reload
systemctl enable --now quant-gate.service
systemctl reload nginx
sleep 1
systemctl is-active quant-gate.service
