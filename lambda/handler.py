"""Lambda handler for fetching and processing arXiv papers."""

import os
import json
import boto3
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import List, Dict, Any

# Configuration from environment
AWS_REGION = os.environ.get('AWS_REGION', 'us-east-1')
DYNAMODB_TABLE = os.environ.get('DYNAMODB_TABLE', 'arxiv-papers')
SES_SENDER_EMAIL = os.environ.get('SES_SENDER_EMAIL', '')
RECIPIENT_EMAIL = os.environ.get('RECIPIENT_EMAIL', '')
BEDROCK_MODEL_ID = os.environ.get('BEDROCK_MODEL_ID', 'anthropic.claude-3-sonnet-20240229-v1:0')
ARXIV_CATEGORIES = os.environ.get('ARXIV_CATEGORIES', 'cs.AI,cs.LG,cs.CL').split(',')
DEFAULT_MAX_PAPERS = int(os.environ.get('DEFAULT_MAX_PAPERS', '10'))
DEFAULT_MIN_SCORE = float(os.environ.get('DEFAULT_MIN_SCORE', '7.0'))

# AWS clients
dynamodb = boto3.resource('dynamodb', region_name=AWS_REGION)
bedrock = boto3.client('bedrock-runtime', region_name=AWS_REGION)
ses = boto3.client('ses', region_name=AWS_REGION)
papers_table = dynamodb.Table(DYNAMODB_TABLE)


def fetch_arxiv_papers(categories: List[str], max_results: int = 50) -> List[Dict]:
    """Fetch recent papers from arXiv API."""
    papers = []

    for category in categories:
        # Build arXiv API query
        base_url = 'http://export.arxiv.org/api/query'
        query = f'cat:{category.strip()}'
        url = f'{base_url}?search_query={query}&start=0&max_results={max_results}&sortBy=submittedDate&sortOrder=descending'

        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                xml_data = response.read().decode('utf-8')

            root = ET.fromstring(xml_data)
            ns = {'atom': 'http://www.w3.org/2005/Atom', 'arxiv': 'http://arxiv.org/schemas/atom'}

            for entry in root.findall('atom:entry', ns):
                arxiv_id = entry.find('atom:id', ns).text.split('/')[-1]

                # Skip if already processed today
                existing = papers_table.get_item(Key={'arxiv_id': arxiv_id}).get('Item')
                if existing and existing.get('processed_date') == datetime.now().strftime('%Y-%m-%d'):
                    continue

                paper = {
                    'arxiv_id': arxiv_id,
                    'title': entry.find('atom:title', ns).text.strip().replace('\n', ' '),
                    'abstract': entry.find('atom:summary', ns).text.strip(),
                    'authors': [a.find('atom:name', ns).text for a in entry.findall('atom:author', ns)],
                    'categories': [c.get('term') for c in entry.findall('atom:category', ns)],
                    'published': entry.find('atom:published', ns).text[:10],
                    'url': f'https://arxiv.org/abs/{arxiv_id}',
                }
                papers.append(paper)

        except Exception as e:
            print(f"Error fetching {category}: {e}")

    return papers


def score_paper(paper: Dict, bedrock_client) -> float:
    """Score paper relevance using LLM."""
    prompt = f"""Score this research paper from 1-10 based on:
- Technical innovation and novelty
- Practical applicability
- Clarity of contribution

Title: {paper['title']}
Abstract: {paper['abstract'][:1000]}

Return ONLY a number between 1 and 10."""

    try:
        body = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 50,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}]
        }

        response = bedrock_client.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps(body)
        )

        result = json.loads(response['body'].read())
        score_text = result['content'][0]['text'].strip()

        # Extract number from response
        import re
        numbers = re.findall(r'\d+\.?\d*', score_text)
        if numbers:
            return min(float(numbers[0]), 10.0)
        return 5.0

    except Exception as e:
        print(f"Scoring error: {e}")
        return 5.0


def summarize_paper(paper: Dict, detail_level: str = 'medium') -> str:
    """Generate summary using LLM."""

    length_guide = {
        'full': '3-4 detailed paragraphs',
        'medium': '2-3 paragraphs',
        'brief': '1-2 paragraphs',
        'minimal': '2-3 sentences'
    }

    prompt = f"""Summarize this research paper in {length_guide.get(detail_level, '2 paragraphs')}.

Structure your summary with these sections:
**Problem & Motivation**: What problem does this solve?
**Approach & Methodology**: How do they solve it?
**Results & Impact**: What are the key results?

Title: {paper['title']}
Abstract: {paper['abstract']}

Provide a technical but accessible summary."""

    try:
        body = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 1500,
            "temperature": 0.3,
            "messages": [{"role": "user", "content": prompt}]
        }

        response = bedrock.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps(body)
        )

        result = json.loads(response['body'].read())
        return result['content'][0]['text'].strip()

    except Exception as e:
        print(f"Summary error: {e}")
        return paper['abstract'][:500]


def get_detail_level(paper_count: int) -> str:
    """Determine summary detail based on paper count."""
    if paper_count <= 5:
        return 'full'
    elif paper_count <= 10:
        return 'medium'
    elif paper_count <= 20:
        return 'brief'
    else:
        return 'minimal'


def save_to_dynamodb(paper: Dict):
    """Save paper to DynamoDB."""
    paper['processed_date'] = datetime.now().strftime('%Y-%m-%d')
    paper['timestamp'] = datetime.now().isoformat()

    # Convert floats for DynamoDB
    if 'score' in paper:
        paper['score'] = str(paper['score'])

    papers_table.put_item(Item=paper)


def send_email_digest(papers: List[Dict], recipient: str):
    """Send email digest with paper summaries."""
    if not papers:
        return

    # Build HTML email
    html_content = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; }}
            .paper {{ background: #f8f9fa; border-radius: 8px; padding: 20px; margin-bottom: 20px; }}
            .paper h2 {{ color: #1e3a5f; margin-top: 0; font-size: 18px; }}
            .meta {{ color: #666; font-size: 14px; margin-bottom: 10px; }}
            .summary {{ line-height: 1.6; }}
            .score {{ background: #3b82f6; color: white; padding: 4px 8px; border-radius: 4px; font-size: 12px; }}
            a {{ color: #2563eb; }}
        </style>
    </head>
    <body>
        <h1>arXiv Daily Digest - {datetime.now().strftime('%B %d, %Y')}</h1>
        <p>Found {len(papers)} interesting papers today.</p>
    """

    for paper in papers:
        score = paper.get('score', 'N/A')
        html_content += f"""
        <div class="paper">
            <h2><a href="{paper['url']}">{paper['title']}</a></h2>
            <div class="meta">
                <span class="score">Score: {score}</span>
                | Authors: {', '.join(paper['authors'][:3])}
                | {paper['published']}
            </div>
            <div class="summary">{paper.get('summary', paper['abstract'][:500])}</div>
        </div>
        """

    html_content += """
        <p style="color: #666; font-size: 12px; margin-top: 30px;">
            Generated by arXiv Assistant RAG
        </p>
    </body>
    </html>
    """

    try:
        ses.send_email(
            Source=SES_SENDER_EMAIL,
            Destination={'ToAddresses': [recipient]},
            Message={
                'Subject': {'Data': f'arXiv Digest: {len(papers)} papers - {datetime.now().strftime("%b %d")}'},
                'Body': {'Html': {'Data': html_content}}
            }
        )
        print(f"Email sent to {recipient}")
    except Exception as e:
        print(f"Email error: {e}")


def lambda_handler(event, context):
    """Main Lambda handler."""
    print(f"Starting arXiv paper fetch at {datetime.now()}")

    # Get configuration
    max_papers = event.get('max_papers', DEFAULT_MAX_PAPERS)
    min_score = event.get('min_score', DEFAULT_MIN_SCORE)
    recipient = event.get('recipient_email', RECIPIENT_EMAIL)

    # Fetch papers
    papers = fetch_arxiv_papers(ARXIV_CATEGORIES, max_results=100)
    print(f"Fetched {len(papers)} raw papers")

    # Score papers
    scored_papers = []
    for paper in papers:
        score = score_paper(paper, bedrock)
        paper['score'] = score
        if score >= min_score:
            scored_papers.append(paper)

    # Sort by score and limit
    scored_papers.sort(key=lambda x: x['score'], reverse=True)
    top_papers = scored_papers[:max_papers]
    print(f"Selected {len(top_papers)} papers with score >= {min_score}")

    # Determine detail level based on count
    detail_level = get_detail_level(len(top_papers))

    # Summarize papers
    for paper in top_papers:
        paper['summary'] = summarize_paper(paper, detail_level)
        save_to_dynamodb(paper)

    # Send email digest
    if recipient:
        send_email_digest(top_papers, recipient)

    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': f'Processed {len(top_papers)} papers',
            'papers': [p['arxiv_id'] for p in top_papers]
        })
    }
