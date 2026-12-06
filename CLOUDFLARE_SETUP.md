# Cloudflare deployment setup

This branch introduces a Cloudflare Worker API and static storefront while keeping the existing Supabase project as the database/auth/storage provider. It does not migrate, overwrite, or delete Supabase records.

## Required GitHub Actions secrets

Add these repository secrets under **Settings → Secrets and variables → Actions**:

- `CLOUDFLARE_API_TOKEN`: a Cloudflare API token scoped to this account with permission to edit Workers Scripts.
- `CLOUDFLARE_ACCOUNT_ID`: the account ID shown in the Cloudflare dashboard.

## Required Worker secrets / variables

Set these under **Workers & Pages → timbuktu-books → Settings → Variables and Secrets**:

- `SUPABASE_URL`: `https://xeesaugccxhqephesdrh.supabase.co`
- `SUPABASE_ANON_KEY`: the Supabase anon/publishable key (never the service-role key)
- `RESEND_API_KEY`: optional; required for transactional email through Resend
- `EMAIL_FROM`: verified sender address required by Resend
- `ORDER_NOTIFICATION_EMAIL`: store inbox; defaults to `petersello224@gmail.com`

Gmail SMTP is not supported inside Workers because the Worker runtime does not provide raw SMTP sockets. Use an email HTTP API such as Resend and configure a verified sender. Do not paste secrets into source code, commit them, or put them in the Android app.

## Deployment

After the secrets and Worker variables are set, the GitHub Actions workflow deploys the Worker to the account's free `workers.dev` hostname. The account's current hostname is `baloyisello48.workers.dev`, so the expected app URL is `https://timbuktu-books.baloyisello48.workers.dev` if the Worker name remains `timbuktu-books`.

## Important compatibility notes

- The current Flask/Jinja application remains unchanged. This branch adds a separate Worker implementation; it does not remove the Flask application.
- Existing Supabase tables and the `place_order` RPC are reused. Row Level Security must allow the intended public catalogue reads and authenticated customer/admin operations.
- The Worker currently exposes catalogue, signup/signin, current-user, order history, checkout, paid-order digital-download signing, and basic admin book JSON endpoints.
- The storefront currently provides catalogue search, a session-only shopping bag, sign-in/signup, order history and checkout. It does not yet include the Flask admin book-upload interface.
- Book-cover and PDF uploads need a follow-up multipart endpoint and careful file validation; do not upload untrusted files to a public bucket.
- Payment gateway integration is not present. Checkout calls the existing order RPC and should not be treated as proof of payment.
- Order email is best-effort and requires Resend configuration. It is not verified until a real test order is placed.
- Before production use, test Supabase RLS policies, email confirmation flow, order RPC permissions, stock handling, and paid status behavior. Never use the service-role key in this Worker.
