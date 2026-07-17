import requests
import os
from dotenv import load_dotenv

# Load env
env_path = os.path.join(os.getcwd(), '.env')
load_dotenv(env_path, override=True)

def test_redirect():
    # We want to see where /auth/linkedin redirects to
    try:
        # Use allow_redirects=False to see the Location header
        response = requests.get('http://localhost:8000/auth/linkedin', allow_redirects=False)
        location = response.headers.get('Location')
        print(f"Redirect Location: {location}")
        
        if location:
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(location)
            params = parse_qs(parsed.query)
            print("\nExtracted Parameters:")
            for k, v in params.items():
                print(f"  {k}: {v[0]}")
                
            # Check for common issues
            client_id = os.getenv('LINKEDIN_CLIENT_ID')
            if params.get('client_id') and params.get('client_id')[0] != client_id:
                print(f"\nWARNING: Client ID mismatch! URL has {params.get('client_id')[0]}, Env has {client_id}")
            else:
                print("\nClient ID matches env.")
                
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_redirect()
