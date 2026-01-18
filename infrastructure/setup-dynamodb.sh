#!/bin/bash
# Setup DynamoDB table for arXiv papers

set -e

# Load environment variables
source ../.env 2>/dev/null || true

TABLE_NAME="${DYNAMODB_TABLE:-arxiv-papers}"
REGION="${AWS_REGION:-us-east-1}"

echo "=== Creating DynamoDB table: $TABLE_NAME ==="

# Check if table exists
if aws dynamodb describe-table --table-name "$TABLE_NAME" --region "$REGION" 2>/dev/null; then
    echo "Table $TABLE_NAME already exists"
    exit 0
fi

# Create table
aws dynamodb create-table \
    --table-name "$TABLE_NAME" \
    --attribute-definitions \
        AttributeName=arxiv_id,AttributeType=S \
    --key-schema \
        AttributeName=arxiv_id,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST \
    --region "$REGION"

echo "Waiting for table to be active..."
aws dynamodb wait table-exists --table-name "$TABLE_NAME" --region "$REGION"

echo "DynamoDB table $TABLE_NAME created successfully!"
