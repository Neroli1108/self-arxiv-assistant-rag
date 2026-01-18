#!/bin/bash
# Deploy webapp to EC2 instance

set -e

# Load environment variables
source ../.env 2>/dev/null || true

REGION="${AWS_REGION:-us-east-1}"
KEY_NAME="${EC2_KEY_NAME:-arxiv-assistant-key}"
KEY_PATH="$HOME/.ssh/${KEY_NAME}.pem"
INSTANCE_NAME="arxiv-assistant-webapp"

echo "=== Deploying Webapp to EC2 ==="

# Get EC2 public IP
PUBLIC_IP=$(aws ec2 describe-instances \
    --filters "Name=tag:Name,Values=$INSTANCE_NAME" "Name=instance-state-name,Values=running" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' \
    --output text --region "$REGION")

if [ -z "$PUBLIC_IP" ] || [ "$PUBLIC_IP" == "None" ]; then
    echo "ERROR: No running EC2 instance found. Run setup-ec2.sh first."
    exit 1
fi

echo "Found EC2 instance at: $PUBLIC_IP"

# Check SSH key
if [ ! -f "$KEY_PATH" ]; then
    echo "ERROR: SSH key not found at $KEY_PATH"
    exit 1
fi

# Copy webapp files
echo "Copying webapp files..."
scp -i "$KEY_PATH" -o StrictHostKeyChecking=no -r \
    ../webapp/*.py \
    ../webapp/requirements.txt \
    ec2-user@$PUBLIC_IP:~/webapp/

scp -i "$KEY_PATH" -o StrictHostKeyChecking=no -r \
    ../webapp/templates/*.html \
    ec2-user@$PUBLIC_IP:~/webapp/templates/

# Copy and configure systemd service
echo "Configuring systemd service..."
ssh -i "$KEY_PATH" -o StrictHostKeyChecking=no ec2-user@$PUBLIC_IP << EOF
# Install dependencies
pip3 install --user -r ~/webapp/requirements.txt

# Create systemd service
sudo tee /etc/systemd/system/arxiv-webapp.service > /dev/null << 'SERVICE_EOF'
[Unit]
Description=arXiv Assistant Web Application
After=network.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/webapp
Environment="PATH=/home/ec2-user/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment="AWS_REGION=${AWS_REGION:-us-east-1}"
Environment="DYNAMODB_TABLE=${DYNAMODB_TABLE:-arxiv-papers}"
Environment="DB_HOST=${DB_HOST:-localhost}"
Environment="DB_PORT=${DB_PORT:-5432}"
Environment="DB_NAME=${DB_NAME:-arxiv_users}"
Environment="DB_USER=${DB_USER:-postgres}"
Environment="DB_PASSWORD=${DB_PASSWORD}"
Environment="BEDROCK_MODEL_ID=${BEDROCK_MODEL_ID:-anthropic.claude-3-sonnet-20240229-v1:0}"
Environment="VECTOR_DB_TYPE=${VECTOR_DB_TYPE:-local}"
Environment="CHROMA_PERSIST_DIR=/home/ec2-user/webapp/vectordb"
ExecStart=/home/ec2-user/.local/bin/uvicorn app:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SERVICE_EOF

# Reload and start service
sudo systemctl daemon-reload
sudo systemctl enable arxiv-webapp
sudo systemctl restart arxiv-webapp

# Check status
sleep 3
sudo systemctl status arxiv-webapp --no-pager || true
EOF

echo ""
echo "=== Webapp Deployed ==="
echo "Access at: http://$PUBLIC_IP:8000"
echo ""
echo "To setup HTTPS, run: ./setup-ssl.sh"
