import logging
from flask import Flask, request, jsonify, send_from_directory
from apscheduler.schedulers.background import BackgroundScheduler
from database import init_db, add_post, get_all_posts, get_stats, delete_post
from scheduler import check_and_publish_posts
from datetime import datetime, timezone
import atexit
import os

# Configure basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

app = Flask(__name__)

# Initialize database
init_db()

# Set up APScheduler
scheduler = BackgroundScheduler()
scheduler.add_job(func=check_and_publish_posts, trigger="interval", seconds=60)
scheduler.start()

# Shut down the scheduler when exiting the app
atexit.register(lambda: scheduler.shutdown(wait=False))


@app.route('/')
def index_page():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(root_dir, 'index.html')
    logging.info(f"Serving index.html from: {file_path}")
    if not os.path.exists(file_path):
        logging.error(f"index.html NOT FOUND at {file_path}")
    return send_from_directory(root_dir, 'index.html')

VALID_PLATFORMS = {'facebook', 'linkedin', 'twitter'}

@app.after_request
def after_request(response):
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.headers.add('Access-Control-Allow-Headers', 'Content-Type,Authorization')
    response.headers.add('Access-Control-Allow-Methods', 'GET,PUT,POST,DELETE,OPTIONS')
    return response

@app.route('/api/posts', methods=['GET'])
def list_posts():
    posts = get_all_posts()
    return jsonify([dict(post) for post in posts])

@app.route('/api/stats', methods=['GET'])
def dashboard_stats():
    return jsonify(get_stats())

@app.route('/api/posts/<int:post_id>', methods=['DELETE'])
def remove_post(post_id):
    try:
        delete_post(post_id)
        return jsonify({"message": "Post deleted successfully"}), 200
    except Exception as e:
        logging.error(f"Error deleting post {post_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route('/api/schedule-post', methods=['POST', 'OPTIONS'])
def schedule_post():
    if request.method == 'OPTIONS':
        return '', 200

    data = request.get_json()
    if not data:
        return jsonify({"error": "Invalid JSON"}), 400
        
    content = data.get('content')
    platform = data.get('platform')
    schedule_time_str = data.get('scheduleTime')
    
    if not content or not platform or not schedule_time_str:
        return jsonify({"error": "Missing required fields: content, platform, scheduleTime"}), 400
        
    if platform not in VALID_PLATFORMS:
        return jsonify({"error": f"Invalid platform. Must be one of: {', '.join(VALID_PLATFORMS)}"}), 400
        
    try:
        # Standardize scheduleTime to standard UTC ISO 8601 string for accurate DB comparison
        if schedule_time_str.endswith('Z'):
            schedule_time_str = schedule_time_str[:-1] + '+00:00'
        
        schedule_time = datetime.fromisoformat(schedule_time_str)
        normalized_time = schedule_time.astimezone(timezone.utc).isoformat()
    except ValueError:
        return jsonify({"error": "Invalid scheduleTime format. Must be a valid ISO 8601 datetime string."}), 400
        
    try:
        post_id = add_post(content, platform, normalized_time)
        return jsonify({
            "message": "Post scheduled successfully",
            "postId": post_id,
            "status": "pending",
            "scheduleTime": normalized_time
        }), 201
    except Exception as e:
        logging.error(f"Error scheduling post: {e}")
        return jsonify({"error": "Internal server error"}), 500

if __name__ == '__main__':
    # use_reloader=False is important here to prevent the scheduler from running twice in Flask dev mode
    app.run(debug=True, use_reloader=False, host='0.0.0.0', port=5000)
