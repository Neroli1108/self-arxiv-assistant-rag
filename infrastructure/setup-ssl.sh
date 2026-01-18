#!/bin/bash
# Setup SSL/HTTPS with nginx

set -e

# Load environment variables
source ../.env 2>/dev/null || true

REGION="${AWS_REGION:-us-east-1}"
KEY_NAME="${EC2_KEY_NAME:-arxiv-assistant-key}"
KEY_PATH="$HOME/.ssh/${KEY_NAME}.pem"
INSTANCE_NAME="arxiv-assistant-webapp"

# DuckDNS configuration
USE_DUCKDNS="${USE_DUCKDNS:-false}"
DUCKDNS_TOKEN="${DUCKDNS_TOKEN}"
DUCKDNS_DOMAIN="${DUCKDNS_DOMAIN}"
DOMAIN_NAME="${DOMAIN_NAME}"

echo "=== Setting up SSL/HTTPS ==="

# Get EC2 public IP
PUBLIC_IP=$(aws ec2 describe-instances \
    --filters "Name=tag:Name,Values=$INSTANCE_NAME" "Name=instance-state-name,Values=running" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' \
    --output text --region "$REGION")

if [ -z "$PUBLIC_IP" ] || [ "$PUBLIC_IP" == "None" ]; then
    echo "ERROR: No running EC2 instance found."
    exit 1
fi

echo "EC2 IP: $PUBLIC_IP"

# Setup DuckDNS if enabled
if [ "$USE_DUCKDNS" == "true" ]; then
    if [ -z "$DUCKDNS_TOKEN" ] || [ -z "$DUCKDNS_DOMAIN" ]; then
        echo "ERROR: DUCKDNS_TOKEN and DUCKDNS_DOMAIN must be set"
        exit 1
    fi

    echo "Updating DuckDNS..."
    curl -s "https://www.duckdns.org/update?domains=$DUCKDNS_DOMAIN&token=$DUCKDNS_TOKEN&ip=$PUBLIC_IP"
    echo ""

    DOMAIN_NAME="${DUCKDNS_DOMAIN}.duckdns.org"
    echo "Domain: $DOMAIN_NAME"

    # Wait for DNS propagation
    echo "Waiting for DNS propagation..."
    sleep 30
fi

# SSH into EC2 and setup nginx + certbot
ssh -i "$KEY_PATH" -o StrictHostKeyChecking=no ec2-user@$PUBLIC_IP << EOF
set -e

echo "Installing nginx and certbot..."
sudo yum install -y nginx

# Install certbot
sudo python3 -m pip install certbot certbot-nginx

# Create nginx config
sudo tee /etc/nginx/nginx.conf > /dev/null << 'NGINX_EOF'
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log;
pid /run/nginx.pid;

events {
    worker_connections 1024;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    sendfile on;
    keepalive_timeout 65;

    server {
        listen 80;
        server_name ${DOMAIN_NAME:-_};

        location / {
            proxy_pass http://127.0.0.1:8000;
            proxy_http_version 1.1;
            proxy_set_header Host \$host;
            proxy_set_header X-Real-IP \$remote_addr;
            proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto \$scheme;
            proxy_read_timeout 300;
        }
    }
}
NGINX_EOF

# Start nginx
sudo systemctl enable nginx
sudo systemctl restart nginx

EOF

# Get SSL certificate if we have a domain
if [ -n "$DOMAIN_NAME" ]; then
    echo "Obtaining SSL certificate for $DOMAIN_NAME..."

    ssh -i "$KEY_PATH" ec2-user@$PUBLIC_IP << EOF
    sudo certbot --nginx -d $DOMAIN_NAME --non-interactive --agree-tos --email ${RECIPIENT_EMAIL:-admin@example.com} --redirect
EOF

    echo ""
    echo "=== SSL Setup Complete ==="
    echo "Access your app at: https://$DOMAIN_NAME"
else
    echo ""
    echo "=== Nginx Setup Complete (HTTP only) ==="
    echo "Access your app at: http://$PUBLIC_IP"
    echo ""
    echo "For HTTPS, set DOMAIN_NAME or USE_DUCKDNS=true in .env"
fi
