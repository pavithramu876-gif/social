import time
import logging
from datetime import datetime, timezone, timedelta
import database
import publisher
import notifier

def check_and_publish_posts():
    """Check for pending posts across all platforms and publish those whose time has passed."""
    try:
        current_time = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
        
        # We fetch all pending posts where schedule_time <= current_time
        posts = database.get_pending_posts(current_time)
        
        if not posts:
            # We log at debug level or info level occasionally to show it's alive
            logging.info(f"Scheduler check completed at {current_time}. No pending posts found.")
            return
            
        logging.info(f"--- Found {len(posts)} pending posts to process at {current_time} ---")
        
        for post in posts:
            if not post:
                continue
            post_id = post.get("id")
            if not post_id:
                continue
            
            # Atomically claim the post to prevent double-processing
            if not database.claim_post(post_id):
                logging.info(f"Post {post_id} already being processed by another instance. Skipping.")
                continue

            content = post.get("content")
            platform = post.get("platform")
            image_url = post.get("image_url")
            url = post.get("url")
            user_id = post.get("user_id")
            
            logging.info(f"Processing post {post_id} for {platform}")
            
            try:
                # Get credentials for the platform for THIS specific user
                creds = get_platform_credentials(platform, user_id)
                
                if not creds:
                    logging.error(f"No credentials found for {platform} (User {user_id}). Failing post {post_id}.")
                    database.update_post_status(post_id, 'failed')
                    update_thread_status(post_id, 'failed')
                    continue
                
                # Check if this is the start of a thread (has children)
                thread_parts = database.get_thread_parts(post_id) or []
                success = False
                ext_id = None
                
                if thread_parts and platform == 'twitter':
                    # Publish as thread
                    all_parts = [content or ""] + [p.get("content") or "" for p in thread_parts if p]
                    logging.info(f"Publishing thread to {platform} ({len(all_parts)} parts)")
                    
                    success, ext_id = getattr(publisher, f"publish_{platform}")(
                        content=all_parts,
                        credentials=creds,
                        image_url=image_url
                    )
                else:
                    # Publish single post
                    logging.info(f"Publishing to {platform}: {(content or '')[:30]}...")
                    
                    # Prepare kwargs
                    kwargs = {
                        "content": content,
                        "credentials": creds
                    }
                    if image_url:
                        kwargs["image_url"] = image_url
                    if url and platform == 'linkedin':
                        # Only LinkedIn requires the specific URL parameter, but we can pass it to others if they ask
                        kwargs["url"] = url
                        
                    success, ext_id = getattr(publisher, f"publish_{platform}")(**kwargs)
                
                if success:
                    database.update_post(post_id, status='published', published_post_id=ext_id)
                    update_thread_status(post_id, 'published')
                    logging.info(f"Successfully published post {post_id} to {platform} (Ext ID: {ext_id})")
                    
                    user_doc = database.get_db().users.find_one({"_id": database.ObjectId(user_id)})
                    if user_doc and user_doc.get("email"):
                        notifier.notify_post_published(user_doc["email"], platform, content)
                        
                    if post.get("recurrence"):
                        freq = post["recurrence"]
                        old_time = post["schedule_time"]
                        if isinstance(old_time, str):
                            old_time = datetime.fromisoformat(old_time.replace('Z', '+00:00'))
                        
                        next_time = None
                        if freq == 'daily':
                            next_time = old_time + timedelta(days=1)
                        elif freq == 'weekly':
                            next_time = old_time + timedelta(weeks=1)
                        elif freq == 'monthly':
                            next_time = old_time + timedelta(days=30)
                            
                        if next_time:
                            database.add_post(
                                user_id=user_id,
                                content=content,
                                platform=platform,
                                schedule_time=next_time,
                                image_url=image_url,
                                url=url,
                                recurrence=freq
                            )
                            logging.info(f"Rescheduled recurring {freq} post for {next_time}")
                else:
                    database.update_post_status(post_id, 'failed')
                    update_thread_status(post_id, 'failed')
                    logging.error(f"Failed to publish post {post_id} to {platform}")
                    
                    user_doc = database.get_db().users.find_one({"_id": database.ObjectId(user_id)})
                    if user_doc and user_doc.get("email"):
                        notifier.notify_post_failed(user_doc["email"], platform, content, "Publish API returned False")
                    
            except Exception as e:
                logging.error(f"Error processing post {post_id}: {e}")
                database.update_post_status(post_id, 'failed')
                update_thread_status(post_id, 'failed')
                
                user_doc = database.get_db().users.find_one({"_id": database.ObjectId(user_id)})
                if user_doc and user_doc.get("email"):
                    notifier.notify_post_failed(user_doc["email"], platform, content, str(e))
                
    except Exception as e:
        logging.error(f"Error in scheduler job: {e}")

def update_thread_status(parent_id, status):
    """Update status of all parts of a thread"""
    parts = database.get_thread_parts(parent_id) or []
    for part in parts:
        if part:
            part_id = part.get("id")
            if part_id:
                database.update_post_status(part_id, status)

def get_platform_credentials(platform, user_id):
    """Retrieve the required credentials for a platform and user"""
    if not user_id:
        return None
        
    if platform == 'twitter':
        token, secret = database.get_twitter_credentials(user_id)
        if token and secret:
            return {
                "access_token": token,
                "access_token_secret": secret
            }
    elif platform == 'linkedin':
        urn, token = database.get_linkedin_credentials(user_id)
        if urn and token:
            return {
                "urn": urn,
                "access_token": token
            }
    elif platform == 'facebook':
        token, page_id = database.get_facebook_credentials(user_id)
        if token and page_id:
            return {
                "access_token": token,
                "page_id": page_id
            }
    elif platform == 'instagram':
        token, ig_user_id = database.get_instagram_credentials(user_id)
        if token and ig_user_id:
            return {
                "access_token": token,
                "ig_user_id": ig_user_id
            }
    return None

def check_token_expiries():
    try:
        db = database.get_db()
        now = datetime.now(timezone.utc)
        warning_threshold = now + timedelta(days=7)
        
        collections = ['facebook_auth', 'linkedin_auth', 'instagram_auth']
        for coll in collections:
            expiring = db[coll].find({"token_expires_at": {"$lte": warning_threshold.isoformat()}})
            for doc in expiring:
                if not doc.get("expiry_warning_sent"):
                    user_id = doc.get("user_id")
                    user = db.users.find_one({"_id": database.ObjectId(user_id)})
                    if user and user.get("email"):
                        notifier.send_email(
                            user["email"], 
                            "Action Required: Social Media Connection Expiring Soon",
                            f"Your connection to {coll.replace('_auth', '').capitalize()} will expire within 7 days. Please log in to OmniScheduler and reconnect your account to prevent scheduled posts from failing."
                        )
                        db[coll].update_one({"_id": doc["_id"]}, {"$set": {"expiry_warning_sent": True}})
    except Exception as e:
        logging.error(f"Error checking token expiries: {e}")

def start_scheduler():
    """Start the background scheduler (used if running standalone) - stdlib only"""
    logging.info("Standalone scheduler started. Checking every 60 seconds...")
    
    # Initial check
    check_and_publish_posts()
    check_token_expiries()
    
    loops = 0
    while True:
        time.sleep(60)
        check_and_publish_posts()
        loops += 1
        if loops >= 60: # Check token expiry roughly every hour
            check_token_expiries()
            loops = 0

if __name__ == "__main__":
    # Setup basic logging when running directly
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    start_scheduler()
