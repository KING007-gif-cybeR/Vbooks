# Timbuktu Books

Flask bookstore using the existing Supabase project xeesaugccxhqephesdrh (eu-west-1). Features: catalogue, categories, search, Supabase Auth sign-up/sign-in, shopping bag, checkout via existing place_order RPC, order history and admin book creation.

## Run locally
1. Python 3.11+
2. Create and activate a virtual environment.
3. pip install -r requirements.txt
4. Copy .env.example to .env and set SUPABASE_URL, SUPABASE_ANON_KEY, and a strong FLASK_SECRET_KEY.
5. python app.py

Never put the Supabase service-role/secret key in this app or commit .env.

## Supabase
The existing project already contains profiles, categories, books, orders, order_items, cart_items and the public book-covers bucket. The app expects the existing place_order RPC. Review its SECURITY DEFINER exposure and ownership checks before production.

## Admin
Set profiles.role='admin' for a trusted user's auth UUID from the Supabase SQL editor. Public signup cannot grant admin rights.

## Deploy
Run gunicorn app:app and configure the environment variables in your hosting provider. Payment gateway, image-upload UI, shipping calculation, notifications, automated tests and production security review remain follow-up work.
