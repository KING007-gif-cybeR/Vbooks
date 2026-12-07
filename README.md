# Timbuktu Books

Timbuktu Books is an online bookstore with a reader storefront and a separate, protected administrator workspace. The production web app is hosted on **Cloudflare Workers** and uses the existing **Supabase** project for authentication and bookstore data.

## Live app

- **Storefront:** https://timbuktu-books.baloyisello48.workers.dev/
- **Administrator workspace:** https://timbuktu-books.baloyisello48.workers.dev/admin.html
- **Health check:** https://timbuktu-books.baloyisello48.workers.dev/api/health
- **GitHub repository:** https://github.com/KING007-gif-cybeR/Vbooks

The storefront is for readers. Administrator access is checked by the server; the admin page revalidates the signed-in session and admin role before loading protected catalogue data. Do not share administrator credentials.

## Features

### Reader storefront
- Browse the active book catalogue and categories.
- Create an account and sign in with Supabase Auth.
- Add books to the shopping bag and submit checkout.
- View order history and access eligible purchased-book downloads.

### Administrator workspace
- Separate `/admin.html` dashboard.
- Server-verified administrator access using the existing authenticated session.
- View catalogue records and dashboard counts.
- Add books through the protected admin API.
- Upload or replace a book PDF from its catalogue row, or attach a PDF while creating a new title. Uploads are limited to 25 MB and stored in the private Supabase Storage `digital-books` bucket.

The admin workspace does **not** yet include order management, editing/deleting books, cover-file upload, sales reporting, or payment-gateway integration.

## Supabase PDF storage setup

Before the first upload, create a **private** Supabase Storage bucket named `digital-books`. The Worker uploads using the signed-in administrator's Supabase session; no service-role key is exposed in the browser or Worker.

In Supabase SQL Editor, add an object-insert policy for administrators (review against your existing policies before applying):

```sql
create policy "Admins can upload digital book PDFs"
on storage.objects
for insert
to authenticated
with check (
  bucket_id = 'digital-books'
  and exists (
    select 1
    from public.profiles
    where profiles.id = (select auth.uid())
      and profiles.role = 'admin'
  )
);
```

Also ensure your existing Row Level Security policy on `public.books` permits administrators to update their own book row's `pdf_path`. The upload endpoint is `POST /api/admin/books/:bookId/pdf` using multipart field `pdf`, with a 25 MB limit. Customer downloads continue to use short-lived signed URLs after the existing paid-order ownership check. If uploads return a permission error, check the private bucket and Storage/table RLS policies.

## Android demo app

**[Download the latest Timbuktu Books APK](https://github.com/KING007-gif-cybeR/Vbooks/releases/download/android-demo-latest/app-debug.apk)**

[View the Android demo release](https://github.com/KING007-gif-cybeR/Vbooks/releases/tag/android-demo-latest).

The Android app is a WebView companion for the live Cloudflare-hosted storefront. It requires an internet connection; it is not an offline reader, a native rewrite, or a Play Store release. It is currently distributed as a debug/demo APK. Install only APKs obtained from this repository's release page.

GitHub Actions rebuilds the APK when files under `android/` change or when the Android workflow is manually run. The workflow uploads a 90-day build artifact and refreshes the `android-demo-latest` GitHub release.

## Technology

- Cloudflare Workers and Wrangler for the production web/API deployment.
- Static storefront and admin assets in `public/`.
- Worker API and authentication/session checks in `worker/index.js`.
- Supabase Auth and database for users, profiles, books, categories, carts and orders.
- Android WebView wrapper in `android/`.

## Deploy the web app

The production deployment is automated by [GitHub Actions](https://github.com/KING007-gif-cybeR/Vbooks/actions) when changes are pushed to the `cloudflare/workers-migration` branch.

For local development:

1. Install Node.js 22 or later.
2. Run `npm install`.
3. Configure the required Cloudflare credentials and Worker secrets in your local Wrangler environment. The Worker needs `SUPABASE_URL` and `SUPABASE_ANON_KEY`; never use or expose a Supabase service-role key in the browser or Android app.
4. Run `npm run check` to syntax-check the Worker.
5. Run `npm run dev` to start the local Worker development server.
6. Deploy with `npm run deploy` only when you intend to publish the current code.

The GitHub deployment workflow reads `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY` from repository Actions secrets and configures the Worker secrets before deployment. Never commit credentials, `.env` files, or secret keys.

## Android build

The automated build is defined in `.github/workflows/build-android-demo.yml`. It uses JDK 17, Android SDK 35 and Gradle 8.7.

To build locally with those tools installed:

```sh
gradle -p android :app:assembleDebug
```

The APK is written to:

```
android/app/build/outputs/apk/debug/app-debug.apk
```

## Important scope and production notes

- Checkout uses the existing Supabase `place_order` RPC. A successful order submission is not the same as a card payment; no payment gateway is currently integrated.
- Email notifications are best-effort and depend on the configured email provider and credentials.
- Protect admin accounts and review Supabase Row Level Security policies and RPC permissions before expanding production use.
- Back up the Supabase database and test changes in a safe environment before deploying.
