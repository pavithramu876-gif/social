import logging

def post_to_facebook(content):
    logging.info(f"Posting to facebook: {content}")
    print(f"Posting to facebook: {content}")

def post_to_linkedin(content):
    logging.info(f"Posting to linkedin: {content}")
    print(f"Posting to linkedin: {content}")

def post_to_twitter(content):
    logging.info(f"Posting to twitter: {content}")
    print(f"Posting to twitter: {content}")

def publish_post(platform, content):
    if platform == 'facebook':
        post_to_facebook(content)
    elif platform == 'linkedin':
        post_to_linkedin(content)
    elif platform == 'twitter':
        post_to_twitter(content)
    else:
        raise ValueError(f"Unknown platform: {platform}")
