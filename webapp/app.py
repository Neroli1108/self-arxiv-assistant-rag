"""FastAPI Web Application for arXiv RAG Q&A with User Authentication."""

import os
import json
import re
from typing import Optional, List
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException, Cookie, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import boto3

# Import auth module
from auth import (
    create_user, authenticate_user, validate_session, logout as auth_logout,
    init_database
)

# Import vector store
from vector_store import get_vector_store, search_papers as vector_search

# Configuration from environment
AWS_REGION = os.environ.get('AWS_REGION', 'us-east-1')
DYNAMODB_TABLE = os.environ.get('DYNAMODB_TABLE', 'arxiv-papers')
BEDROCK_MODEL_ID = os.environ.get('BEDROCK_MODEL_ID', 'anthropic.claude-3-sonnet-20240229-v1:0')
VECTOR_DB_TYPE = os.environ.get('VECTOR_DB_TYPE', 'local')  # 'local' or 'bedrock'

app = FastAPI(title="arXiv Assistant", description="RAG-based Q&A for arXiv papers")

# Templates
templates = Jinja2Templates(directory="templates")

# AWS clients
bedrock = boto3.client('bedrock-runtime', region_name=AWS_REGION)
dynamodb = boto3.resource('dynamodb', region_name=AWS_REGION)
papers_table = dynamodb.Table(DYNAMODB_TABLE)

# Paper cache (for keyword fallback)
paper_cache = []

# In-memory chat histories (for session)
user_chat_histories = {}


# ============== Models ==============

class SignupRequest(BaseModel):
    email: str
    username: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    message: str
    clear_history: bool = False


class ChatResponse(BaseModel):
    answer: str
    sources: List[dict]
    papers_count: int
    greeting: Optional[str] = None


# ============== Helper Functions ==============

def get_greeting(username: str) -> str:
    """Generate personalized greeting based on time of day."""
    hour = datetime.now().hour
    if hour < 12:
        time_greeting = "Good morning"
    elif hour < 17:
        time_greeting = "Good afternoon"
    else:
        time_greeting = "Good evening"

    greeting = f"""**{time_greeting}, {username}!**

I'm your **arXiv Research Assistant**. I can help you with:

- **Search & discover** recent AI/ML papers from arXiv
- **Explain concepts** from research papers in detail
- **Compare approaches** across different papers
- **Summarize findings** and key contributions
- **Answer questions** about specific papers or topics

What would you like to explore today?"""

    return greeting


# ============== Paper Functions ==============

def load_papers_from_dynamodb():
    """Load papers from DynamoDB into cache and vector store."""
    global paper_cache
    try:
        response = papers_table.scan(Limit=500)
        paper_cache = response.get('Items', [])
        print(f"Loaded {len(paper_cache)} papers from DynamoDB")

        # Add to vector store if using local
        if VECTOR_DB_TYPE == 'local' and paper_cache:
            vector_store = get_vector_store()
            added = vector_store.add_papers(paper_cache)
            print(f"Added {added} new papers to vector store")

    except Exception as e:
        print(f"Error loading papers: {e}")
        paper_cache = []


def search_papers_keyword(query: str, n_results: int = 5) -> List[dict]:
    """Simple keyword-based search (fallback)."""
    query_lower = query.lower()
    scored_papers = []

    for paper in paper_cache:
        title = paper.get('title', '').lower()
        abstract = paper.get('abstract', '').lower()
        summary = paper.get('summary', '').lower()

        score = 0
        for word in query_lower.split():
            if len(word) > 3:
                if word in title:
                    score += 3
                if word in abstract:
                    score += 2
                if word in summary:
                    score += 1

        if score > 0:
            scored_papers.append((score, paper))

    scored_papers.sort(key=lambda x: x[0], reverse=True)
    return [p[1] for p in scored_papers[:n_results]]


def search_papers(query: str, n_results: int = 5) -> List[dict]:
    """Search for relevant papers using vector similarity or keyword fallback."""
    if VECTOR_DB_TYPE == 'local':
        try:
            results = vector_search(query, n_results)
            if results:
                # Enrich with full paper data from cache
                enriched = []
                for r in results:
                    arxiv_id = r.get('arxiv_id', '')
                    # Find full paper in cache
                    full_paper = next(
                        (p for p in paper_cache if p.get('arxiv_id') == arxiv_id),
                        r
                    )
                    enriched.append(full_paper)
                return enriched
        except Exception as e:
            print(f"Vector search failed, using keyword fallback: {e}")

    # Fallback to keyword search
    return search_papers_keyword(query, n_results)


def invoke_bedrock(prompt: str, system: str = None) -> str:
    """Invoke LLM via Bedrock."""
    try:
        # Determine model type and format request accordingly
        if 'anthropic' in BEDROCK_MODEL_ID:
            # Claude format
            body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 2048,
                "temperature": 0.3,
                "messages": [{"role": "user", "content": prompt}]
            }
            if system:
                body["system"] = system

        elif 'openai' in BEDROCK_MODEL_ID or 'gpt' in BEDROCK_MODEL_ID:
            # OpenAI format
            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})
            body = {
                "messages": messages,
                "max_tokens": 2048,
                "temperature": 0.3,
            }

        else:
            # Generic format
            body = {
                "inputText": f"{system}\n\n{prompt}" if system else prompt,
                "textGenerationConfig": {
                    "maxTokenCount": 2048,
                    "temperature": 0.3,
                }
            }

        response = bedrock.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps(body)
        )

        result = json.loads(response['body'].read())

        # Parse response based on model type
        if 'content' in result:
            # Claude format
            content = result['content'][0]['text']
        elif 'choices' in result:
            # OpenAI format
            content = result['choices'][0]['message']['content']
        elif 'results' in result:
            # Titan format
            content = result['results'][0]['outputText']
        else:
            content = str(result)

        # Clean up any reasoning tags
        content = re.sub(r'<reasoning>.*?</reasoning>\s*', '', content, flags=re.DOTALL)
        return content.strip()

    except Exception as e:
        print(f"Bedrock error: {e}")
        raise


def ask_with_rag(question: str, user_id: str = None) -> dict:
    """Answer question using RAG."""
    # Get user's chat history
    chat_history = user_chat_histories.get(user_id, []) if user_id else []

    # Search for relevant papers
    relevant_papers = search_papers(question, n_results=5)

    context_parts = []
    sources = []

    for i, paper in enumerate(relevant_papers, 1):
        context_parts.append(f"""
--- Paper {i} ---
ArXiv ID: {paper.get('arxiv_id', 'N/A')}
Title: {paper.get('title', 'N/A')}
Authors: {', '.join(paper.get('authors', [])[:3])}

Abstract: {paper.get('abstract', '')[:500]}

Summary: {paper.get('summary', '')[:800]}
""")
        sources.append({
            'arxiv_id': paper.get('arxiv_id', ''),
            'title': paper.get('title', ''),
            'url': f"https://arxiv.org/abs/{paper.get('arxiv_id', '')}",
        })

    context = "\n".join(context_parts) if context_parts else "No relevant papers found."

    # Build history context
    history_text = ""
    if chat_history:
        history_parts = []
        for msg in chat_history[-4:]:
            role = "Human" if msg['role'] == 'user' else "Assistant"
            history_parts.append(f"{role}: {msg['content'][:200]}")
        history_text = "Previous conversation:\n" + "\n".join(history_parts) + "\n\n"

    system_prompt = """You are an expert AI research assistant with access to arXiv papers on ML, AI, and systems.

Your role:
1. Answer questions based on the provided paper context
2. Cite specific papers by their arXiv ID when relevant
3. Provide technical details and insights
4. Compare different approaches when applicable
5. Be honest if the context doesn't contain enough information

Format your response with clear structure using markdown."""

    prompt = f"""Context from relevant papers:
{context}

{history_text}Current question: {question}

Provide a helpful, technically accurate answer based on the papers above."""

    answer = invoke_bedrock(prompt, system=system_prompt)

    # Update user's chat history
    if user_id:
        if user_id not in user_chat_histories:
            user_chat_histories[user_id] = []
        user_chat_histories[user_id].append({"role": "user", "content": question})
        user_chat_histories[user_id].append({"role": "assistant", "content": answer})

    # Get paper count from vector store or cache
    if VECTOR_DB_TYPE == 'local':
        papers_count = get_vector_store().count()
    else:
        papers_count = len(paper_cache)

    return {
        "answer": answer,
        "sources": sources,
        "papers_count": papers_count,
    }


# ============== Routes ==============

@app.on_event("startup")
async def startup_event():
    """Load papers and initialize database on startup."""
    load_papers_from_dynamodb()
    try:
        init_database()
        print("Database initialized successfully")
    except Exception as e:
        print(f"Warning: Could not initialize database: {e}")


@app.get("/", response_class=HTMLResponse)
async def home(request: Request, session: Optional[str] = Cookie(None)):
    """Serve the main page."""
    user = validate_session(session) if session else None

    # Get paper count
    if VECTOR_DB_TYPE == 'local':
        papers_count = get_vector_store().count()
    else:
        papers_count = len(paper_cache)

    return templates.TemplateResponse("index.html", {
        "request": request,
        "papers_count": papers_count,
        "user": user,
        "greeting": get_greeting(user['username']) if user else None,
    })


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Serve login page."""
    return templates.TemplateResponse("login.html", {"request": request})


@app.post("/api/signup")
async def signup(req: SignupRequest, response: Response):
    """Handle user signup."""
    email = req.email.lower().strip()
    username = req.username.strip()

    result = create_user(email, username, req.password)

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["error"])

    # Authenticate to get session token
    auth_result = authenticate_user(email, req.password)
    if auth_result["success"]:
        response.set_cookie(
            key="session",
            value=auth_result["token"],
            httponly=True,
            max_age=7*24*60*60,
            secure=True,
            samesite="lax"
        )

    return {"success": True, "username": username}


@app.post("/api/login")
async def login(req: LoginRequest, response: Response):
    """Handle user login."""
    email = req.email.lower().strip()

    result = authenticate_user(email, req.password)

    if not result["success"]:
        raise HTTPException(status_code=401, detail=result["error"])

    response.set_cookie(
        key="session",
        value=result["token"],
        httponly=True,
        max_age=7*24*60*60,
        secure=True,
        samesite="lax"
    )

    return {"success": True, "username": result["user"]["username"]}


@app.post("/api/logout")
async def logout(response: Response, session: Optional[str] = Cookie(None)):
    """Handle logout."""
    if session:
        auth_logout(session)
    response.delete_cookie("session")
    return {"success": True}


@app.get("/api/me")
async def get_me(session: Optional[str] = Cookie(None)):
    """Get current user info."""
    user = validate_session(session) if session else None
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {
        "username": user['username'],
        "email": user['email'],
        "greeting": get_greeting(user['username'])
    }


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, session: Optional[str] = Cookie(None)):
    """Handle chat messages."""
    user = validate_session(session) if session else None
    user_id = user['user_id'] if user else None

    # Get paper count
    if VECTOR_DB_TYPE == 'local':
        papers_count = get_vector_store().count()
    else:
        papers_count = len(paper_cache)

    if req.clear_history:
        if user_id and user_id in user_chat_histories:
            user_chat_histories[user_id] = []
        return ChatResponse(
            answer="Chat history cleared. How can I help you?",
            sources=[],
            papers_count=papers_count,
            greeting=get_greeting(user['username']) if user else None
        )

    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    try:
        result = ask_with_rag(req.message, user_id)
        return ChatResponse(
            answer=result["answer"],
            sources=result["sources"],
            papers_count=result["papers_count"],
            greeting=None
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/reload-papers")
async def reload_papers():
    """Reload papers from DynamoDB."""
    load_papers_from_dynamodb()

    if VECTOR_DB_TYPE == 'local':
        papers_count = get_vector_store().count()
    else:
        papers_count = len(paper_cache)

    return {"message": f"Loaded {papers_count} papers"}


@app.get("/health")
async def health():
    """Health check endpoint."""
    if VECTOR_DB_TYPE == 'local':
        papers_count = get_vector_store().count()
    else:
        papers_count = len(paper_cache)

    return {"status": "healthy", "papers": papers_count, "vector_db": VECTOR_DB_TYPE}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
