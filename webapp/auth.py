"""User authentication module with PostgreSQL."""

import os
import hashlib
import secrets
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

# Database configuration from environment
DB_HOST = os.environ.get('DB_HOST', 'localhost')
DB_PORT = os.environ.get('DB_PORT', '5432')
DB_NAME = os.environ.get('DB_NAME', 'arxiv_users')
DB_USER = os.environ.get('DB_USER', 'postgres')
DB_PASSWORD = os.environ.get('DB_PASSWORD', '')

# Session storage (in-memory for simplicity, use Redis in production)
sessions: Dict[str, Dict[str, Any]] = {}


def get_db_connection():
    """Get database connection."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        cursor_factory=RealDictCursor
    )


def init_database():
    """Initialize database tables."""
    conn = get_db_connection()
    cur = conn.cursor()

    # Create users table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email VARCHAR(255) UNIQUE NOT NULL,
            username VARCHAR(100) UNIQUE NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            salt VARCHAR(64) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE
        )
    """)

    # Create user preferences table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            max_papers INTEGER DEFAULT 10,
            min_score FLOAT DEFAULT 7.0,
            categories TEXT DEFAULT 'cs.AI,cs.LG',
            research_interests TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Create chat history table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_history (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            message TEXT NOT NULL,
            response TEXT,
            sources TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    cur.close()
    conn.close()
    print("Database initialized successfully")


def hash_password(password: str, salt: str = None) -> tuple:
    """Hash password with salt."""
    if salt is None:
        salt = secrets.token_hex(32)
    password_hash = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('utf-8'),
        100000
    ).hex()
    return password_hash, salt


def create_user(email: str, username: str, password: str) -> Dict[str, Any]:
    """Create a new user."""
    password_hash, salt = hash_password(password)

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO users (email, username, password_hash, salt)
            VALUES (%s, %s, %s, %s)
            RETURNING id, email, username, created_at
        """, (email, username, password_hash, salt))

        user = dict(cur.fetchone())

        # Create default preferences
        cur.execute("""
            INSERT INTO user_preferences (user_id)
            VALUES (%s)
        """, (user['id'],))

        conn.commit()
        return {"success": True, "user": user}

    except psycopg2.IntegrityError as e:
        conn.rollback()
        if 'email' in str(e):
            return {"success": False, "error": "Email already registered"}
        elif 'username' in str(e):
            return {"success": False, "error": "Username already taken"}
        return {"success": False, "error": str(e)}
    finally:
        cur.close()
        conn.close()


def authenticate_user(email: str, password: str) -> Dict[str, Any]:
    """Authenticate user and return session token."""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT id, email, username, password_hash, salt, is_active
            FROM users WHERE email = %s
        """, (email,))

        user = cur.fetchone()

        if not user:
            return {"success": False, "error": "User not found"}

        if not user['is_active']:
            return {"success": False, "error": "Account is disabled"}

        # Verify password
        password_hash, _ = hash_password(password, user['salt'])
        if password_hash != user['password_hash']:
            return {"success": False, "error": "Invalid password"}

        # Update last login
        cur.execute("""
            UPDATE users SET last_login = CURRENT_TIMESTAMP
            WHERE id = %s
        """, (user['id'],))
        conn.commit()

        # Create session
        session_token = secrets.token_urlsafe(32)
        sessions[session_token] = {
            "user_id": user['id'],
            "email": user['email'],
            "username": user['username'],
            "created_at": datetime.now(),
            "expires_at": datetime.now() + timedelta(days=7)
        }

        return {
            "success": True,
            "token": session_token,
            "user": {
                "id": user['id'],
                "email": user['email'],
                "username": user['username']
            }
        }

    finally:
        cur.close()
        conn.close()


def validate_session(token: str) -> Optional[Dict[str, Any]]:
    """Validate session token and return user info."""
    if token not in sessions:
        return None

    session = sessions[token]

    if datetime.now() > session['expires_at']:
        del sessions[token]
        return None

    return {
        "user_id": session['user_id'],
        "email": session['email'],
        "username": session['username']
    }


def logout(token: str) -> bool:
    """Invalidate session."""
    if token in sessions:
        del sessions[token]
        return True
    return False


def get_user_preferences(user_id: int) -> Dict[str, Any]:
    """Get user preferences."""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT max_papers, min_score, categories, research_interests
            FROM user_preferences WHERE user_id = %s
        """, (user_id,))

        prefs = cur.fetchone()
        return dict(prefs) if prefs else {}

    finally:
        cur.close()
        conn.close()


def update_user_preferences(user_id: int, preferences: Dict[str, Any]) -> bool:
    """Update user preferences."""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        updates = []
        values = []

        for key in ['max_papers', 'min_score', 'categories', 'research_interests']:
            if key in preferences:
                updates.append(f"{key} = %s")
                values.append(preferences[key])

        if not updates:
            return False

        updates.append("updated_at = CURRENT_TIMESTAMP")
        values.append(user_id)

        cur.execute(f"""
            UPDATE user_preferences
            SET {', '.join(updates)}
            WHERE user_id = %s
        """, values)

        conn.commit()
        return True

    finally:
        cur.close()
        conn.close()


def save_chat_history(user_id: int, message: str, response: str, sources: str):
    """Save chat message to history."""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO chat_history (user_id, message, response, sources)
            VALUES (%s, %s, %s, %s)
        """, (user_id, message, response, sources))
        conn.commit()

    finally:
        cur.close()
        conn.close()


def get_chat_history(user_id: int, limit: int = 50) -> list:
    """Get user's chat history."""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT message, response, sources, created_at
            FROM chat_history
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT %s
        """, (user_id, limit))

        return [dict(row) for row in cur.fetchall()]

    finally:
        cur.close()
        conn.close()
