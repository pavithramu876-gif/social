import logging
from datetime import datetime, timezone
from database import get_pending_posts, update_post_status
from publisher import publish_post

def check_and_publish_posts():
    logging.info("Checking for pending posts...")
    
    # Get current time in same format used during insertion (UTC ISO string)
    current_time = datetime.now(timezone.utc).isoformat()
    
    try:
        pending_posts = get_pending_posts(current_time)
        
        if not pending_posts:
            logging.info("No pending posts matching criteria.")
            return

        for post in pending_posts:
            post_id = post['id']
            content = post['content']
            platform = post['platform']
            
            logging.info(f"Attempting to publish post {post_id} to {platform}")
            try:
                publish_post(platform, content)
                update_post_status(post_id, 'published')
                logging.info(f"Successfully published post {post_id} to {platform}")
            except Exception as e:
                logging.error(f"Failed to publish post {post_id} to {platform}: {e}")
                update_post_status(post_id, 'failed')
                
    except Exception as e:
        logging.error(f"Error while checking pending posts: {e}")
