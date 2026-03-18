import sqlite3
import logging

DATABASE = 'posts.db'

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            platform TEXT NOT NULL,
            schedule_time TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
        )
    ''')
    conn.commit()
    conn.close()
    logging.info("Database initialized.")

def add_post(content, platform, schedule_time):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO posts (content, platform, schedule_time, status)
        VALUES (?, ?, ?, 'pending')
    ''', (content, platform, schedule_time))
    post_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return post_id

def get_pending_posts(current_time):
    conn = get_db_connection()
    posts = conn.execute('''
        SELECT * FROM posts 
        WHERE status = 'pending' AND schedule_time <= ?
    ''', (current_time,)).fetchall()
    conn.close()
    return posts

def update_post_status(post_id, status):
    conn = get_db_connection()
    conn.execute('''
        UPDATE posts SET status = ? WHERE id = ?
    ''', (status, post_id))
    conn.commit()
    conn.close()

def get_all_posts(limit=50):
    conn = get_db_connection()
    posts = conn.execute('''
        SELECT * FROM posts 
        ORDER BY schedule_time DESC
        LIMIT ?
    ''', (limit,)).fetchall()
    conn.close()
    return posts

def get_stats():
    conn = get_db_connection()
    stats = conn.execute('''
        SELECT 
            COUNT(*) as total,
            SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) as pending,
            SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) as published,
            SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed
        FROM posts
    ''').fetchone()
    conn.close()
    return {
        "total": stats['total'],
        "pending": stats['pending'] or 0,
        "published": stats['published'] or 0,
        "failed": stats['failed'] or 0
    }

def delete_post(post_id):
    conn = get_db_connection()
    conn.execute('DELETE FROM posts WHERE id = ?', (post_id,))
    conn.commit()
    conn.close()
