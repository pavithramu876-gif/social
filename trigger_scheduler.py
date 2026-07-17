
import scheduler
import logging
import sys

# Setup logging to stdout
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

print("Manually running check_and_publish_posts...")
scheduler.check_and_publish_posts()
print("Done.")
