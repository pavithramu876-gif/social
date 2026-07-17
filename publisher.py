import os
import logging
import requests
import tweepy
from typing import Any

def publish_facebook(content, credentials, image_url=None, url=None):
    """Publish to Facebook page using page access token"""
    page_id = credentials.get('page_id')
    access_token = credentials.get('access_token')

    # Check if we are connected to a personal profile instead of a page
    if str(page_id).startswith('user_'):
        logging.error(f"Cannot publish to Facebook: Connected to a personal profile ({page_id}), not a Page.")
        return False, "Personal profiles cannot be posted to via the Graph API. Please connect a Facebook Page instead."

    logging.info(f"Publishing to Facebook page {page_id}...")
    
    # If there's an image, use the /photos endpoint

    if image_url:
        api_url = f"https://graph.facebook.com/v19.0/{page_id}/photos"
        data = {
            'caption': content,
            'access_token': access_token,
            'published': 'true'
        }
        
        files = None
        # Handle local paths vs full URLs
        # Often image_url is a full ngrok URL, we need to extract the local path
        if '/static/uploads/' in image_url:
            filename = image_url.split('/static/uploads/')[-1]
            base_dir = os.path.dirname(os.path.abspath(__file__))
            file_path = os.path.join(base_dir, 'static', 'uploads', filename)
            
            if os.path.exists(file_path):
                logging.info(f"Uploading local file to Facebook: {file_path}")
                files = {'source': open(file_path, 'rb')}
            else:
                logging.warning(f"Extracted image file not found at {file_path}. Payload URL: {image_url}")
                data['url'] = image_url
        elif image_url.startswith('http'):
            data['url'] = image_url
        else:
            # Fallback for relative paths
            base_dir = os.path.dirname(os.path.abspath(__file__))
            file_path = os.path.join(base_dir, image_url.lstrip('/'))
            if os.path.exists(file_path):
                files = {'source': open(file_path, 'rb')}
            else:
                logging.error(f"Image not found anywhere: {image_url}")
                return False, None

        try:
            response = requests.post(api_url, data=data, files=files)
            result = response.json()
            if files: files['source'].close()
            
            if 'id' in result:
                # result['post_id'] is usually the actual feed post ID
                post_id = result.get('post_id', result['id'])
                logging.info(f"Facebook photo post successful. Photo ID: {result['id']}, Post ID: {post_id}")
                return True, post_id
            else:
                logging.error(f"Facebook photo post failed: {result}")
                return False, None
        except Exception as e:
            logging.error(f"Facebook photo publish exception: {str(e)}", exc_info=True)
            if files: files['source'].close()
            return False, None
    
    # Default message/link post using /feed endpoint
    api_url = f"https://graph.facebook.com/v19.0/{page_id}/feed"
    data = {
        'message': content,
        'access_token': access_token
    }
    
    if url:
        data['link'] = url
        
    try:
        response = requests.post(api_url, data=data)
        result = response.json()
        
        if 'id' in result:
            logging.info(f"Facebook feed post successful. Post ID: {result['id']}")
            return True, result['id']
        else:
            logging.error(f"Facebook feed post failed: {result}")
            return False, None
    except Exception as e:
        logging.error(f"Facebook feed publish exception: {str(e)}", exc_info=True)
        return False, None

def publish_linkedin(content, credentials, image_url=None, url=None):
    """Publish to LinkedIn using access token and URN"""
    linkedin_urn = credentials['urn']
    access_token = credentials['access_token']
    
    logging.info(f"Publishing to LinkedIn ({linkedin_urn})...")
    
    # LinkedIn share endpoint
    api_url = "https://api.linkedin.com/v2/ugcPosts"
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": "202308",
        "Content-Type": "application/json"
    }
    
    # Handle image upload if present
    image_asset = None
    if image_url:
        logging.info(f"Uploading image to LinkedIn: {image_url}")
        try:
            # 1. Register Upload
            register_url = "https://api.linkedin.com/v2/assets?action=registerUpload"
            register_payload = {
                "registerUploadRequest": {
                    "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"],
                    "owner": f"urn:li:person:{linkedin_urn.split(':')[-1]}",
                    "serviceRelationships": [
                        {
                            "relationshipType": "OWNER",
                            "identifier": "urn:li:userGeneratedContent"
                        }
                    ]
                }
            }
            
            reg_resp = requests.post(register_url, headers=headers, json=register_payload)
            reg_data = reg_resp.json()
            
            if 'value' not in reg_data:
                logging.error(f"LinkedIn image registration failed: {reg_data}")
                return False, None
                
            upload_url = reg_data['value']['uploadMechanism']['com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest']['uploadUrl']
            image_asset = reg_data['value']['asset']
            
            # 2. Upload Binary
            # Handle local paths vs full URLs
            content_data = None
            if '/static/uploads/' in image_url:
                filename = image_url.split('/static/uploads/')[-1]
                base_dir = os.path.dirname(os.path.abspath(__file__))
                file_path = os.path.join(base_dir, 'static', 'uploads', filename)
                
                if not os.path.exists(file_path):
                    # Fallback: check one level up if in a subfolder (unlikely but safe)
                    file_path = os.path.join(base_dir, '..', 'static', 'uploads', filename)
                
                if os.path.exists(file_path):
                    logging.info(f"Uploading local file to LinkedIn: {file_path}")
                    with open(file_path, 'rb') as f:
                        content_data = f.read()
                else:
                    logging.warning(f"LinkedIn: Local image not found at {file_path}. Downloading from URL.")
            
            if not content_data:
                # Fallback to downloading
                logging.info(f"LinkedIn: Downloading image from {image_url}")
                img_resp = requests.get(image_url, timeout=15)
                if img_resp.status_code == 200:
                    content_data = img_resp.content
                else:
                    logging.error(f"Failed to download image for LinkedIn: {img_resp.status_code}")
                    return False, None

            # Binary PUT upload
            up_resp = requests.put(upload_url, headers={"Authorization": f"Bearer {access_token}"}, data=content_data)
            if up_resp.status_code not in [200, 201]:
                logging.error(f"LinkedIn binary upload failed: {up_resp.status_code} {up_resp.text}")
                return False, None
                
            logging.info(f"LinkedIn image upload successful. Asset: {image_asset}")
        except Exception as e:
            logging.error(f"LinkedIn image upload exception: {str(e)}", exc_info=True)
            return False, None

    payload: dict[str, Any] = {
        "author": f"urn:li:person:{linkedin_urn.split(':')[-1]}",
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": content},
                "shareMediaCategory": "IMAGE" if image_asset else "NONE"
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"}
    }
    
    if image_asset:
        payload['specificContent']['com.linkedin.ugc.ShareContent']['media'] = [
            {
                "status": "READY",
                "media": image_asset,
                "title": {"text": "Posted via Scheduler"}
            } # type: ignore
        ]
    
    try:
        response = requests.post(api_url, headers=headers, json=payload)
        result = response.json()
        
        if 'id' in result:
            logging.info(f"LinkedIn post successful. Post ID: {result['id']}")
            return True, result['id']
        else:
            logging.error(f"LinkedIn post failed: {result}")
            return False, None
    except Exception as e:
        logging.error(f"LinkedIn publish exception: {str(e)}", exc_info=True)
        return False, None

def publish_twitter(content, credentials, image_url=None, url=None):
    """Publish to Twitter using OAuth 1.0a credentials"""
    access_token = credentials.get('access_token', os.getenv('TWITTER_ACCESS_TOKEN', ''))
    access_token_secret = credentials.get('access_token_secret', os.getenv('TWITTER_ACCESS_TOKEN_SECRET', ''))
    
    text_preview = content if isinstance(content, str) else f'thread ({len(content)} parts)'
    logging.info(f"Publishing to Twitter: {text_preview}...")
    
    # Consumer keys loaded from env
    consumer_key = os.getenv("TWITTER_API_KEY", "")  
    consumer_secret = os.getenv("TWITTER_API_SECRET", "")
    
    # Upload image if provided (using API v1.1 media upload)
    media_id = None
    if image_url:
        try:
            logging.info(f"Uploading image to Twitter: {image_url}")
            # API v1.1 auth handler for media upload
            auth_v1 = tweepy.OAuth1UserHandler(
                consumer_key=consumer_key,
                consumer_secret=consumer_secret,
                access_token=access_token,
                access_token_secret=access_token_secret
            )
            api_v1 = tweepy.API(auth_v1)
            
            # Resolve the image: local file or URL
            if '/static/uploads/' in image_url:
                filename = image_url.split('/static/uploads/')[-1]
                base_dir = os.path.dirname(os.path.abspath(__file__))
                file_path = os.path.join(base_dir, 'static', 'uploads', filename)
                
                if os.path.exists(file_path):
                    logging.info(f"Uploading local file to Twitter: {file_path}")
                    media = api_v1.media_upload(filename=file_path)
                    media_id = media.media_id_string
                else:
                    logging.warning(f"Twitter: Local image not found at {file_path}. Downloading from URL.")
                    
            if not media_id and image_url.startswith('http'):
                # Download the image to a temp file for upload
                import tempfile
                img_resp = requests.get(image_url, timeout=15)
                if img_resp.status_code == 200:
                    suffix = '.jpg'
                    content_type = img_resp.headers.get('Content-Type', '')
                    if 'png' in content_type:
                        suffix = '.png'
                    elif 'gif' in content_type:
                        suffix = '.gif'
                    elif 'webp' in content_type:
                        suffix = '.webp'
                    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                        tmp.write(img_resp.content)
                        tmp_path = tmp.name
                    try:
                        media = api_v1.media_upload(filename=tmp_path)
                        media_id = media.media_id_string
                        logging.info(f"Twitter image uploaded via URL download. Media ID: {media_id}")
                    finally:
                        os.unlink(tmp_path)
                else:
                    logging.error(f"Failed to download image for Twitter: {img_resp.status_code}")
                    
            if media_id:
                logging.info(f"Twitter media upload successful. Media ID: {media_id}")
        except Exception as e:
            logging.error(f"Twitter image upload failed: {e}. Will post without image.", exc_info=True)
            media_id = None

    # Use Tweepy Client (API v2) for posting
    try:
        client = tweepy.Client(
            consumer_key=consumer_key,
            consumer_secret=consumer_secret,
            access_token=access_token,
            access_token_secret=access_token_secret,
            wait_on_rate_limit=True
        )
        
        media_ids = [media_id] if media_id else None
        
        if isinstance(content, list):
            # Twitter thread (v2)
            tweet_kwargs = {"text": content[0]}
            if media_ids:
                tweet_kwargs["media_ids"] = media_ids
            first_tweet = client.create_tweet(**tweet_kwargs)
            prev_id = getattr(first_tweet, 'data', {})['id']
            
            for part in content[1:]:
                tweet = client.create_tweet(text=part, in_reply_to_tweet_id=prev_id)
                prev_id = getattr(tweet, 'data', {})['id']
            
            logging.info(f"Twitter thread published. First tweet ID: {getattr(first_tweet, 'data', {})['id']}")
            return True, getattr(first_tweet, 'data', {})['id']
        else:
            # Single tweet (v2)
            tweet_kwargs = {"text": content}
            if media_ids:
                tweet_kwargs["media_ids"] = media_ids
            tweet = client.create_tweet(**tweet_kwargs)
            logging.info(f"Twitter tweet published. Tweet ID: {getattr(tweet, 'data', {})['id']}")
            return True, getattr(tweet, 'data', {})['id']
    except tweepy.TweepyException as e:
        error_msg = f"Twitter API Error: {str(e)}"
        if hasattr(e, 'api_codes'):
            error_msg += f" (Codes: {e.api_codes})"
        if hasattr(e, 'response') and e.response is not None:
             try:
                 resp_data = e.response.json()
                 error_msg += f" - Response: {resp_data}"
             except:
                 error_msg += f" - Response Text: {e.response.text}"
        
        logging.error(error_msg)
        return False, None
    except Exception as e:
        logging.error(f"Unexpected Twitter exception: {str(e)}", exc_info=True)
        return False, None


def publish_instagram(content, credentials, image_url=None, url=None):
    """Publish to Instagram using Instagram Graph API"""
    ig_user_id = credentials.get('ig_user_id')
    access_token = credentials.get('access_token')

    if not ig_user_id or not access_token:
        logging.error("Missing Instagram credentials.")
        return False, None

    if not image_url:
        logging.error("Instagram requires an image to publish.")
        return False, "Instagram requires an image."

    logging.info(f"Publishing to Instagram account {ig_user_id}...")

    # 1. Create Media Container
    create_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media"
    create_data = {
        'image_url': image_url,
        'caption': content,
        'access_token': access_token
    }
    
    try:
        res = requests.post(create_url, data=create_data)
        res_json = res.json()
        
        if 'id' not in res_json:
            logging.error(f"Instagram media container creation failed: {res_json}")
            return False, res_json.get('error', {}).get('message', 'Creation failed')
            
        creation_id = res_json['id']
        logging.info(f"Instagram media container created: {creation_id}")
        
        # 2. Publish Container
        publish_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media_publish"
        publish_data = {
            'creation_id': creation_id,
            'access_token': access_token
        }
        
        pub_res = requests.post(publish_url, data=publish_data)
        pub_json = pub_res.json()
        
        if 'id' in pub_json:
            logging.info(f"Instagram post published. Post ID: {pub_json['id']}")
            return True, pub_json['id']
        else:
            logging.error(f"Instagram publish failed: {pub_json}")
            return False, pub_json.get('error', {}).get('message', 'Publish failed')
            
    except Exception as e:
        logging.error(f"Instagram publish exception: {str(e)}", exc_info=True)
        return False, str(e)


def publish_post(platform, content):
    """Legacy function - use publish_* directly"""
    if platform == 'facebook':
        return publish_facebook(content, {})
    elif platform == 'linkedin':
        return publish_linkedin(content, {})
    elif platform == 'twitter':
        return publish_twitter(content, {})
    elif platform == 'instagram':
        return publish_instagram(content, {})
    raise ValueError(f"Unknown platform: {platform}")

