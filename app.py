from flask import Flask, request, jsonify, render_template, send_from_directory, session, redirect
import tweepy
import requests
import os
import logging
import uuid
import textwrap
from datetime import datetime, timezone
import threading
import re
import string
from dotenv import load_dotenv
import urllib.parse
import hashlib
import base64
import secrets

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

import payments
import notifier

def generate_pkce():
    """Generate PKCE code verifier and code challenge (S256) for LinkedIn OAuth"""
    code_verifier = secrets.token_urlsafe(64)
    hash_object = hashlib.sha256(code_verifier.encode('utf-8'))
    code_challenge = base64.urlsafe_b64encode(hash_object.digest()).decode('utf-8').rstrip('=')
    return code_verifier, code_challenge

import database
import scheduler as scheduler_worker
import publisher

# Load environment variables
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(env_path, override=True)


app = Flask(__name__, template_folder='.')

# Configuration
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.secret_key = os.getenv("FLASK_SECRET_KEY", os.urandom(24).hex())
# Configure session cookies for cross-domain redirects (localhost <-> ngrok)
app.config.update(
    SESSION_COOKIE_SAMESITE='None',
    SESSION_COOKIE_SECURE=True,
    PERMANENT_SESSION_LIFETIME=3600
)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://"
)

# Facebook Config
FB_APP_ID = os.getenv("FACEBOOK_APP_ID")
FB_APP_SECRET = os.getenv("FACEBOOK_APP_SECRET")
REDIRECT_URI = os.getenv("REDIRECT_URI")

# Ensure upload folder exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("app.log"),
        logging.StreamHandler()
    ]
)

# Initialize Database
database.init_db()

# Initialize Scheduler (stdlib threading.Thread loop)
def run_scheduler_loop():
    import time
    logging.info("Background scheduler worker thread started.")
    while True:
        try:
            # We don't want to spam the logs EVERY minute if nothing happens, 
            # but a heartbeat every few cycles is good. Or just log when check starts.
            scheduler_worker.check_and_publish_posts()
        except Exception as e:
            logging.error(f"Critical error in scheduler worker loop: {e}")
        
        # Sleep for 60 seconds
        time.sleep(60)

# Only start in the main process to avoid double-init in debug mode
if os.environ.get('WERKZEUG_RUN_MAIN') == 'true' or not app.debug:
    scheduler_thread = threading.Thread(target=run_scheduler_loop, daemon=True)
    scheduler_thread.start()
    logging.info("Background scheduler thread initialized and started.")
else:
    logging.info("Skipping scheduler init in reloader process.")

def safe_filename(filename):
    """Stdlib replacement for werkzeug.secure_filename"""
    if not filename or '..' in filename or filename.startswith('/'):
        return None
    
    # Keep only safe chars + extension
    base, ext = os.path.splitext(filename)
    safe_base = re.sub(r'[^0-9a-zA-Z_.-]', '_', base)
    return f"{safe_base}{ext}" if ext else None

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_current_user_id():
    """Helper to get user_id from session"""
    user = session.get('user')
    if user and 'id' in user:
        return str(user['id'])
    
    # Check for Twitter user_id
    twitter_info = session.get('twitter_user')
    if twitter_info and 'id' in twitter_info:
        return str(twitter_info['id'])
        
    # Check for LinkedIn sub
    linkedin_user = session.get('linkedin_user')
    if linkedin_user and 'sub' in linkedin_user:
        return str(linkedin_user['sub'])
        
    return None

from functools import wraps

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not get_current_user_id():
            if request.path.startswith('/api/'):
                return jsonify({"error": "Please login or sign in first."}), 401
            return redirect('/?error=login_required')
        return f(*args, **kwargs)
    return decorated_function


# --- UI Routes ---

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/login')
def login_page():
    return render_template('login.html')

@app.route('/profile')
@login_required
def profile_page():
    return render_template('profile.html')

@app.route('/auth/reset-password')
def reset_password_page():
    return render_template('reset_password.html')
    
@app.route("/auth/twitter/callback")
def twitter_callback():
    logging.info(f"Twitter Callback reached. Full URL: {request.url}")
    oauth_token = request.args.get("oauth_token")
    oauth_verifier = request.args.get("oauth_verifier")
    denied = request.args.get("denied")
    
    if denied:
        logging.warning("Twitter auth denied by user.")
        return "<script>alert('Twitter authentication was canceled.'); window.location.href='/scheduler';</script>"

    if oauth_token and oauth_verifier:
        return handle_twitter_callback(oauth_token, oauth_verifier)
    return redirect("/scheduler")

@app.route("/auth/linkedin/callback")
def linkedin_callback():
    logging.info(f"LinkedIn Callback reached. Full URL: {request.url}")
    code = request.args.get("code")
    state = request.args.get("state")
    error = request.args.get("error")
    error_description = request.args.get("error_description", "")

    if error:
        logging.error(f"LinkedIn OAuth error: {error} - {error_description}")
        return f"<script>alert('LinkedIn Authentication failed: {error}\\n{error_description}'); window.location.href='/scheduler';</script>", 400

    if not code:
        logging.error("No LinkedIn authorization code received.")
        return redirect("/scheduler")

    # State validation
    session_state = session.get('linkedin_state')
    if not session_state or state != session_state:
        logging.warning(f"LinkedIn state mismatch. Received: {state}, Expected: {session_state}")
        return f"<script>alert('Security Error: LinkedIn State mismatch. Please try logging in again while on the public tunnel URL.'); window.location.href='/scheduler';</script>", 400

    return handle_linkedin_callback(code)

@app.route("/auth/facebook/callback")
def facebook_callback():
    logging.info(f"Facebook Callback reached. Full URL: {request.url}")
    code = request.args.get("code")
    state = request.args.get("state")
    error = request.args.get("error")

    if error:
        logging.error(f"Facebook OAuth error: {error}")
        return f"<script>alert('Facebook Authentication failed: {error}'); window.location.href='/scheduler';</script>", 400

    if not code:
        logging.error("No Facebook authorization code received.")
        return redirect("/scheduler")

    # State validation
    session_state = session.get("facebook_state")
    if not session_state or state != session_state:
        logging.warning(f"Facebook state mismatch. Received: {state}, Expected: {session_state}")
        return f"<script>alert('Security Error: Facebook State mismatch. Please use the public tunnel URL to access the dashboard.'); window.location.href='/scheduler';</script>", 400

    try:
        token_url = (
            f"https://graph.facebook.com/v19.0/oauth/access_token"
            f"?client_id={FB_APP_ID}"
            f"&redirect_uri={os.getenv('FACEBOOK_REDIRECT_URI')}"
            f"&client_secret={FB_APP_SECRET}"
            f"&code={code}"
        )

        logging.info("Exchanging Facebook code for access token...")
        response = requests.get(token_url)
        token_data = response.json()
        
        if 'error' in token_data:
            err_msg = token_data.get('error', {}).get('message', 'Unknown error')
            logging.error(f"Facebook Token exchange failed: {err_msg}")
            return f"Facebook Token exchange failed: {token_data}", 400

        access_token = token_data.get('access_token')
        if not access_token:
            return f"No Facebook access token in response: {token_data}", 400

        session['user_token'] = access_token

        # Fetch user info
        user_url = f"https://graph.facebook.com/v19.0/me?fields=id,name,email&access_token={access_token}"
        user_response = requests.get(user_url)
        user_info = user_response.json()
        
        user_id = user_info.get("id")
        
        # Fetch pages
        pages_url = f"https://graph.facebook.com/v19.0/me/accounts?access_token={access_token}"
        pages_resp = requests.get(pages_url)
        pages_data = pages_resp.json()
        pages = pages_data.get("data", []) if 'data' in pages_data else []
        
        # Save credentials to database
        current_id = get_current_user_id()
        user_id_to_save = current_id if current_id else str(user_id)
        
        if pages:
            page = pages[0]
            database.save_facebook_credentials(user_id_to_save, page.get("id"), page.get("access_token"), page.get("name"))
        else:
            database.save_facebook_credentials(user_id_to_save, user_id, access_token, f"{user_info.get('name')} (Personal)")
            
        if not session.get('user'):
            session['user'] = {"id": user_id_to_save, "name": user_info.get('name')}

        return redirect("/scheduler")

    except Exception as e:
        logging.error(f"Facebook Authentication failed: {e}")
        return f"Facebook Authentication failed: {e}", 500

@app.route("/callback")
def legacy_callback():
    """Fallback for any legacy requests to /callback"""
    logging.warning("Legacy /callback hit. Redirecting to platform-specific routes.")
    state = request.args.get("state")
    if state == session.get('linkedin_state'):
        return linkedin_callback()
    if state == session.get('facebook_state'):
        return facebook_callback()
    if request.args.get("oauth_token"):
        return twitter_callback()
    return redirect("/scheduler")

def handle_linkedin_callback(code):
    """LinkedIn specific token exchange and profile retrieval"""
    token_url = "https://www.linkedin.com/oauth/v2/accessToken"
    
    # Credentials for Basic Auth
    client_id = os.getenv("LINKEDIN_CLIENT_ID")
    client_secret = os.getenv("LINKEDIN_CLIENT_SECRET")
    auth_str = f"{client_id}:{client_secret}"
    encoded_auth = base64.b64encode(auth_str.encode()).decode()
    
    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/x-www-form-urlencoded"
    }
    
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": os.getenv("LINKEDIN_REDIRECT_URI"),
        "client_id": client_id,
        "client_secret": client_secret
    }
    
    try:
        # STEP 2: Use code immediately for access token
        logging.info(f"Exchanging LinkedIn code for token using Basic Auth Header. Redirect URI: {data['redirect_uri']}")
        response = requests.post(token_url, data=data, headers=headers)
        
        # Log response status and raw body for debugging
        logging.info(f"LinkedIn Token response status: {response.status_code}")
        token_data = response.json()
        
        if response.status_code != 200:
            logging.error(f"LinkedIn Token Exchange Failed! Full Response: {token_data}")
            error_desc = token_data.get('error_description', 'Client authentication failed')
            return f"LinkedIn Authentication Failed: {error_desc}", 400

        access_token = token_data.get('access_token')
        id_token = token_data.get('id_token')
        linkedin_id = None
        user_info = {}

        # STEP 4: Get user identity
        # Best way: Extract from id_token (JWT) if available (OIDC)
        if id_token:
            try:
                import json
                # JWT format is header.payload.signature
                parts = id_token.split('.')
                if len(parts) >= 2:
                    # Pad the payload for base64 decoding if necessary
                    payload_b64 = parts[1]
                    rem = len(payload_b64) % 4
                    if rem > 0:
                        payload_b64 += '=' * (4 - rem)
                    
                    payload_json = base64.b64decode(payload_b64).decode('utf-8')
                    user_info = json.loads(payload_json)
                    linkedin_id = user_info.get('sub')
                    logging.info(f"LinkedIn: Extracted User ID from id_token: {linkedin_id}")
            except Exception as e:
                logging.error(f"Failed to decode id_token: {e}")

        # Fallback: API calls if id_token failed or didn't have ID
        if not linkedin_id:
            bearer_headers = {"Authorization": f"Bearer {access_token}"}
            
            # Try OIDC userinfo
            userinfo_resp = requests.get("https://api.linkedin.com/v2/userinfo", headers=bearer_headers)
            user_info = userinfo_resp.json()
            logging.info(f"Fallback OIDC userinfo response: {userinfo_resp.text}")
            linkedin_id = user_info.get('sub')
            
            if not linkedin_id:
                # Try v2/me
                me_resp = requests.get("https://api.linkedin.com/v2/me", headers=bearer_headers)
                me_info = me_resp.json()
                logging.info(f"Fallback v2/me response: {me_resp.text}")
                linkedin_id = me_info.get('id')
                user_info = me_info
            
        if not linkedin_id:
            logging.error(f"Could not find LinkedIn user ID anywhere.")
            return "Failed to retrieve LinkedIn User ID. Please check app permissions.", 400
             
        # Convert to URN format
        linkedin_urn = linkedin_id if linkedin_id.startswith("urn:li:person:") else f"urn:li:person:{linkedin_id}"
             
        # STEP 5: Store data in database
        current_id = get_current_user_id()
        user_id_to_save = current_id if current_id else str(linkedin_id)
        
        database.save_linkedin_credentials(user_id_to_save, linkedin_urn, access_token)
        session['linkedin_user'] = {"id": str(linkedin_id), "urn": linkedin_urn}
        
        if not session.get('user'):
            name = user_info.get('name') or user_info.get('given_name') or 'LinkedIn User'
            session['user'] = {"id": user_id_to_save, "name": name}
             
        # STEP 6: Redirect user to dashboard
        return redirect('/scheduler')
        
    except Exception as e:
        logging.error(f"Error in LinkedIn callback: {e}")
        return f"Authentication failed: {e}", 500

def handle_twitter_callback(oauth_token, oauth_verifier):
    """Twitter specific token exchange"""
    request_token = session.get('twitter_request_token')
    if not request_token:
        return "Missing request token. Please try again.", 400
        
    auth = tweepy.OAuth1UserHandler(
        os.getenv("TWITTER_API_KEY"),
        os.getenv("TWITTER_API_SECRET")
    )
    auth.request_token = request_token
    
    try:
        access_token, access_token_secret = auth.get_access_token(oauth_verifier)
        api = tweepy.API(auth)
        user = api.verify_credentials()
        
        # Get existing user_id if logged in, otherwise use twitter id_str
        current_id = get_current_user_id()
        user_id_to_save = current_id if current_id else user.id_str
        
        database.save_twitter_credentials(
            user_id=user_id_to_save,
            access_token=access_token,
            access_token_secret=access_token_secret,
            screen_name=user.screen_name
        )
        session['twitter_user'] = {"id": user.id_str, "screen_name": user.screen_name}
        
        # Ensure 'user' is set if this is the first login
        if not session.get('user'):
             session['user'] = {"id": user_id_to_save, "name": user.screen_name}
             
        return redirect('/scheduler')
    except Exception as e:
        logging.error(f"Error in Twitter callback: {e}")
        return f"Authentication failed: {e}", 500

@app.route("/debug-facebook")
def debug_facebook():
    """Analyze the current session's Facebook token permissions"""
    user_id = get_current_user_id()
    access_token = session.get('user_token') 
    
    # Fallback to the one in the database
    if not access_token and user_id:
        access_token, _ = database.get_facebook_credentials(user_id)
    
    if not access_token:
        return jsonify({
            "error": "No Facebook access token found in session or database.",
            "advice": "Please visit /auth/facebook first to log in."
        }), 400
    
    try:
        # 1. Check Permissions
        perm_url = f"https://graph.facebook.com/v19.0/me/permissions?access_token={access_token}"
        perms = requests.get(perm_url).json()
        
        # 2. Check Token Info
        debug_url = f"https://graph.facebook.com/debug_token?input_token={access_token}&access_token={FB_APP_ID}|{FB_APP_SECRET}"
        token_info = requests.get(debug_url).json()

        # 3. Check Pages again
        pages_url = f"https://graph.facebook.com/v19.0/me/accounts?access_token={access_token}"
        pages_resp = requests.get(pages_url)
        pages = pages_resp.json()
        
        return jsonify({
            "permissions": perms,
            "token_info": token_info,
            "pages_found": pages,
            "token_source": "session" if session.get('user_token') else "database",
            "advice": "If 'pages_manage_posts' is missing from 'permissions', you may need to complete Meta App Review or add yourself as a developer in the App Dashboard."
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/delete-data")
def delete_data():
    return "User data deletion instructions"


@app.route('/scheduler')
@login_required
def scheduler():
    return render_template('scheduler.html')

@app.route('/auth/logout')
def auth_logout():
    """Clear session and redirect to home"""
    session.clear()
    logging.info("User logged out.")
    return redirect('/')

# --- Email Auth Routes ---

@app.route('/auth/register', methods=['POST'])
def auth_register():
    """Register a new user with email + password"""
    data = request.json or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip().lower()
    password = data.get('password', '')
    plan = data.get('plan', 'free')

    if not name or not email or len(password) < 8:
        return jsonify({'error': 'Name, valid email, and 8+ character password are required.'}), 400

    try:
        db = database.get_db()
        if db.users.find_one({'email': email}):
            return jsonify({'error': 'An account with this email already exists.'}), 409

        # Secure password hashing: PBKDF2-HMAC-SHA256 with a random salt
        salt = secrets.token_hex(16)
        pw_hash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 260000).hex()
        user_id = str(uuid.uuid4())

        db.users.insert_one({
            'user_id': user_id,
            'name': name,
            'email': email,
            'password_hash': pw_hash,
            'password_salt': salt,
            'plan': plan,
            'created_at': __import__('datetime').datetime.utcnow().isoformat()
        })

        logging.info(f"New user registered: {email} (plan={plan})")
        return jsonify({'message': 'Account created successfully.'}), 201

    except Exception as e:
        logging.error(f"Registration error: {e}")
        return jsonify({'error': 'Server error during registration.'}), 500


@app.route('/auth/login', methods=['POST'])
def auth_login():
    """Login with email + password, set session"""
    data = request.json or {}
    email = data.get('email', '').strip().lower()
    password = data.get('password', '')

    if not email or not password:
        return jsonify({'error': 'Email and password are required.'}), 400

    try:
        db = database.get_db()
        user = db.users.find_one({'email': email})

        if not user:
            return jsonify({'error': 'Invalid email or password.'}), 401

        # Support both legacy sha256 and new pbkdf2 hashes
        stored_hash = user.get('password_hash', '')
        salt = user.get('password_salt')
        if salt:
            # New secure hash: PBKDF2-HMAC-SHA256
            pw_hash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 260000).hex()
        else:
            # Legacy plain sha256 (old accounts)
            pw_hash = hashlib.sha256(password.encode()).hexdigest()

        if pw_hash != stored_hash:
            return jsonify({'error': 'Invalid email or password.'}), 401

        user_id = user.get('user_id')
        session['user'] = {'id': user_id, 'name': user.get('name'), 'email': email}

        logging.info(f"User logged in: {email}")
        return jsonify({
            'token': user_id,
            'user': {'id': user_id, 'name': user.get('name'), 'email': email, 'plan': user.get('plan', 'free')}
        }), 200

    except Exception as e:
        logging.error(f"Login error: {e}")
        return jsonify({'error': 'Server error during login.'}), 500

# --- API Routes ---

@app.route('/api/get-url-preview', methods=['POST'])
def get_url_preview():
    """Extract OpenGraph metadata for link previews using standard regex (no BS4)"""
    data = request.get_json(silent=True) or {}
    url = data.get('url')
    if not url:
        return jsonify({"error": "URL is required"}), 400
    
    # Basic URL validation
    if not url.startswith(('http://', 'https://')):
        return jsonify({"error": "Invalid URL format. Must start with http:// or https://"}), 400

    try:
        logging.info(f"Fetching preview for URL: {url}")
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        res = requests.get(url, headers=headers, timeout=8)
        res.raise_for_status()
        html = res.text
        
        # Helper to extract meta content with regex
        def find_meta(prop):
            # matches: <meta property="og:title" content="My Title"> or <meta content="My Title" property="og:title">
            patterns = [
                rf'<meta[^>]+property=["\']og:{prop}["\'][^>]+content=["\']([^"\']+)["\']',
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:{prop}["\']',
                rf'<meta[^>]+name=["\']{prop}["\'][^>]+content=["\']([^"\']+)["\']',
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']{prop}["\']'
            ]
            for p in patterns:
                m = re.search(p, html, re.IGNORECASE)
                if m: return m.group(1)
            return None

        title = find_meta('title')
        if not title:
            t_match = re.search(r'<title[^>]*>([^<]+)</title>', html, re.IGNORECASE)
            title = t_match.group(1) if t_match else url
            
        image = find_meta('image')
        description = find_meta('description')
        
        # Basic domain extraction for site name
        parsed_url = urllib.parse.urlparse(url)
        site_name = find_meta('site_name') or parsed_url.netloc.replace('www.', '')

        return jsonify({
            "title": title.strip() if title else "",
            "image": image,
            "description": description.strip() if description else "",
            "site_name": site_name,
            "url": url
        })
        
    except Exception as e:
        logging.error(f"Error fetching URL preview: {e}")
        return jsonify({"error": "Could not fetch preview for this URL. Ensure the link is public and valid."}), 500

@app.route('/api/posts', methods=['GET'])
@login_required
def get_posts():
    user_id = get_current_user_id()
    posts = database.get_user_posts(user_id)
    return jsonify([dict(row) for row in posts if row is not None])

@app.route('/api/stats', methods=['GET'])
@login_required
def get_stats():
    user_id = get_current_user_id()
    return jsonify(database.get_stats(user_id))

@app.route('/api/platform-stats', methods=['GET'])
@login_required
def get_platform_stats():
    user_id = get_current_user_id()
    return jsonify(database.get_platform_stats(user_id))

@app.route('/api/auth-status', methods=['GET'])
@login_required
def get_auth_status():
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"status": {"linkedin": False, "twitter": False, "facebook": False}, "details": {}})
        
    status = database.get_auth_status(user_id)
    details = database.get_connected_accounts(user_id)
    
    # Token Health Check for Facebook
    if status.get('facebook'):
        token, _ = database.get_facebook_credentials(user_id)
        try:
            # Lightweight check
            chk = requests.get(f"https://graph.facebook.com/v19.0/me?fields=id&access_token={token}", timeout=5)
            if chk.status_code != 200:
                logging.warning(f"Facebook token health check failed for user {user_id}: {chk.text}")
                status['facebook'] = False
        except Exception as e:
            logging.error(f"Error checking Facebook token health: {e}")
            
    return jsonify({"status": status, "details": details})


@app.route('/api/auth/disconnect/<platform>', methods=['POST'])
@login_required
def disconnect_platform(platform):
    """Remove stored credentials for a specific platform for current user"""
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401
        
    if platform == 'linkedin':
        database.delete_linkedin_credentials(user_id)
    elif platform == 'twitter':
        database.delete_twitter_credentials(user_id)
    elif platform == 'facebook':
        database.delete_facebook_credentials(user_id)
    else:
        return jsonify({"error": "Invalid platform"}), 400
    
    logging.info(f"User {user_id} disconnected from {platform}")
    return jsonify({"message": f"Successfully disconnected from {platform}"})





@app.route('/api/schedule-post', methods=['POST'])
@login_required
@limiter.limit("10 per minute")
def schedule_post():
    data = request.get_json(silent=True) or {}
    content = data.get('content')
    platform = data.get('platform')
    schedule_time = data.get('scheduleTime')
    image_url = data.get('imageUrl')
    url = data.get('url')
    recurrence = data.get('recurrence')
    status = data.get('status', 'pending')

    if not all([content, platform, schedule_time]):
        return jsonify({"error": "Missing required fields (content, platform, scheduleTime)"}), 400

    logging.info(f"Scheduling post for {platform} at {schedule_time}")

    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Please login/connect a platform FIRST to schedule posts."}), 401

    # --- Plan-based limit enforcement ---
    try:
        db = database.get_db()
        user_doc = db.users.find_one({'user_id': user_id})
        if user_doc and user_doc.get('plan', 'free') == 'free':
            pending_count = db.posts.count_documents({
                'user_id': user_id,
                'status': 'pending',
                'parent_id': None
            })
            if pending_count >= 5:
                return jsonify({
                    "error": "Free plan limit reached: you can only have 5 pending posts at a time. Delete or wait for pending posts to be published, or upgrade to Pro."
                }), 403
    except Exception as e:
        logging.error(f"Error checking plan limits: {e}")

    # Explicit str cast — content is validated non-None above, this narrows the type for static analysis
    content = str(content)
    platform = str(platform)
    schedule_time = str(schedule_time)

    if platform == 'linkedin' and len(content) > 3000:
        return jsonify({"error": "LinkedIn posts cannot exceed 3,000 characters. Please shorten your post."}), 400

    if platform == 'twitter' and len(content) > 280:
        # Wrap text into 270 char chunks to leave room for numbering
        parts = textwrap.wrap(content, 270, break_long_words=False, replace_whitespace=False)

        # Add primary post
        parent_id = database.add_post(user_id, parts[0], platform, schedule_time, status, image_url, url=url, recurrence=recurrence)

        # Add subsequent parts linked to parent
        for i in range(1, len(parts)):
            part = parts[i]
            database.add_post(user_id, part, platform, schedule_time, status, parent_id=parent_id)

        return jsonify({
            "message": f"Thread scheduled with {len(parts)} parts",
            "id": parent_id
        }), 201
    else:
        post_id = database.add_post(user_id, content, platform, schedule_time, status, image_url, url=url, recurrence=recurrence)
        return jsonify({
            "message": "Post scheduled successfully",
            "id": post_id
        }), 201

@app.route('/api/posts/<post_id>', methods=['DELETE'])
@login_required
def delete_post(post_id):
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401
        
    # Check ownership
    post = database.get_post_by_id(post_id)
    if not post or str(post['user_id']) != user_id:
        return jsonify({"error": "Post not found or access denied"}), 404
        
    database.delete_post(post_id)
    return jsonify({"message": f"Post {post_id} deleted successfully"})

@app.route('/api/posts/<post_id>', methods=['PUT'])
@login_required
def update_post(post_id):
    """Update an existing post's editable fields if owned by user"""
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401
        
    data = request.json
    if not data:
        return jsonify({"error": "No data provided"}), 400

    post = database.get_post_by_id(post_id)
    if not post or str(post['user_id']) != user_id:
        return jsonify({"error": "Post not found or access denied"}), 404

    success = database.update_post(
        post_id,
        content=data.get('content'),
        platform=data.get('platform'),
        schedule_time=data.get('scheduleTime'),
        image_url=data.get('imageUrl'),
        url=data.get('url'),
        recurrence=data.get('recurrence'),
        status=data.get('status')
    )

    if success:
        logging.info(f"Post {post_id} updated by user {user_id}")
        return jsonify({"message": "Post updated successfully", "id": post_id})
    else:
        return jsonify({"error": "Nothing to update"}), 400



@app.route('/api/posts/<post_id>/retry', methods=['POST'])
@login_required
def retry_post(post_id):
    """Reset a failed post back to pending status for current user"""
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401
        
    post = database.get_post_by_id(post_id)
    if not post or str(post['user_id']) != user_id:
        return jsonify({"error": "Post not found or access denied"}), 404
    
    # Update status to pending and set schedule time to now
    now_utc = datetime.now(timezone.utc).isoformat()
    
    success = database.update_post(
        post_id, 
        status='pending', 
        schedule_time=now_utc
    )
    
    if success:
        logging.info(f"Post {post_id} reset to pending for retry by user {user_id}")
        return jsonify({"message": "Post rescheduled for immediate retry", "id": post_id})
    else:
        return jsonify({"error": "Failed to update post"}), 500

@app.route('/api/upload', methods=['POST'])
@login_required
def upload_file():
    logging.info("Received image upload request.")
    if 'file' not in request.files:
        logging.warning("No 'file' key in request.files")
        return jsonify({"error": "No file part in request"}), 400
    
    file = request.files['file']
    if file.filename == '':
        logging.warning("User submitted empty filename")
        return jsonify({"error": "No selected file"}), 400
    
    if file and allowed_file(file.filename):
        safe_name = safe_filename(file.filename)
        if not safe_name:
            logging.error(f"Could not generate safe filename for: {file.filename}")
            return jsonify({"error": "Invalid filename format"}), 400
            
        filename = f"{uuid.uuid4().hex}_{safe_name}"
        # Ensure absolute path for reliability
        upload_dir = os.path.abspath(app.config['UPLOAD_FOLDER'])
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, filename)
        
        try:
            logging.info(f"Saving uploaded file to: {file_path}")
            file.save(file_path)
            logging.info(f"File saved successfully: {filename}")
            return jsonify({"url": f"/static/uploads/{filename}"})
        except Exception as e:
            logging.error(f"Failed to save file: {str(e)}", exc_info=True)
            return jsonify({"error": f"Failed to save file: {str(e)}"}), 500
    
    logging.warning(f"File type not allowed or file is empty: {file.filename}")
    return jsonify({"error": "File type not allowed. Allowed: png, jpg, jpeg, gif, webp"}), 400

@app.route('/api/generate-caption', methods=['POST'])
@login_required
def generate_caption():
    data = request.get_json(silent=True) or {}
    idea = data.get('idea', '')
    platform = data.get('platform', 'twitter')
    tone = data.get('tone', 'professional')  # professional, casual, witty

    if not idea:
        return jsonify({"error": "Idea is required"}), 400

    platform_hints = {
        'twitter': 'Keep it under 270 characters. Add relevant hashtags and emojis. Make it punchy and engaging.',
        'linkedin': 'Write 3-5 sentences in a professional tone. Add 2-3 hashtags. Encourage engagement with a question.',
        'facebook': 'Write a conversational, friendly post. Can be longer. Add emojis. Encourage comments or shares.'
    }
    hint = platform_hints.get(platform, platform_hints['twitter'])

    prompt = (
        f"Write a {tone} social media caption for {platform} about: {idea}.\n"
        f"Instructions: {hint}\n"
        f"Return only the caption text, no explanation."
    )

    # --- 1. Try Ollama (local) ---
    ollama_url = os.getenv('OLLAMA_API_URL', '').rstrip('/')
    ollama_model = os.getenv('OLLAMA_MODEL', 'gemma2:2b')
    if ollama_url:
        try:
            logging.info(f"Generating caption with Ollama ({ollama_model})...")
            resp = requests.post(
                f"{ollama_url}/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False},
                timeout=30
            )
            if resp.status_code == 200:
                result = resp.json()
                caption = result.get('response', '').strip()
                if caption:
                    logging.info("Caption generated successfully via Ollama.")
                    return jsonify({"caption": caption, "source": "ollama"})
                logging.warning("Ollama returned empty response.")
            else:
                logging.warning(f"Ollama returned status {resp.status_code}: {resp.text[:200]}")
        except requests.exceptions.ConnectionError:
            logging.warning("Ollama is not running or unreachable. Falling back to Gemini.")
        except Exception as e:
            logging.error(f"Ollama caption generation error: {e}")

    # --- 2. Try Gemini API (cloud fallback) ---
    gemini_key = os.getenv('GEMINI_API_KEY', '')
    if gemini_key:
        try:
            logging.info("Generating caption with Gemini API...")
            import google.generativeai as genai
            genai.configure(api_key=gemini_key)
            model = genai.GenerativeModel('gemini-1.5-flash')
            response = model.generate_content(prompt)
            caption = response.text.strip()
            if caption:
                logging.info("Caption generated successfully via Gemini.")
                return jsonify({"caption": caption, "source": "gemini"})
        except Exception as e:
            logging.error(f"Gemini caption generation error: {e}")

    # --- 3. Rule-based fallback ---
    logging.info("Using rule-based caption fallback.")
    if platform == 'twitter':
        caption = f"🚀 {idea} is changing the game! Here's what you need to know. #innovation #tech #trending"
    elif platform == 'linkedin':
        caption = (
            f"I've been thinking deeply about {idea} lately.\n\n"
            f"The shift happening in this space is undeniable — and those who adapt early will lead the way.\n\n"
            f"What's your take on this? Drop your thoughts below. 👇\n\n"
            f"#{idea.replace(' ', '')} #ProfessionalGrowth #Leadership"
        )
    else:
        caption = f"✨ Have you heard about {idea}? It's something worth exploring! What do you think? Share your thoughts below! 👇 #trending"

    return jsonify({"caption": caption, "source": "rule-based"})

# --- Authentication Routes ---

@app.route('/auth/twitter')
@login_required
def auth_twitter():
    """Initiate Twitter OAuth 1.0a flow"""
    api_key = os.getenv("TWITTER_API_KEY")
    api_secret = os.getenv("TWITTER_API_SECRET")
    callback_url = os.getenv("TWITTER_REDIRECT_URI")
    
    if not api_key or not api_secret:
        return "Twitter API keys not configured in .env", 500
        
    auth = tweepy.OAuth1UserHandler(api_key, api_secret, callback=callback_url)
    try:
        auth_url = auth.get_authorization_url()
        session['twitter_request_token'] = auth.request_token
        return redirect(auth_url)
    except Exception as e:
        logging.error(f"Error starting Twitter auth: {e}")
        return f"Error: {e}", 500

# Handled by unified /callback above

@app.route('/auth/linkedin')
@login_required
def auth_linkedin():
    """Initiate LinkedIn OAuth 2.0 flow"""
    client_id = os.getenv("LINKEDIN_CLIENT_ID")
    redirect_uri = os.getenv("LINKEDIN_REDIRECT_URI")
    
    if not client_id or not redirect_uri:
        return "LinkedIn Client ID or Redirect URI not configured", 500
        
    # Using openid and w_member_social scopes
    scope = "openid profile email w_member_social"
    state = uuid.uuid4().hex
    session['linkedin_state'] = state
    
    logging.info(f"LinkedIn Auth Request - Live Client ID from OS Env: {client_id}")
    
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": scope,
        "prompt": "consent"
    }
    
    auth_url = f"https://www.linkedin.com/oauth/v2/authorization?{urllib.parse.urlencode(params)}"
    
    response = redirect(auth_url)
    # Prevent browser caching of the 302 redirect
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

# Simplified callback above

@app.route('/auth/facebook')
@login_required
def auth_facebook():
    """Initiate Facebook OAuth 2.0 flow"""
    app_id = FB_APP_ID
    if not app_id:
        return "Facebook App ID not configured", 500
    
    # Use dedicated callback and scopes that work without App Review
    # Full page management scopes
    scopes = ["public_profile", "email", "pages_show_list", "pages_manage_posts", "pages_read_engagement"]
    scope_string = ",".join(scopes)
    
    state = str(uuid.uuid4())
    session['facebook_state'] = state
    fb_redirect_uri = os.getenv('FACEBOOK_REDIRECT_URI') or (REDIRECT_URI.replace('/callback', '/auth/facebook/callback') if REDIRECT_URI else None)
    if not fb_redirect_uri:
        return "FACEBOOK_REDIRECT_URI not configured in .env", 500
    
    params = {
        "client_id": app_id,
        "redirect_uri": fb_redirect_uri,
        "scope": scope_string,
        "state": state,
        "response_type": "code"
    }
    
    auth_url = f"https://www.facebook.com/v19.0/dialog/oauth?{urllib.parse.urlencode(params)}"
    logging.info(f"Facebook Auth - Redirecting to: {auth_url}")
    return redirect(auth_url)


@app.route('/api/bulk-schedule', methods=['POST'])
@login_required
@limiter.limit("5 per minute")
def bulk_schedule():
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    
    file = request.files['file']
    if not file.filename or not file.filename.endswith('.csv'):
        return jsonify({"error": "Please upload a CSV file"}), 400
        
    import csv
    import io
    
    try:
        user_id = get_current_user_id()
        stream = io.StringIO(file.stream.read().decode("UTF8"), newline=None)
        csv_input = csv.DictReader(stream)
        count = 0
        for row in csv_input:
            content = row.get("content")
            platform = row.get("platform")
            schedule_time = row.get("scheduleTime")
            if content and platform and schedule_time:
                database.add_post(user_id, content, platform, schedule_time, status='pending')
                count += 1
                
        return jsonify({"message": f"Successfully scheduled {count} posts"}), 201
    except Exception as e:
        return jsonify({"error": f"Error processing CSV: {e}"}), 500

@app.route('/api/drafts', methods=['GET'])
@login_required
def get_drafts():
    user_id = get_current_user_id()
    drafts = database.get_drafts(user_id)
    return jsonify([dict(row) for row in drafts if row is not None])

@app.route('/api/analytics', methods=['GET'])
@login_required
def get_analytics():
    user_id = get_current_user_id()
    return jsonify(database.get_analytics(user_id))

@app.route('/api/upgrade', methods=['POST'])
@login_required
def upgrade_plan():
    user_id = get_current_user_id()
    data = request.json or {}
    plan = data.get("plan", "pro")
    
    success_url = request.host_url + "scheduler?payment=success"
    cancel_url = request.host_url + "scheduler?payment=cancel"
    
    url = payments.create_checkout_session(user_id, plan, success_url, cancel_url)
    if url:
        return jsonify({"url": url})
    return jsonify({"error": "Failed to create checkout session"}), 500

@app.route('/api/webhook/stripe', methods=['POST'])
def stripe_webhook():
    payload = request.data
    sig_header = request.headers.get('Stripe-Signature')
    
    result, error = payments.handle_webhook(payload, sig_header)
    if error:
        return jsonify({"error": error}), 400
        
    if result and result.get("action") == "upgrade":
        user_id = result["user_id"]
        db = database.get_db()
        db.users.update_one({"user_id": user_id}, {"$set": {"plan": result["plan"]}})
        
    return jsonify({"status": "success"}), 200

@app.route('/api/profile', methods=['GET', 'PUT'])
@login_required
def handle_profile():
    user_id = get_current_user_id()
    db = database.get_db()
    
    if request.method == 'GET':
        user = db.users.find_one({"user_id": user_id}, {"password_hash": 0, "password_salt": 0, "_id": 0})
        return jsonify(user)
        
    if request.method == 'PUT':
        data = request.json or {}
        update_data = {}
        if "name" in data: update_data["name"] = data["name"]
        
        if data.get("current_password") and data.get("new_password"):
            user = db.users.find_one({"user_id": user_id})
            if not user:
                return jsonify({"error": "User not found"}), 404
            stored_hash = user.get("password_hash")
            salt = user.get("password_salt")
            
            if salt:
                curr_hash = hashlib.pbkdf2_hmac('sha256', data["current_password"].encode(), salt.encode(), 260000).hex()
            else:
                curr_hash = hashlib.sha256(data["current_password"].encode()).hexdigest()
                
            if curr_hash == stored_hash:
                new_salt = secrets.token_hex(16)
                new_hash = hashlib.pbkdf2_hmac('sha256', data["new_password"].encode(), new_salt.encode(), 260000).hex()
                update_data["password_hash"] = new_hash
                update_data["password_salt"] = new_salt
            else:
                return jsonify({"error": "Incorrect current password"}), 400
                
        if update_data:
            db.users.update_one({"user_id": user_id}, {"$set": update_data})
            
        return jsonify({"message": "Profile updated"})

@app.route('/api/auth/reset-password', methods=['POST'])
def request_password_reset():
    email = (request.json or {}).get("email")
    if not email: return jsonify({"error": "Email required"}), 400
    
    db = database.get_db()
    user = db.users.find_one({"email": email})
    if user:
        token = secrets.token_urlsafe(32)
        db.password_resets.insert_one({
            "email": email,
            "token": token,
            "created_at": datetime.now(timezone.utc)
        })
        reset_link = f"{request.host_url}auth/reset-password?token={token}"
        notifier.notify_password_reset(email, reset_link)
        
    return jsonify({"message": "If that email exists, a reset link was sent."})

@app.route('/api/auth/confirm-reset', methods=['POST'])
def confirm_password_reset():
    data = request.json or {}
    token = data.get("token")
    new_password = data.get("new_password")
    
    if not token or not new_password:
        return jsonify({"error": "Token and new password are required"}), 400
    
    db = database.get_db()
    reset = db.password_resets.find_one({"token": token})
    if not reset:
        return jsonify({"error": "Invalid or expired token"}), 400
        
    new_salt = secrets.token_hex(16)
    new_hash = hashlib.pbkdf2_hmac('sha256', new_password.encode(), new_salt.encode(), 260000).hex()
    
    db.users.update_one({"email": reset["email"]}, {"$set": {"password_hash": new_hash, "password_salt": new_salt}})
    db.password_resets.delete_many({"email": reset["email"]})
    
    return jsonify({"message": "Password updated. You can now login."})

@app.route('/auth/instagram')
@login_required
def auth_instagram():
    """Initiate Instagram OAuth 2.0 flow"""
    app_id = os.getenv("INSTAGRAM_APP_ID")
    if not app_id:
        return "Instagram App ID not configured", 500
    
    scopes = ["instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement"]
    scope_string = ",".join(scopes)
    
    state = str(uuid.uuid4())
    session['instagram_state'] = state
    redirect_uri = os.getenv('INSTAGRAM_REDIRECT_URI')
    
    params = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "scope": scope_string,
        "state": state,
        "response_type": "code"
    }
    
    auth_url = f"https://www.facebook.com/v19.0/dialog/oauth?{urllib.parse.urlencode(params)}"
    return redirect(auth_url)

@app.route("/auth/instagram/callback")
def instagram_callback():
    code = request.args.get("code")
    state = request.args.get("state")
    if not code:
        return redirect("/scheduler")
        
    try:
        app_id = os.getenv("INSTAGRAM_APP_ID")
        app_secret = os.getenv("INSTAGRAM_APP_SECRET")
        redirect_uri = os.getenv('INSTAGRAM_REDIRECT_URI')
        
        token_url = (
            f"https://graph.facebook.com/v19.0/oauth/access_token"
            f"?client_id={app_id}"
            f"&redirect_uri={redirect_uri}"
            f"&client_secret={app_secret}"
            f"&code={code}"
        )
        response = requests.get(token_url)
        token_data = response.json()
        access_token = token_data.get('access_token')
        
        if not access_token:
            return "Failed to get access token", 400
            
        pages_url = f"https://graph.facebook.com/v19.0/me/accounts?access_token={access_token}"
        pages_resp = requests.get(pages_url).json()
        pages = pages_resp.get("data", [])
        
        ig_user_id = None
        for page in pages:
            page_id = page['id']
            ig_resp = requests.get(f"https://graph.facebook.com/v19.0/{page_id}?fields=instagram_business_account&access_token={access_token}").json()
            if 'instagram_business_account' in ig_resp:
                ig_user_id = ig_resp['instagram_business_account']['id']
                break
                
        if not ig_user_id:
            return "No Instagram Business Account linked to your Facebook pages.", 400
            
        ig_info = requests.get(f"https://graph.facebook.com/v19.0/{ig_user_id}?fields=username&access_token={access_token}").json()
        username = ig_info.get("username", "Instagram User")
        
        user_id = get_current_user_id()
        database.save_instagram_credentials(user_id, ig_user_id, access_token, username)
        
        return redirect("/scheduler")
    except Exception as e:
        return f"Instagram Auth failed: {e}", 500


if __name__ == '__main__':
    logging.info("Starting Social Media Scheduler on port 5001...")
    # Port 5001 is used to avoid conflicts with other local services
    app.run(host="0.0.0.0", port=5001, debug=True)
