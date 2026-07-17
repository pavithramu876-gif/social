import os
import logging
import stripe
from dotenv import load_dotenv

env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(env_path, override=True)

stripe.api_key = os.getenv("STRIPE_SECRET_KEY")

def create_checkout_session(user_id, plan, success_url, cancel_url):
    """Create a Stripe checkout session for upgrading to a specific plan."""
    if not stripe.api_key:
        logging.error("STRIPE_SECRET_KEY not configured.")
        return None
        
    try:
        # Define prices mapping based on plan
        # In a real app, these price IDs would come from your Stripe Dashboard or env vars
        prices = {
            'pro': os.getenv('STRIPE_PRICE_PRO', 'price_12345'), # Replace with actual Price ID
        }
        
        if plan not in prices:
            raise ValueError(f"Unknown plan: {plan}")

        session = stripe.checkout.Session.create(
            payment_method_types=['card'],
            line_items=[{
                'price': prices[plan],
                'quantity': 1,
            }],
            mode='subscription',
            success_url=success_url,
            cancel_url=cancel_url,
            client_reference_id=user_id,
        )
        return session.url
    except Exception as e:
        logging.error(f"Error creating Stripe checkout session: {e}")
        return None

def handle_webhook(payload, sig_header):
    """Handle incoming Stripe webhook events to upgrade users."""
    webhook_secret = os.getenv('STRIPE_WEBHOOK_SECRET')
    if not webhook_secret:
        logging.error("STRIPE_WEBHOOK_SECRET not configured.")
        return None, "Webhook secret not configured"
        
    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, webhook_secret
        )
    except ValueError as e:
        return None, "Invalid payload"
    except stripe.error.SignatureVerificationError as e:
        return None, "Invalid signature"

    # Handle the checkout.session.completed event
    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        user_id = session.get('client_reference_id')
        
        if user_id:
            logging.info(f"Payment successful for user {user_id}. They should be upgraded to pro.")
            return {
                "user_id": user_id,
                "action": "upgrade",
                "plan": "pro" # You can derive this from session data if multiple paid plans exist
            }, None
            
    elif event['type'] == 'customer.subscription.deleted':
        subscription = event['data']['object']
        # You would need to map customer ID to user ID here if client_reference_id isn't available
        # Usually, you store Stripe Customer ID in your database when they subscribe
        # For simplicity, we just return the event type
        return {"event": "subscription.deleted", "customer": subscription.get('customer')}, None

    return {"event": event['type']}, None

def get_customer_portal_url(customer_id, return_url):
    """Get URL for Stripe Customer Portal to manage subscriptions."""
    if not stripe.api_key:
        return None
        
    try:
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=return_url,
        )
        return session.url
    except Exception as e:
        logging.error(f"Error creating customer portal session: {e}")
        return None
