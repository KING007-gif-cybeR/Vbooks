# Timbuktu Books

Flask bookstore using the existing Supabase project xeesaugccxhqephesdrh (eu-west-1). Features: catalogue, categories, search, Supabase Auth sign-up/sign-in, shopping bag, checkout via existing place_order RPC, order history and admin book creation.

## Try the Android demo

**[Download the Timbuktu Books Android APK](https://github.com/KING007-gif-cybeR/Vbooks/releases/download/android-demo-latest/app-debug.apk)**

[View all Android demo release details](https://github.com/KING007-gif-cybeR/Vbooks/releases/tag/android-demo-latest).

This is a demo Android WebView app that opens the Timbuktu Books website. It requires an internet connection and is not an offline/native reading app or a Play Store release. Android may ask you to allow installation from your browser or file manager. Only install APKs you trust.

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
Run gunicorn app:app and configure the environment variables in your hosting provider. Payment gateway, image-upload UI, shipping calculation, automated tests and production security review remain follow-up work. Order email notifications support Gmail SMTP or Resend. For Gmail, use petersello224@gmail.com as SMTP_USERNAME and ORDER_NOTIFICATION_EMAIL, with SMTP_HOST=smtp.gmail.com, SMTP_PORT=465, and SMTP_PASSWORD set to a Google App Password generated for that same Gmail account (not your normal Gmail password). The buyer receives a confirmation at their signed-in account email; the store inbox receives a new-order alert. Gmail SMTP is used when its username and password are configured; otherwise the app can use Resend with RESEND_API_KEY and EMAIL_FROM on a verified sending domain. Email delivery is best-effort and does not undo a successfully placed order. Never commit credentials.
