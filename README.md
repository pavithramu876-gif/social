# 🚀 OmniScheduler: AI-Powered Multi-Platform Social Media Scheduler

OmniScheduler is a production-ready, full-stack Python Flask and MongoDB application designed to automate, schedule, and optimize social media publishing. Utilizing state-of-the-art Generative AI (Google Gemini) and platform native APIs (Twitter/X, LinkedIn, Facebook Pages), OmniScheduler offers an unified dashboard for content creators to draft, generate, queue, and automatically dispatch high-performing posts.

---

## 🌟 Key Features & Architecture Highlights

- **🤖 AI-Assisted Content Generation**: Deeply integrated with **Google Gemini (google-generativeai)** to write, refine, and brainstorm highly engaging posts based on prompt inputs.
- **🔗 True Multi-Platform Sync**: Native integrations with:
  - **Twitter/X**: Full thread orchestration (splitting content automatically into 280-char chunks for threaded replies).
  - **LinkedIn**: Media and commentary publishing secured via modern **OAuth 2.0 PKCE**.
  - **Facebook Pages**: Native feed updates and high-resolution photo uploads using Facebook Graph API.
- **🛡️ High-Reliability Task Queue**: Built with a **MongoDB-based transactional claim lock**. The background worker uses `find_one_and_update` state claims to prevent race conditions or double-publishing in multi-process environments.
- **💎 Premium Glassmorphic Dashboard**: A fully responsive frontend with smooth animations, custom charts, real-time post queues, link preview extraction (regex-based OpenGraph scraper), and instant scheduling.
- **📦 Containerized Orchestration**: Complete Docker and Docker Compose workflows, providing instant single-command local deployments.

---

## 🛠️ Tech Stack & Key Libraries

- **Backend Framework**: Python 3.10 + Flask (WSGI Web Server)
- **Production Server**: Gunicorn (Green Unicorn)
- **Database**: MongoDB (indexes optimized for user queries and queue scans)
- **Platform Clients**: Tweepy (Twitter API v2 & v1.1), Requests-OAuthlib (OAuth 1.0a & OAuth 2.0)
- **AI Engine**: Google Generative AI (Gemini 1.5 Flash)
- **Infrastructure**: Docker, Docker Compose, Render Blueprint (`render.yaml`)

---

## 📁 System Architecture

```
                       ┌─────────────────────────┐
                       │   Glassmorphic UI       │
                       │ (HTML5/CSS3/JavaScript) │
                       └────────────┬────────────┘
                                    │ HTTP Requests
                                    ▼
                       ┌─────────────────────────┐
                       │      Flask Server       │
                       │     (Gunicorn WSGI)     │
                       └────────────┬────────────┘
                                    ├──────────────────────────────┐
                                    │ Write / Read                 │
                                    ▼                              ▼
                       ┌─────────────────────────┐    ┌─────────────────────────┐
                       │    MongoDB Database     │    │ Background Task Worker  │
                       │ (User & Post Metadata)  │    │  (Claim & Post Loop)    │
                       └─────────────────────────┘    └────────────┬────────────┘
                                                                   │
                                           Publish Operations      │
                                    ┌──────────────────────────────┼──────────────────────────────┐
                                    ▼                              ▼                              ▼
                         ┌────────────────────┐         ┌────────────────────┐         ┌────────────────────┐
                         │   Twitter/X API    │         │   LinkedIn API     │         │   Facebook Graph   │
                         └────────────────────┘         └────────────────────┘         └────────────────────┘
```

---

## ⚡ Quick Start (Local Setup)

### Option A: Running with Docker Compose (Recommended)
This is the fastest way to spin up the entire application along with a containerized MongoDB instance.

1. **Clone the repository**:
   ```bash
   git clone https://github.com/yourusername/social_media_scheduler.git
   cd social_media_scheduler
   ```

2. **Configure Environment Variables**:
   Copy `.env.example` to `.env` and supply your API credentials:
   ```bash
   cp .env.example .env
   ```

3. **Launch the stack**:
   ```bash
   docker-compose up --build
   ```
   Access the dashboard instantly at `http://localhost:5001`.

---

### Option B: Manual Setup
If you want to run it directly on your machine:

1. **Create and activate a virtual environment**:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS/Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure Environment Variables**:
   Ensure local MongoDB is running (`mongodb://localhost:27017/`) or configure the `MONGO_URI` in `.env`.

4. **Launch the application**:
   ```bash
   python app.py
   ```
   Open `http://localhost:5001` in your browser.

---

## 💻 Usage Guide

Once your application is running and you have connected your social accounts, here's how to navigate and use OmniScheduler:

### 1. Dashboard Overview
Upon logging in, you'll land on the main **Scheduler Dashboard**. This view gives you a quick summary of:
- **Upcoming Posts:** Scheduled content that is waiting in the queue.
- **Recent Activity:** Recently published posts and their status.
- **Platform Status:** Which social platforms (Twitter, LinkedIn, Facebook) are currently authenticated and active.

### 2. Creating a Post
Click on the **"New Post"** button to open the composer. 
- **Select Platforms**: Check the boxes for Twitter, LinkedIn, or Facebook to determine where the post should go.
- **Drafting Content**: Type your post manually, or use the **AI Assistant** (powered by Gemini) to generate engaging text based on a short prompt.
- **Media Upload**: Attach images or videos directly to your post.
- **Preview**: OmniScheduler automatically provides a platform-specific preview (e.g., splitting long text into Twitter threads).

### 3. Using the AI Assistant
In the post composer, locate the AI section:
- Enter a topic or a rough idea (e.g., "Write a professional post about the benefits of remote work").
- Click **"Generate"**. The AI will return optimized content with appropriate hashtags and emojis.
- You can regenerate or edit the text before finalizing.

### 4. Scheduling vs. Publishing Immediately
- **Publish Now**: Click the immediate publish button to instantly send the post to selected platforms.
- **Schedule for Later**: Select a specific date and time from the calendar picker. The post will be saved in the database and picked up by the background worker exactly when scheduled.

### 5. Managing the Queue
Navigate to the **"Queue"** tab to see all pending posts.
- You can **Edit** a scheduled post (change text, time, or platforms) before it goes live.
- You can **Delete/Cancel** a scheduled post to prevent it from publishing.

---

## 🔑 Developer API Configurations

To connect social platforms, you will need to register developer accounts. Make sure to configure the **Redirect URIs** exactly as follows in your developer dashboards (replace `your-domain.com` with your production URL or ngrok tunnel URL during local testing):

### 1. Twitter/X API Setup
- Go to [Twitter Developer Portal](https://developer.twitter.com).
- Create a project and an App. Enable **OAuth 1.0a** (required by Tweepy for credential collection).
- Set the Callback URL to: `https://your-domain.com/auth/twitter/callback`
- Add to `.env`:
  ```env
  TWITTER_API_KEY=your_api_key
  TWITTER_API_SECRET=your_api_secret
  ```

### 2. LinkedIn API Setup
- Go to [LinkedIn Developer Portal](https://developer.linkedin.com).
- Create an app and associate it with a LinkedIn Page.
- Enable **Sign In with LinkedIn (OIDC)** and **Share on LinkedIn** products.
- Under **Auth**, add redirect URI: `https://your-domain.com/auth/linkedin/callback`
- Add to `.env`:
  ```env
  LINKEDIN_CLIENT_ID=your_client_id
  LINKEDIN_CLIENT_SECRET=your_client_secret
  LINKEDIN_REDIRECT_URI=https://your-domain.com/auth/linkedin/callback
  ```

### 3. Facebook Pages API Setup
- Go to [Meta for Developers](https://developers.facebook.com).
- Create a **Business** or **Consumer** App.
- Add **Facebook Login** product. Configure it for Web.
- Set the Valid OAuth Redirect URIs to: `https://your-domain.com/auth/facebook/callback`
- Request permissions: `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`.
- Add to `.env`:
  ```env
  FACEBOOK_APP_ID=your_app_id
  FACEBOOK_APP_SECRET=your_app_secret
  FACEBOOK_REDIRECT_URI=https://your-domain.com/auth/facebook/callback
  ```

### 4. Google Gemini API Setup
- Go to [Google AI Studio](https://aistudio.google.com).
- Generate a new API Key.
- Add to `.env`:
  ```env
  GOOGLE_API_KEY=your_gemini_api_key
  ```

---

## 🌐 Production Cloud Hosting

This repository is optimized for easy deployment on **Render**, **Railway**, or **Fly.io**.

### Hosting on Render (using Render Blueprints)
OmniScheduler includes a `render.yaml` configuration that sets up a production Web service connected to Gunicorn.

1. **Host MongoDB**: Spin up a free MongoDB cluster on [MongoDB Atlas](https://www.mongodb.com/products/platform/atlas-database) and copy your connection string.
2. **Deploy to Render**:
   - Create a new Blueprint on Render and link your Github repository.
   - Render will automatically read `render.yaml` and prompt you for environment variables.
   - Input your MongoDB Atlas URI in `MONGO_URI`.
   - Complete the rest of the OAuth environment variables.
3. **Save and Deploy**: Render will build the Docker container and start Gunicorn. Your app will be live on a secure HTTPS address!

---

## 📄 License
This project is licensed under the MIT License - see the LICENSE file for details.
