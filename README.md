# Self-Hosted arXiv Assistant RAG

A self-hosted RAG (Retrieval-Augmented Generation) system for arXiv papers with daily email digests, web chat interface, and user authentication.

## Features

- **Daily Paper Digests**: Automated arXiv paper fetching with AI-powered summaries sent via email
- **RAG-based Q&A**: Chat interface to ask questions about papers using AWS Bedrock
- **Local Vector Database**: ChromaDB + sentence-transformers for semantic search (reduces API costs)
- **User Authentication**: Login/signup with PostgreSQL-backed user management
- **Secure HTTPS**: Nginx reverse proxy with Let's Encrypt SSL (supports DuckDNS for free domains)
- **Customizable Preferences**: Control paper count, score thresholds, and categories
- **One-Click Deployment**: Single script to deploy entire infrastructure

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                            AWS Cloud                                 │
├──────────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐               │
│  │  CloudWatch │───▶│   Lambda    │───▶│  DynamoDB   │               │
│  │  (Schedule) │    │  (Fetcher)  │    │  (Papers)   │               │
│  └─────────────┘    └──────┬──────┘    └──────┬──────┘               │
│                            │                  │                      │
│                            ▼                  │                      │
│                     ┌─────────────┐           │                      │
│                     │     SES     │           │                      │
│                     │   (Email)   │           │                      │
│                     └─────────────┘           │                      │
│                                               │                      │
│  ┌─────────────┐    ┌─────────────────────────┴────┐                 │
│  │  DuckDNS/   │───▶│          EC2                 │                 │
│  │  Route53    │    │  ┌─────────┐  ┌───────────┐  │  ┌──────────┐   │
│  │  (DNS/SSL)  │    │  │ FastAPI │  │  ChromaDB │  │─▶│ Bedrock  │   │
│  └─────────────┘    │  │ Webapp  │  │ (VectorDB)│  │  │  (LLM)   │   │
│                     │  └─────────┘  └───────────┘  │  └──────────┘   │
│                     └──────────┬───────────────────┘                 │
│                                │                                     │
│                         ┌──────▼──────┐                              │
│                         │     RDS     │                              │
│                         │ (PostgreSQL)│                              │
│                         └─────────────┘                              │
└──────────────────────────────────────────────────────────────────────┘
```

### Cost Optimization with Local Vector DB

The local ChromaDB reduces costs by:
- **No external vector DB service** (Pinecone, Weaviate = $70+/month)
- **Fewer Bedrock API calls** - embeddings generated locally with sentence-transformers
- **Faster searches** - no network latency for similarity queries

## Prerequisites

- AWS Account with appropriate permissions
- AWS CLI configured (`aws configure`)
- Domain name (optional, can use DuckDNS for free)
- Verified email in AWS SES

## Quick Start

### 1. Clone and Configure

```bash
git clone https://github.com/yourusername/self-arxiv-assistant-rag.git
cd self-arxiv-assistant-rag

# Copy and edit environment variables
cp .env.example .env
nano .env  # Edit with your values
```

### 2. Deploy Everything

```bash
# Make scripts executable
chmod +x deploy.sh infrastructure/*.sh

# Run full deployment
./deploy.sh
```

### 3. Access Your App

After deployment completes, you'll see:
```
Deployment complete!
Access your app at: https://your-domain.com
```

## Manual Setup

If you prefer step-by-step setup:

```bash
# 1. Set up AWS infrastructure
./infrastructure/setup-dynamodb.sh
./infrastructure/setup-rds.sh
./infrastructure/setup-ec2.sh
./infrastructure/setup-lambda.sh

# 2. Deploy webapp to EC2
./infrastructure/deploy-webapp.sh

# 3. Set up SSL (optional)
./infrastructure/setup-ssl.sh
```

## Configuration

### Environment Variables (.env)

```bash
# AWS Configuration
AWS_REGION=us-east-1
AWS_ACCOUNT_ID=your-account-id

# Database
DB_NAME=arxiv_users
DB_USER=arxiv_admin
DB_PASSWORD=your-secure-password

# Email
SES_SENDER_EMAIL=your-verified@email.com
RECIPIENT_EMAIL=recipient@email.com

# Bedrock Model
BEDROCK_MODEL_ID=anthropic.claude-3-sonnet-20240229-v1:0

# Domain (optional)
DOMAIN_NAME=your-domain.com
USE_DUCKDNS=false
DUCKDNS_TOKEN=your-token
DUCKDNS_DOMAIN=your-subdomain

# Paper Preferences
DEFAULT_MAX_PAPERS=10
DEFAULT_MIN_SCORE=7.0
ARXIV_CATEGORIES=cs.AI,cs.LG,cs.CL
```

### Customizing Paper Categories

Edit `ARXIV_CATEGORIES` in `.env` to change which arXiv categories to fetch:

- `cs.AI` - Artificial Intelligence
- `cs.LG` - Machine Learning
- `cs.CL` - Computation and Language
- `cs.CV` - Computer Vision
- `cs.NE` - Neural and Evolutionary Computing

See [arXiv taxonomy](https://arxiv.org/category_taxonomy) for full list.

## Project Structure

```
self-arxiv-assistant-rag/
├── README.md
├── deploy.sh                 # One-click deployment
├── .env.example              # Environment template
├── .gitignore
├── lambda/
│   ├── handler.py            # Paper fetcher Lambda
│   └── requirements.txt
├── webapp/
│   ├── app.py                # FastAPI application
│   ├── auth.py               # Authentication module
│   ├── vector_store.py       # Local ChromaDB vector store
│   ├── requirements.txt
│   └── templates/
│       ├── index.html        # Chat interface
│       └── login.html        # Login/signup page
├── infrastructure/
│   ├── setup-dynamodb.sh     # Create DynamoDB table
│   ├── setup-rds.sh          # Create PostgreSQL RDS
│   ├── setup-ec2.sh          # Launch EC2 instance
│   ├── setup-lambda.sh       # Deploy Lambda function
│   ├── deploy-webapp.sh      # Deploy webapp to EC2
│   └── setup-ssl.sh          # Configure SSL/HTTPS
└── config/
    ├── nginx.conf            # Nginx configuration
    └── systemd/
        └── arxiv-webapp.service
```

## Costs

Estimated monthly costs (varies by usage):

| Service | Free Tier | After Free Tier |
|---------|-----------|-----------------|
| EC2 (t3.micro) | 750 hrs/mo free | ~$8/mo |
| RDS (db.t3.micro) | 750 hrs/mo free | ~$15/mo |
| DynamoDB | 25GB free | ~$0.25/GB |
| Lambda | 1M requests free | ~$0.20/1M |
| SES | 62K emails free | $0.10/1K |
| Bedrock | Pay per token | ~$3-15/1M tokens |

**Total (within free tier): ~$0-5/month**

## Troubleshooting

### Common Issues

**Lambda not triggering:**
```bash
# Check CloudWatch logs
aws logs tail /aws/lambda/arxiv-paper-fetcher --follow
```

**Webapp not accessible:**
```bash
# SSH into EC2 and check service
ssh -i your-key.pem ec2-user@your-ip
sudo systemctl status arxiv-webapp
sudo journalctl -u arxiv-webapp -f
```

**Database connection failed:**
```bash
# Check RDS security group allows EC2 access
aws ec2 describe-security-groups --group-ids sg-xxx
```

### Logs

- **Lambda logs**: CloudWatch > Log groups > `/aws/lambda/arxiv-paper-fetcher`
- **Webapp logs**: `sudo journalctl -u arxiv-webapp -f`
- **Nginx logs**: `/var/log/nginx/error.log`

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## License

MIT License - see [LICENSE](LICENSE) for details.

## Acknowledgments

- [arXiv API](https://arxiv.org/help/api)
- [AWS Bedrock](https://aws.amazon.com/bedrock/)
- [FastAPI](https://fastapi.tiangolo.com/)
