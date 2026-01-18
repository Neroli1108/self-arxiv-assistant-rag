#!/bin/bash
#===============================================================================
# Self-Hosted arXiv Assistant RAG - One-Click Deployment
#===============================================================================
#
# This script deploys the complete arXiv Assistant infrastructure:
# - DynamoDB table for paper storage
# - RDS PostgreSQL for user authentication
# - EC2 instance for webapp hosting
# - Lambda function for daily paper fetching
# - SSL/HTTPS configuration (optional)
#
# Prerequisites:
# - AWS CLI configured with appropriate credentials
# - .env file configured (copy from .env.example)
#
# Usage:
#   ./deploy.sh           # Full deployment
#   ./deploy.sh --webapp  # Deploy webapp only (update code)
#   ./deploy.sh --ssl     # Setup SSL only
#
#===============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."

    # Check AWS CLI
    if ! command -v aws &> /dev/null; then
        log_error "AWS CLI not found. Please install it first."
        exit 1
    fi

    # Check AWS credentials
    if ! aws sts get-caller-identity &> /dev/null; then
        log_error "AWS credentials not configured. Run 'aws configure' first."
        exit 1
    fi

    # Check .env file
    if [ ! -f ".env" ]; then
        log_error ".env file not found. Copy from .env.example and configure."
        log_info "cp .env.example .env && nano .env"
        exit 1
    fi

    log_info "Prerequisites OK"
}

# Load environment
load_env() {
    log_info "Loading environment variables..."
    set -a
    source .env
    set +a

    # Validate required variables
    if [ -z "$DB_PASSWORD" ]; then
        log_error "DB_PASSWORD not set in .env"
        exit 1
    fi
}

# Setup DynamoDB
setup_dynamodb() {
    log_info "Setting up DynamoDB..."
    cd infrastructure
    chmod +x setup-dynamodb.sh
    ./setup-dynamodb.sh
    cd ..
}

# Setup RDS
setup_rds() {
    log_info "Setting up RDS PostgreSQL..."
    cd infrastructure
    chmod +x setup-rds.sh
    ./setup-rds.sh
    cd ..
}

# Setup EC2
setup_ec2() {
    log_info "Setting up EC2 instance..."
    cd infrastructure
    chmod +x setup-ec2.sh
    ./setup-ec2.sh
    cd ..
}

# Setup Lambda
setup_lambda() {
    log_info "Setting up Lambda function..."
    cd infrastructure
    chmod +x setup-lambda.sh
    ./setup-lambda.sh
    cd ..
}

# Deploy webapp
deploy_webapp() {
    log_info "Deploying webapp to EC2..."
    cd infrastructure
    chmod +x deploy-webapp.sh
    ./deploy-webapp.sh
    cd ..
}

# Setup SSL
setup_ssl() {
    log_info "Setting up SSL/HTTPS..."
    cd infrastructure
    chmod +x setup-ssl.sh
    ./setup-ssl.sh
    cd ..
}

# Full deployment
full_deploy() {
    echo ""
    echo "=============================================="
    echo "  arXiv Assistant RAG - Full Deployment"
    echo "=============================================="
    echo ""

    check_prerequisites
    load_env

    log_info "Starting full deployment..."
    echo ""

    # Step 1: DynamoDB
    echo "Step 1/5: DynamoDB"
    setup_dynamodb
    echo ""

    # Step 2: RDS (runs in background, takes time)
    echo "Step 2/5: RDS PostgreSQL"
    setup_rds
    echo ""

    # Step 3: EC2
    echo "Step 3/5: EC2 Instance"
    setup_ec2
    echo ""

    # Wait for EC2 to be ready
    log_info "Waiting for EC2 initialization (60 seconds)..."
    sleep 60

    # Step 4: Deploy webapp
    echo "Step 4/5: Deploy Webapp"
    deploy_webapp
    echo ""

    # Step 5: Lambda
    echo "Step 5/5: Lambda Function"
    setup_lambda
    echo ""

    # Get final URL
    REGION="${AWS_REGION:-us-east-1}"
    PUBLIC_IP=$(aws ec2 describe-instances \
        --filters "Name=tag:Name,Values=arxiv-assistant-webapp" "Name=instance-state-name,Values=running" \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text --region "$REGION")

    echo ""
    echo "=============================================="
    echo "  Deployment Complete!"
    echo "=============================================="
    echo ""
    echo "Webapp URL: http://$PUBLIC_IP:8000"
    echo ""
    echo "Next steps:"
    echo "  1. Verify SES email: aws ses verify-email-identity --email-address YOUR_EMAIL"
    echo "  2. For HTTPS: ./deploy.sh --ssl"
    echo "  3. Test Lambda: aws lambda invoke --function-name arxiv-paper-fetcher /tmp/out.json"
    echo ""
}

# Parse arguments
case "${1:-}" in
    --webapp)
        check_prerequisites
        load_env
        deploy_webapp
        ;;
    --ssl)
        check_prerequisites
        load_env
        setup_ssl
        ;;
    --lambda)
        check_prerequisites
        load_env
        setup_lambda
        ;;
    --help|-h)
        echo "Usage: $0 [option]"
        echo ""
        echo "Options:"
        echo "  (none)      Full deployment"
        echo "  --webapp    Deploy webapp only"
        echo "  --ssl       Setup SSL/HTTPS only"
        echo "  --lambda    Deploy Lambda only"
        echo "  --help      Show this help"
        ;;
    *)
        full_deploy
        ;;
esac
