#!/bin/bash
# Setup RDS PostgreSQL for user authentication

set -e

# Load environment variables
source ../.env 2>/dev/null || true

REGION="${AWS_REGION:-us-east-1}"
DB_INSTANCE_ID="arxiv-users-db"
DB_NAME="${DB_NAME:-arxiv_users}"
DB_USER="${DB_USER:-arxiv_admin}"
DB_PASSWORD="${DB_PASSWORD}"

if [ -z "$DB_PASSWORD" ]; then
    echo "ERROR: DB_PASSWORD must be set in .env"
    exit 1
fi

echo "=== Setting up RDS PostgreSQL ==="

# Check if instance exists
if aws rds describe-db-instances --db-instance-identifier "$DB_INSTANCE_ID" --region "$REGION" 2>/dev/null; then
    echo "RDS instance $DB_INSTANCE_ID already exists"
    ENDPOINT=$(aws rds describe-db-instances --db-instance-identifier "$DB_INSTANCE_ID" --region "$REGION" \
        --query 'DBInstances[0].Endpoint.Address' --output text)
    echo "Endpoint: $ENDPOINT"
    exit 0
fi

# Get default VPC
VPC_ID=$(aws ec2 describe-vpcs --filters "Name=isDefault,Values=true" --region "$REGION" \
    --query 'Vpcs[0].VpcId' --output text)
echo "Using VPC: $VPC_ID"

# Create security group for RDS
SG_NAME="arxiv-rds-sg"
SG_ID=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=$SG_NAME" --region "$REGION" \
    --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || echo "")

if [ -z "$SG_ID" ] || [ "$SG_ID" == "None" ]; then
    echo "Creating security group..."
    SG_ID=$(aws ec2 create-security-group \
        --group-name "$SG_NAME" \
        --description "Security group for arXiv RDS" \
        --vpc-id "$VPC_ID" \
        --region "$REGION" \
        --query 'GroupId' --output text)

    # Allow PostgreSQL from VPC CIDR
    VPC_CIDR=$(aws ec2 describe-vpcs --vpc-ids "$VPC_ID" --region "$REGION" \
        --query 'Vpcs[0].CidrBlock' --output text)

    aws ec2 authorize-security-group-ingress \
        --group-id "$SG_ID" \
        --protocol tcp \
        --port 5432 \
        --cidr "$VPC_CIDR" \
        --region "$REGION"
fi
echo "Security group: $SG_ID"

# Get subnets
SUBNETS=$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC_ID" --region "$REGION" \
    --query 'Subnets[*].SubnetId' --output text | tr '\t' ',')

# Create DB subnet group
SUBNET_GROUP="arxiv-db-subnet-group"
aws rds describe-db-subnet-groups --db-subnet-group-name "$SUBNET_GROUP" --region "$REGION" 2>/dev/null || \
aws rds create-db-subnet-group \
    --db-subnet-group-name "$SUBNET_GROUP" \
    --db-subnet-group-description "Subnet group for arXiv RDS" \
    --subnet-ids $(echo $SUBNETS | tr ',' ' ') \
    --region "$REGION"

# Create RDS instance
echo "Creating RDS instance (this may take several minutes)..."
aws rds create-db-instance \
    --db-instance-identifier "$DB_INSTANCE_ID" \
    --db-instance-class db.t3.micro \
    --engine postgres \
    --engine-version "15" \
    --master-username "$DB_USER" \
    --master-user-password "$DB_PASSWORD" \
    --db-name "$DB_NAME" \
    --allocated-storage 20 \
    --vpc-security-group-ids "$SG_ID" \
    --db-subnet-group-name "$SUBNET_GROUP" \
    --no-publicly-accessible \
    --backup-retention-period 7 \
    --region "$REGION"

echo "Waiting for RDS instance to be available..."
aws rds wait db-instance-available --db-instance-identifier "$DB_INSTANCE_ID" --region "$REGION"

ENDPOINT=$(aws rds describe-db-instances --db-instance-identifier "$DB_INSTANCE_ID" --region "$REGION" \
    --query 'DBInstances[0].Endpoint.Address' --output text)

echo ""
echo "=== RDS Setup Complete ==="
echo "Endpoint: $ENDPOINT"
echo "Database: $DB_NAME"
echo "Username: $DB_USER"
echo ""
echo "Update your .env file with:"
echo "DB_HOST=$ENDPOINT"
