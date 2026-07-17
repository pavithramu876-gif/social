
import database
from datetime import datetime, timezone, timedelta

user_id = "69ce423871933f47a605f992"
content = "Automated check for scheduler fix - 16:55 test"
platform = "facebook"
# Schedule for 1 minute from now
schedule_time = (datetime.now(timezone.utc) + timedelta(minutes=1.5)).isoformat()

print(f"Scheduling test post for {schedule_time} UTC...")
post_id = database.add_post(user_id, content, platform, schedule_time)
print(f"Post scheduled with ID: {post_id}")
