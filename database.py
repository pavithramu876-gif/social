import os
import logging
from datetime import datetime, timezone
from pymongo import MongoClient, ASCENDING, DESCENDING
from bson import ObjectId
from dotenv import load_dotenv
from cryptography.fernet import Fernet


env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(env_path, override=True)

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = os.getenv("MONGO_DB_NAME", "social_media_scheduler")

# ==========================================
# ENCRYPTION SETUP
# ==========================================

_ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
if _ENCRYPTION_KEY:
    _fernet = Fernet(_ENCRYPTION_KEY.encode())
    logging.info("Credential encryption initialized from ENCRYPTION_KEY.")
else:
    # Auto-generate a runtime key as a fallback (tokens won't persist across restarts)
    _runtime_key = Fernet.generate_key()
    _fernet = Fernet(_runtime_key)
    logging.warning(
        "ENCRYPTION_KEY not set in .env — using a random runtime key. "
        "Stored credentials will be unreadable after restart. "
        "Set ENCRYPTION_KEY in your .env file."
    )

def _encrypt_val(plaintext: str) -> str:
    """Encrypt a string value using Fernet symmetric encryption."""
    if not plaintext:
        return plaintext
    return _fernet.encrypt(plaintext.encode()).decode()

def _decrypt_val(ciphertext: str) -> str:
    """Decrypt a Fernet-encrypted string. Returns original if not encrypted."""
    if not ciphertext:
        return ciphertext
    try:
        return _fernet.decrypt(ciphertext.encode()).decode()
    except Exception:
        # Fallback: value may be a legacy unencrypted token
        logging.warning("Could not decrypt value — returning as-is (may be legacy plaintext token).")
        return ciphertext

_client = None

def get_db():
    global _client
    if _client is None:
        _client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    return _client[DB_NAME]

def init_db():
    """Initialize MongoDB collections and indexes"""
    try:
        db = get_db()
        
        # Posts indexes
        db.posts.create_index([("user_id", ASCENDING)])
        db.posts.create_index([("status", ASCENDING), ("schedule_time", ASCENDING)])
        db.posts.create_index([("parent_id", ASCENDING)])
        
        # Auth collections indexes
        db.linkedin_auth.create_index([("user_id", ASCENDING)], unique=True)
        db.twitter_auth.create_index([("user_id", ASCENDING)], unique=True)
        db.facebook_auth.create_index([("user_id", ASCENDING)], unique=True)
        db.instagram_auth.create_index([("user_id", ASCENDING)], unique=True)
        db.users.create_index([("email", ASCENDING)], unique=True)
        
        logging.info("MongoDB collections and indexes initialized successfully.")
    except Exception as e:
        logging.error(f"Error initializing MongoDB: {e}")

def _format_doc(doc):
    """Convert a MongoDB document to a plain dict with a string 'id' field.
    Bug #5 Fix: Operates on a copy to avoid mutating the original document."""
    if not doc:
        return None
    doc = dict(doc)  # shallow copy — never mutate the original
    if "_id" in doc:
        doc["id"] = str(doc["_id"])
        del doc["_id"]
    return doc

# ==========================================
# POST MANAGEMENT
# ==========================================

def _parse_dt(dt_str):
    """Parse an ISO 8601 string to a timezone-aware datetime for reliable MongoDB comparison."""
    if isinstance(dt_str, datetime):
        return dt_str if dt_str.tzinfo else dt_str.replace(tzinfo=timezone.utc)
    try:
        # Handle 'Z' suffix and offsets like '+05:30'
        return datetime.fromisoformat(dt_str.replace('Z', '+00:00'))
    except Exception:
        return dt_str  # fallback: store as string if unparseable

def add_post(user_id, content, platform, schedule_time, status='pending', image_url=None, parent_id=None, url=None, recurrence=None):
    """Add a new post to MongoDB.
    Bug #3 Fix: schedule_time is stored as a datetime object, not a string,
    enabling reliable $lte comparisons instead of fragile lexicographic ordering."""
    db = get_db()
    post_doc = {
        "user_id": user_id,
        "content": content,
        "platform": platform,
        "schedule_time": _parse_dt(schedule_time),
        "status": status,
        "image_url": image_url,
        "parent_id": str(parent_id) if parent_id else None,
        "url": url,
        "recurrence": recurrence,
        "created_at": datetime.now(timezone.utc)
    }
    result = db.posts.insert_one(post_doc)
    logging.info(f"Post {result.inserted_id} added for user {user_id}")
    return str(result.inserted_id)

def get_pending_posts(current_time):
    """Get all pending posts to be published.
    Bug #3 Fix: Compare using a real datetime object, not a string."""
    db = get_db()
    now_dt = _parse_dt(current_time) if isinstance(current_time, str) else current_time
    query = {
        "status": "pending",
        "schedule_time": {"$lte": now_dt},
        "parent_id": None
    }
    posts = db.posts.find(query).sort("schedule_time", ASCENDING)
    return [_format_doc(p) for p in posts]

def get_user_posts(user_id, limit=100):
    """Get all posts for a specific user"""
    if not user_id:
        return []
    db = get_db()
    posts = db.posts.find({"user_id": user_id}).sort("schedule_time", DESCENDING).limit(limit)
    return [_format_doc(p) for p in posts]

def get_drafts(user_id):
    """Get all drafts for a specific user"""
    if not user_id:
        return []
    db = get_db()
    posts = db.posts.find({"user_id": user_id, "status": "draft"}).sort("created_at", DESCENDING)
    return [_format_doc(p) for p in posts]

def get_analytics(user_id):
    """Get post publishing trends over time"""
    if not user_id:
        return []
    db = get_db()
    pipeline = [
        {"$match": {"user_id": user_id, "status": "published"}},
        {"$group": {
            "_id": {
                "year": {"$year": "$schedule_time"},
                "month": {"$month": "$schedule_time"},
                "day": {"$dayOfMonth": "$schedule_time"},
                "platform": "$platform"
            },
            "count": {"$sum": 1}
        }},
        {"$sort": {"_id.year": 1, "_id.month": 1, "_id.day": 1}}
    ]
    results = list(db.posts.aggregate(pipeline))
    
    formatted = []
    for r in results:
        date_str = f"{r['_id']['year']}-{r['_id']['month']:02d}-{r['_id']['day']:02d}"
        formatted.append({
            "date": date_str,
            "platform": r['_id']['platform'],
            "count": r['count']
        })
    return formatted

def update_post_status(post_id, status):
    """Update post status (pending, processing, published, failed, draft)"""
    db = get_db()
    try:
        oid = ObjectId(post_id)
    except:
        logging.error(f"Invalid post_id format: {post_id}")
        return
        
    if status == 'failed':
        current = db.posts.find_one({"_id": oid}, {"status": 1})
        if current and current.get('status') == 'published':
            logging.warning(f"Prevented status downgrade for post {post_id} from published to failed")
            return

    db.posts.update_one({"_id": oid}, {"$set": {"status": status}})
    logging.info(f"Post {post_id} status updated to: {status}")

def update_post(post_id, content=None, platform=None, schedule_time=None, status=None, image_url=None, url=None, recurrence=None, published_post_id=None):
    """Update editable fields of a post"""
    db = get_db()
    try:
        oid = ObjectId(post_id)
    except:
        return False
        
    update_data = {}
    if content is not None: update_data["content"] = content
    if platform is not None: update_data["platform"] = platform
    if schedule_time is not None: update_data["schedule_time"] = schedule_time
    if status is not None: update_data["status"] = status
    if image_url is not None: update_data["image_url"] = image_url
    if url is not None: update_data["url"] = url
    if recurrence is not None: update_data["recurrence"] = recurrence
    if published_post_id is not None: update_data["published_post_id"] = published_post_id
    
    if not update_data:
        return False

    result = db.posts.update_one({"_id": oid}, {"$set": update_data})
    logging.info(f"Post {post_id} updated")
    return result.modified_count > 0

def claim_post(post_id):
    """Atomically claim a post using find_one_and_update"""
    db = get_db()
    try:
        oid = ObjectId(post_id)
    except:
        return False
        
    result = db.posts.find_one_and_update(
        {"_id": oid, "status": "pending"},
        {"$set": {"status": "processing"}}
    )
    
    if result:
        logging.info(f"Post {post_id} claimed for processing")
        return True
    return False

def get_thread_parts(parent_id):
    """Get all thread parts for a parent post"""
    db = get_db()
    posts = db.posts.find({"parent_id": str(parent_id)}).sort("_id", ASCENDING)
    return [_format_doc(p) for p in posts]

def get_all_posts(limit=100):
    """Get all posts with optional limit"""
    db = get_db()
    posts = db.posts.find().sort("schedule_time", DESCENDING).limit(limit)
    return [_format_doc(p) for p in posts]

def get_post_by_id(post_id):
    """Get a specific post by ID"""
    db = get_db()
    try:
        doc = db.posts.find_one({"_id": ObjectId(str(post_id))})
        return _format_doc(doc)
    except Exception as e:
        logging.error(f"Error getting post by ID {post_id}: {e}")
        return None

def delete_post(post_id):
    """Delete a post and its children"""
    db = get_db()
    try:
        oid = ObjectId(str(post_id))
        # Delete thread children
        db.posts.delete_many({"parent_id": str(post_id)})
        # Delete the post
        result = db.posts.delete_one({"_id": oid})
        if result.deleted_count > 0:
            logging.info(f"Post {post_id} deleted (including thread parts)")
            return True
        return False
    except Exception as e:
        logging.error(f"Error deleting post {post_id}: {e}")
        return False

def get_stats(user_id):
    """Get dashboard statistics using aggregation"""
    if not user_id:
        return {"total": 0, "pending": 0, "published": 0, "failed": 0, "draft": 0}
        
    db = get_db()
    pipeline = [
        {"$match": {"user_id": user_id, "parent_id": None}},
        {"$group": {
            "_id": None,
            "total": {"$sum": 1},
            "pending": {"$sum": {"$cond": [{"$eq": ["$status", "pending"]}, 1, 0]}},
            "published": {"$sum": {"$cond": [{"$eq": ["$status", "published"]}, 1, 0]}},
            "failed": {"$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}},
            "draft": {"$sum": {"$cond": [{"$eq": ["$status", "draft"]}, 1, 0]}}
        }}
    ]
    
    results = list(db.posts.aggregate(pipeline))
    if not results:
        return {"total": 0, "pending": 0, "published": 0, "failed": 0, "draft": 0}
        
    res = results[0]
    return {
        "total": res.get("total", 0),
        "pending": res.get("pending", 0),
        "published": res.get("published", 0),
        "failed": res.get("failed", 0),
        "draft": res.get("draft", 0)
    }

def get_platform_stats(user_id):
    """Get post statistics by platform.
    Bug #4 Fix: Strip internal MongoDB '_id' from aggregation results
    before returning to avoid JSON serialization issues."""
    if not user_id:
        return []
        
    db = get_db()
    pipeline = [
        {"$match": {"user_id": user_id, "parent_id": None}},
        {"$group": {
            "_id": "$platform",
            "platform": {"$first": "$platform"},
            "count": {"$sum": 1},
            "published": {"$sum": {"$cond": [{"$eq": ["$status", "published"]}, 1, 0]}}
        }}
    ]
    
    results = list(db.posts.aggregate(pipeline))
    # Remove the internal aggregation _id (it's the platform string, already in 'platform')
    return [{k: v for k, v in r.items() if k != '_id'} for r in results]

# ==========================================
# LINKEDIN CREDENTIALS
# ==========================================

def save_linkedin_credentials(user_id, linkedin_urn, access_token, token_expires_at=None):
    db = get_db()
    update_fields = {
        "linkedin_urn": linkedin_urn,
        "access_token": _encrypt_val(access_token),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    if token_expires_at:
        update_fields["token_expires_at"] = token_expires_at
        
    db.linkedin_auth.update_one(
        {"user_id": user_id},
        {"$set": update_fields},
        upsert=True
    )
    logging.info(f"LinkedIn credentials saved (encrypted) for user {user_id}")

def get_linkedin_credentials(user_id):
    if not user_id: return None, None
    db = get_db()
    creds = db.linkedin_auth.find_one({"user_id": user_id})
    if creds:
        return creds.get('linkedin_urn'), _decrypt_val(creds.get('access_token'))
    return None, None

def delete_linkedin_credentials(user_id):
    if not user_id: return
    db = get_db()
    db.linkedin_auth.delete_one({"user_id": user_id})
    logging.info(f"LinkedIn credentials deleted for user {user_id}")

# ==========================================
# TWITTER CREDENTIALS
# ==========================================

def save_twitter_credentials(user_id, access_token, access_token_secret, screen_name=None):
    db = get_db()
    db.twitter_auth.update_one(
        {"user_id": user_id},
        {"$set": {
            "access_token": _encrypt_val(access_token),
            "access_token_secret": _encrypt_val(access_token_secret),
            "screen_name": screen_name,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    logging.info(f"Twitter credentials saved (encrypted) for user {user_id}")

def get_twitter_credentials(user_id):
    if not user_id: return None, None
    db = get_db()
    creds = db.twitter_auth.find_one({"user_id": user_id})
    if creds:
        return _decrypt_val(creds.get('access_token')), _decrypt_val(creds.get('access_token_secret'))
    return None, None

def get_twitter_user_info(user_id):
    if not user_id: return None
    db = get_db()
    info = db.twitter_auth.find_one({"user_id": user_id}, {"user_id": 1, "screen_name": 1})
    return _format_doc(info)

def delete_twitter_credentials(user_id):
    if not user_id: return
    db = get_db()
    db.twitter_auth.delete_one({"user_id": user_id})
    logging.info(f"Twitter credentials deleted for user {user_id}")

# ==========================================
# FACEBOOK CREDENTIALS
# ==========================================

def save_facebook_credentials(user_id, page_id, access_token, page_name=None, token_expires_at=None):
    db = get_db()
    update_fields = {
        "page_id": page_id,
        "page_name": page_name,
        "access_token": _encrypt_val(access_token),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    if token_expires_at:
        update_fields["token_expires_at"] = token_expires_at
        
    db.facebook_auth.update_one(
        {"user_id": user_id},
        {"$set": update_fields},
        upsert=True
    )
    logging.info(f"Facebook credentials saved (encrypted) for user {user_id}")

def get_facebook_credentials(user_id):
    if not user_id: return None, None
    db = get_db()
    creds = db.facebook_auth.find_one({"user_id": user_id})
    if creds:
        return _decrypt_val(creds.get('access_token')), creds.get('page_id')
    return None, None

def get_facebook_page_info(user_id):
    if not user_id: return None
    db = get_db()
    info = db.facebook_auth.find_one({"user_id": user_id}, {"page_id": 1, "page_name": 1})
    return _format_doc(info)

def delete_facebook_credentials(user_id):
    if not user_id: return
    db = get_db()
    db.facebook_auth.delete_one({"user_id": user_id})
    logging.info(f"Facebook credentials deleted for user {user_id}")

# ==========================================
# INSTAGRAM CREDENTIALS
# ==========================================

def save_instagram_credentials(user_id, ig_user_id, access_token, username=None, token_expires_at=None):
    db = get_db()
    update_fields = {
        "ig_user_id": ig_user_id,
        "username": username,
        "access_token": _encrypt_val(access_token),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    if token_expires_at:
        update_fields["token_expires_at"] = token_expires_at
        
    db.instagram_auth.update_one(
        {"user_id": user_id},
        {"$set": update_fields},
        upsert=True
    )
    logging.info(f"Instagram credentials saved (encrypted) for user {user_id}")

def get_instagram_credentials(user_id):
    if not user_id: return None, None
    db = get_db()
    creds = db.instagram_auth.find_one({"user_id": user_id})
    if creds:
        return _decrypt_val(creds.get('access_token')), creds.get('ig_user_id')
    return None, None

def get_instagram_info(user_id):
    if not user_id: return None
    db = get_db()
    info = db.instagram_auth.find_one({"user_id": user_id}, {"ig_user_id": 1, "username": 1})
    return _format_doc(info)

def delete_instagram_credentials(user_id):
    if not user_id: return
    db = get_db()
    db.instagram_auth.delete_one({"user_id": user_id})
    logging.info(f"Instagram credentials deleted for user {user_id}")

# ==========================================
# AUTHENTICATION STATUS
# ==========================================

def get_auth_status(user_id):
    if not user_id:
        return {"linkedin": False, "twitter": False, "facebook": False, "instagram": False}
        
    return {
        "linkedin": get_linkedin_credentials(user_id)[0] is not None,
        "twitter": get_twitter_credentials(user_id)[0] is not None,
        "facebook": get_facebook_credentials(user_id)[0] is not None,
        "instagram": get_instagram_credentials(user_id)[0] is not None
    }

def get_connected_accounts(user_id):
    if not user_id: return {}
    
    accounts = {}
    
    # LinkedIn
    linkedin_urn, _ = get_linkedin_credentials(user_id)
    if linkedin_urn:
        accounts['linkedin'] = {'connected': True, 'urn': linkedin_urn}
    
    # Twitter
    twitter_info = get_twitter_user_info(user_id)
    if twitter_info:
        accounts['twitter'] = {'connected': True, 'screen_name': twitter_info.get('screen_name')}
    
    # Facebook
    fb_info = get_facebook_page_info(user_id)
    if fb_info:
        accounts['facebook'] = {'connected': True, 'page_name': fb_info.get('page_name'), 'page_id': fb_info.get('page_id')}
        
    # Instagram
    ig_info = get_instagram_info(user_id)
    if ig_info:
        accounts['instagram'] = {'connected': True, 'username': ig_info.get('username'), 'ig_user_id': ig_info.get('ig_user_id')}
    
    return accounts
