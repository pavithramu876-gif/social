
import database
from datetime import datetime, timezone
import sys

# Ensure UTF-8 output for emojis
if sys.platform == 'win32':
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')

db = database.get_db()

# Get all posts
posts = list(db.posts.find().sort("schedule_time", -1))
print(f"Total posts: {len(posts)}")

print("\n--- Recently Scheduled Posts (Most Recent First) ---")
for post in posts[:15]:
    try:
        print(f"ID: {post.get('_id')}")
        print(f"Status: {post.get('status')}")
        print(f"Platform: {post.get('platform')}")
        print(f"Schedule Time: {post.get('schedule_time')} (Type: {type(post.get('schedule_time'))})")
        print(f"Content: {post.get('content')[:50]}...")
        print("-" * 20)
    except Exception as e:
        print(f"Error printing post: {e}")

now_utc = datetime.now(timezone.utc)
print(f"\nCurrent UTC time: {now_utc.isoformat()}")

pending_posts = database.get_pending_posts(now_utc)
print(f"Pending posts according to get_pending_posts (now_utc <= {now_utc.isoformat()}): {len(pending_posts)}")

for post in pending_posts:
    print(f"ID: {post.get('id')} - Status: {post.get('status')} - Schedule Time: {post.get('schedule_time')}")
