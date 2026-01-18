#!/bin/bash
# Setup Lambda function for paper fetching

set -e

# Load environment variables
source ../.env 2>/dev/null || true

REGION="${AWS_REGION:-us-east-1}"
FUNCTION_NAME="arxiv-paper-fetcher"
ROLE_NAME="arxiv-lambda-role"

echo "=== Setting up Lambda Function ==="

# Create IAM role for Lambda
if ! aws iam get-role --role-name "$ROLE_NAME" 2>/dev/null; then
    echo "Creating IAM role for Lambda..."

    cat > /tmp/lambda-trust-policy.json << 'EOF'
{
    "Version": "2012-10-17",
    "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "lambda.amazonaws.com"},
        "Action": "sts:AssumeRole"
    }]
}
EOF

    aws iam create-role \
        --role-name "$ROLE_NAME" \
        --assume-role-policy-document file:///tmp/lambda-trust-policy.json

    # Attach policies
    aws iam attach-role-policy --role-name "$ROLE_NAME" \
        --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
    aws iam attach-role-policy --role-name "$ROLE_NAME" \
        --policy-arn arn:aws:iam::aws:policy/AmazonDynamoDBFullAccess
    aws iam attach-role-policy --role-name "$ROLE_NAME" \
        --policy-arn arn:aws:iam::aws:policy/AmazonSESFullAccess
    aws iam attach-role-policy --role-name "$ROLE_NAME" \
        --policy-arn arn:aws:iam::aws:policy/AmazonBedrockFullAccess

    echo "Waiting for IAM role propagation..."
    sleep 10
fi

ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)

# Package Lambda function
echo "Packaging Lambda function..."
cd ../lambda
zip -r /tmp/lambda-function.zip handler.py

# Check if function exists
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" 2>/dev/null; then
    echo "Updating existing Lambda function..."
    aws lambda update-function-code \
        --function-name "$FUNCTION_NAME" \
        --zip-file fileb:///tmp/lambda-function.zip \
        --region "$REGION"
else
    echo "Creating Lambda function..."
    aws lambda create-function \
        --function-name "$FUNCTION_NAME" \
        --runtime python3.11 \
        --role "$ROLE_ARN" \
        --handler handler.lambda_handler \
        --zip-file fileb:///tmp/lambda-function.zip \
        --timeout 300 \
        --memory-size 512 \
        --environment "Variables={
            DYNAMODB_TABLE=${DYNAMODB_TABLE:-arxiv-papers},
            SES_SENDER_EMAIL=${SES_SENDER_EMAIL},
            RECIPIENT_EMAIL=${RECIPIENT_EMAIL},
            BEDROCK_MODEL_ID=${BEDROCK_MODEL_ID:-anthropic.claude-3-sonnet-20240229-v1:0},
            ARXIV_CATEGORIES=${ARXIV_CATEGORIES:-cs.AI,cs.LG,cs.CL},
            DEFAULT_MAX_PAPERS=${DEFAULT_MAX_PAPERS:-10},
            DEFAULT_MIN_SCORE=${DEFAULT_MIN_SCORE:-7.0}
        }" \
        --region "$REGION"
fi

# Create CloudWatch Events rule for daily trigger
RULE_NAME="arxiv-daily-fetch"
SCHEDULE="${FETCH_SCHEDULE:-cron(0 8 * * ? *)}"

echo "Setting up daily schedule..."
aws events put-rule \
    --name "$RULE_NAME" \
    --schedule-expression "$SCHEDULE" \
    --state ENABLED \
    --region "$REGION"

# Add Lambda permission for CloudWatch Events
aws lambda add-permission \
    --function-name "$FUNCTION_NAME" \
    --statement-id "AllowCloudWatchEvents" \
    --action "lambda:InvokeFunction" \
    --principal events.amazonaws.com \
    --source-arn "arn:aws:events:$REGION:$(aws sts get-caller-identity --query 'Account' --output text):rule/$RULE_NAME" \
    --region "$REGION" 2>/dev/null || true

# Add target to rule
aws events put-targets \
    --rule "$RULE_NAME" \
    --targets "Id"="1","Arn"="arn:aws:lambda:$REGION:$(aws sts get-caller-identity --query 'Account' --output text):function:$FUNCTION_NAME" \
    --region "$REGION"

echo ""
echo "=== Lambda Setup Complete ==="
echo "Function: $FUNCTION_NAME"
echo "Schedule: $SCHEDULE (UTC)"
echo ""
echo "Test the function:"
echo "aws lambda invoke --function-name $FUNCTION_NAME --region $REGION /tmp/output.json && cat /tmp/output.json"
