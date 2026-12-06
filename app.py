import os
import uuid
import json
import html
import logging
import mimetypes
import urllib.request
import urllib.error
import smtplib
from email.message import EmailMessage
from functools import wraps
from urllib.parse import quote
from flask import Flask, render_template, request, redirect, url_for, session, flash
from dotenv import load_dotenv
from supabase import create_client
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-only-change-me")
app.config["MAX_CONTENT_LENGTH"] = 55 * 1024 * 1024

# Render terminates TLS at its edge proxy. Trust only the forwarded scheme so
# Flask can issue Secure cookies while the public connection remains HTTPS.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

@app.after_request
def apply_security_headers(response):
    # Never cache account, cart, checkout, admin, order, or download responses.
    # Public static assets may be cached briefly; Cloudflare can cache these too.
    if request.endpoint == "static":
        response.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    else:
        response.headers["Cache-Control"] = "private, no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.is_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_ANON_KEY")
db = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None

RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
EMAIL_FROM = os.getenv("EMAIL_FROM", "").strip()
ORDER_NOTIFICATION_EMAIL = os.getenv("ORDER_NOTIFICATION_EMAIL", "").strip()
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()

def send_transactional_email(to_email, subject, text_body, html_body):
    """Send through Gmail SMTP when configured, otherwise use Resend."""
    if not to_email:
        return False

    # Gmail SMTP uses a Google App Password, never the account's normal password.
    if SMTP_USERNAME and SMTP_PASSWORD:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = EMAIL_FROM or f"Timbuktu Books <{SMTP_USERNAME}>"
        message["To"] = to_email
        message.set_content(text_body)
        message.add_alternative(html_body, subtype="html")
        try:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=20) as smtp:
                smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
                smtp.send_message(message)
            return True
        except (smtplib.SMTPException, OSError):
            logging.exception("Gmail SMTP email delivery failed.")
            return False

    if not (RESEND_API_KEY and EMAIL_FROM):
        logging.warning("Order email not sent: configure Gmail SMTP credentials or Resend.")
        return False
    payload = json.dumps({
        "from": EMAIL_FROM,
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return 200 <= response.status < 300
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        logging.exception("Resend email delivery failed.")
        return False

def send_order_notifications(order, customer, shipping):
    """Send a receipt to the buyer and a new-order alert to the store inbox."""
    order_id = str(order.get("id", ""))
    amount = order.get("total_amount")
    try:
        amount_text = f"R {float(amount):.2f}"
    except (TypeError, ValueError):
        amount_text = "See your order history"
    items = order.get("order_items") or []
    item_lines = []
    for item in items:
        title = str(item.get("title_snapshot") or "Book")
        quantity = item.get("quantity", 1)
        item_lines.append(f"{title} × {quantity}")
    items_text = "\n".join(item_lines) if item_lines else "Your order is recorded in your account."
    safe_items = "".join(
        f"<li>{html.escape(str(item.get('title_snapshot') or 'Book'))} × {html.escape(str(item.get('quantity', 1)))}</li>"
        for item in items
    ) or "<li>See your order history for details.</li>"
    safe_order_id = html.escape(order_id or "New order")
    safe_amount = html.escape(amount_text)
    customer_email = customer.get("email", "").strip()
    customer_name = customer.get("name") or "Customer"
    address = str((shipping or {}).get("address", ""))
    phone = str((shipping or {}).get("phone", ""))
    customer_text = (
        f"Hello {customer_name},\n\nYour Timbuktu Books order has been placed.\n"
        f"Order: {order_id or 'See order history'}\nTotal: {amount_text}\n"
        f"Items:\n{items_text}\n\nYou can view updates in your account's My orders page."
    )
    customer_html = (
        f"<p>Hello {html.escape(customer_name)},</p><p>Your Timbuktu Books order has been placed.</p>"
        f"<p><strong>Order:</strong> {safe_order_id}<br><strong>Total:</strong> {safe_amount}</p>"
        f"<ul>{safe_items}</ul><p>View updates in your account's My orders page.</p>"
    )
    if customer_email:
        send_transactional_email(customer_email, "Timbuktu Books order confirmation", customer_text, customer_html)

    if ORDER_NOTIFICATION_EMAIL:
        store_text = (
            f"A new Timbuktu Books order was placed.\nOrder: {order_id or 'See Supabase orders'}\n"
            f"Customer: {customer_name} ({customer_email})\nTotal: {amount_text}\n"
            f"Items:\n{items_text}\nDelivery address: {address}\nPhone: {phone}"
        )
        store_html = (
            f"<p>A new Timbuktu Books order was placed.</p><p><strong>Order:</strong> {safe_order_id}"
            f"<br><strong>Customer:</strong> {html.escape(customer_name)} ({html.escape(customer_email)})"
            f"<br><strong>Total:</strong> {safe_amount}</p><ul>{safe_items}</ul>"
            f"<p><strong>Delivery address:</strong><br>{html.escape(address)}"
            f"<br><strong>Phone:</strong> {html.escape(phone)}</p>"
        )
        send_transactional_email(ORDER_NOTIFICATION_EMAIL, "New Timbuktu Books order", store_text, store_html)

COVER_BUCKET = "book-covers"
PDF_BUCKET = "digital-books"
MAX_PDF_SIZE = 50 * 1024 * 1024
ALLOWED_COVERS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

def ready(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        if db is None:
            return render_template("setup.html"), 503
        return fn(*args, **kwargs)
    return run

def admin(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        current = session.get("user")
        token = session.get("access_token")
        if not current or not token:
            flash("Please sign in with your administrator account.", "warning")
            return redirect(url_for("login", next="admin"))
        try:
            db.postgrest.auth(token)
            profile = db.table("profiles").select("role").eq("id", current["id"]).maybe_single().execute().data
        except Exception:
            profile = None
        if not profile or profile.get("role") != "admin":
            session["user"]["role"] = "customer"
            flash("This account does not have administrator permissions.", "warning")
            return redirect(url_for("index"))
        session["user"]["role"] = "admin"
        return fn(*args, **kwargs)
    return run

def upload_cover(file):
    if not file or not file.filename:
        return None
    content_type = (file.mimetype or "").lower()
    if content_type not in ALLOWED_COVERS:
        raise ValueError("Cover must be a JPG, PNG or WebP image.")
    data = file.read(5 * 1024 * 1024 + 1)
    if not data or len(data) > 5 * 1024 * 1024:
        raise ValueError("Cover images must be smaller than 5 MB.")
    signatures = {
        "image/jpeg": data.startswith(bytes.fromhex("FFD8FF")),
        "image/png": data.startswith(bytes.fromhex("89504E470D0A1A0A")),
        "image/webp": len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if not signatures.get(content_type):
        raise ValueError("The selected file does not match its image type.")
    extension = ALLOWED_COVERS[content_type]
    path = f"covers/{uuid.uuid4().hex}{extension}"
    token = session.get("access_token")
    endpoint = f"{SUPABASE_URL}/storage/v1/object/{COVER_BUCKET}/{quote(path, safe='/')}"
    req = urllib.request.Request(
        endpoint, data=data, method="POST",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {token}",
            "Content-Type": content_type,
            "x-upsert": "false",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            if response.status not in (200, 201):
                raise ValueError("Cover upload failed.")
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise ValueError(f"Cover upload failed: {detail}") from exc
    return f"{SUPABASE_URL}/storage/v1/object/public/{COVER_BUCKET}/{quote(path, safe='/')}"

def upload_digital_pdf(file, book_id):
    if not file or not file.filename:
        return None
    if not file.filename.lower().endswith(".pdf") or (file.mimetype or "").lower() != "application/pdf":
        raise ValueError("Digital book must be a PDF file.")
    data = file.read(MAX_PDF_SIZE + 1)
    if not data or len(data) > MAX_PDF_SIZE or not data.startswith(b"%PDF-"):
        raise ValueError("PDF must be a valid file smaller than 50 MB.")
    path = f"{book_id}/book.pdf"
    endpoint = f"{SUPABASE_URL}/storage/v1/object/{PDF_BUCKET}/{quote(path, safe='/')}"
    req = urllib.request.Request(endpoint, data=data, method="POST",
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {session.get('access_token')}",
                 "Content-Type": "application/pdf", "x-upsert": "true"})
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            if response.status not in (200, 201):
                raise ValueError("PDF upload failed.")
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise ValueError(f"PDF upload failed: {detail}") from exc
    return path

@app.context_processor
def globals():
    return {"user": session.get("user"), "cart_count": sum(x["quantity"] for x in session.get("cart", []))}

@app.get("/")
@ready
def index():
    books = db.table("books").select("*,categories(name)").eq("is_active", True).order("created_at", desc=True).execute().data
    cats = db.table("categories").select("*").order("name").execute().data
    return render_template("index.html", books=books, categories=cats)

@app.get("/books/<book_id>")
@ready
def book_detail(book_id):
    book = db.table("books").select("*,categories(name)").eq("id", book_id).eq("is_active", True).maybe_single().execute().data
    if not book:
        return render_template("404.html"), 404
    return render_template("book.html", book=book)

@app.get("/search")
@ready
def search():
    q = request.args.get("q", "").strip()
    books = db.table("books").select("*,categories(name)").eq("is_active", True).or_(f"title.ilike.%{q}%,author.ilike.%{q}%").execute().data if q else []
    cats = db.table("categories").select("*").order("name").execute().data
    return render_template("index.html", books=books, categories=cats, heading=f"Search: {q}")

@app.get("/category/<slug>")
@ready
def category(slug):
    c = db.table("categories").select("*").eq("slug", slug).maybe_single().execute().data
    if not c:
        return render_template("404.html"), 404
    books = db.table("books").select("*,categories(name)").eq("category_id", c["id"]).eq("is_active", True).execute().data
    cats = db.table("categories").select("*").order("name").execute().data
    return render_template("index.html", books=books, categories=cats, heading=c["name"])

@app.route("/signup", methods=["GET", "POST"])
@ready
def signup():
    if request.method == "POST":
        try:
            db.auth.sign_up({"email": request.form["email"], "password": request.form["password"],
                "options": {"data": {"full_name": request.form.get("name", "")}}})
            flash("Account created. Check your email if confirmation is enabled.", "success")
            return redirect(url_for("login"))
        except Exception:
            flash("Could not create account. Check the details and try again.", "danger")
    return render_template("auth.html", mode="Create account")

@app.route("/login", methods=["GET", "POST"])
@ready
def login():
    if request.method == "POST":
        try:
            r = db.auth.sign_in_with_password({"email": request.form["email"], "password": request.form["password"]})
            db.postgrest.auth(r.session.access_token)
            p = db.table("profiles").select("full_name,role").eq("id", r.user.id).maybe_single().execute().data or {}
            session["user"] = {"id": r.user.id, "email": r.user.email, "name": p.get("full_name", ""), "role": p.get("role", "customer")}
            session["access_token"] = r.session.access_token
            flash("Welcome back.", "success")
            return redirect(url_for("admin_books") if p.get("role") == "admin" and request.args.get("next") == "admin" else url_for("index"))
        except Exception:
            flash("Sign-in failed. Check your email and password.", "danger")
    return render_template("auth.html", mode="Sign in", next=request.args.get("next", ""))

@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.post("/cart/add/<book_id>")
@ready
def add(book_id):
    b = db.table("books").select("id,title,price,cover_url,stock_quantity").eq("id", book_id).eq("is_active", True).maybe_single().execute().data
    if not b or b["stock_quantity"] < 1:
        flash("Book unavailable.", "warning")
        return redirect(request.referrer or url_for("index"))
    cart = session.get("cart", [])
    found = next((x for x in cart if x["book_id"] == book_id), None)
    if found:
        found["quantity"] = min(found["quantity"] + 1, int(b["stock_quantity"]))
    else:
        cart.append({"book_id": b["id"], "title": b["title"], "price": float(b["price"]), "cover_url": b.get("cover_url"), "quantity": 1})
    session["cart"] = cart
    flash("Added to your bag.", "success")
    return redirect(request.referrer or url_for("index"))

@app.get("/cart")
def cart():
    items = session.get("cart", [])
    total = sum(x["price"] * x["quantity"] for x in items)
    return render_template("cart.html", items=items, total=total)

@app.post("/cart/remove/<book_id>")
def remove(book_id):
    session["cart"] = [x for x in session.get("cart", []) if x["book_id"] != book_id]
    return redirect(url_for("cart"))

@app.route("/checkout", methods=["GET", "POST"])
@ready
def checkout():
    if not session.get("user"):
        return redirect(url_for("login"))
    items = session.get("cart", [])
    if not items:
        return redirect(url_for("cart"))
    total = sum(x["price"] * x["quantity"] for x in items)
    if request.method == "POST":
        payload = [{"book_id": x["book_id"], "quantity": x["quantity"]} for x in items]
        try:
            db.postgrest.auth(session["access_token"])
            result = db.rpc("place_order", {"p_items": payload, "p_shipping_name": request.form["name"],
                "p_shipping_address": {"address": request.form["address"], "phone": request.form.get("phone", "")}}).execute()
            # The order is committed before notification delivery. Email failures must
            # never make a customer retry checkout and accidentally create a second order.
            try:
                returned = result.data
                returned_id = returned.get("id") if isinstance(returned, dict) else None
                if isinstance(returned, list) and returned and isinstance(returned[0], dict):
                    returned_id = returned[0].get("id")
                order_query = db.table("orders").select("*,order_items(*)").eq("user_id", session["user"]["id"])
                if returned_id:
                    order_query = order_query.eq("id", returned_id)
                order_rows = order_query.order("created_at", desc=True).limit(1).execute().data or []
                if order_rows:
                    send_order_notifications(
                        order_rows[0],
                        session.get("user", {}),
                        {"address": request.form.get("address", ""), "phone": request.form.get("phone", "")},
                    )
                else:
                    logging.warning("Order was placed, but its details could not be loaded for email.")
            except Exception:
                logging.exception("Order was placed, but notification processing failed.")
            session["cart"] = []
            flash("Order placed. Check your email for confirmation.", "success")
            return redirect(url_for("orders"))
        except Exception:
            flash("Order could not be placed. Check stock and try again.", "danger")
    return render_template("checkout.html", items=items, total=total)

@app.get("/orders")
@ready
def orders():
    if not session.get("user"):
        return redirect(url_for("login"))
    db.postgrest.auth(session["access_token"])
    rows = db.table("orders").select("*,order_items(*,books(id,title,pdf_path))").eq("user_id", session["user"]["id"]).order("created_at", desc=True).execute().data
    return render_template("orders.html", orders=rows)

@app.get("/download/<book_id>")
@ready
def download_digital_book(book_id):
    current = session.get("user")
    token = session.get("access_token")
    if not current or not token:
        return redirect(url_for("login"))
    try:
        db.postgrest.auth(token)
        paid_orders = db.table("orders").select("id").eq("user_id", current["id"]).eq("status", "paid").execute().data
        order_ids = [o["id"] for o in paid_orders]
        if not order_ids:
            flash("A completed payment is required before downloading this book.", "warning")
            return redirect(url_for("orders"))
        purchase = db.table("order_items").select("id").eq("book_id", book_id).in_("order_id", order_ids).limit(1).execute().data
        book = db.table("books").select("pdf_path,title").eq("id", book_id).maybe_single().execute().data
        if not purchase or not book or not book.get("pdf_path"):
            flash("This digital book is not available for download on your account.", "warning")
            return redirect(url_for("orders"))
        endpoint = f"{SUPABASE_URL}/storage/v1/object/sign/{PDF_BUCKET}/{quote(book['pdf_path'], safe='/')}"
        req = urllib.request.Request(endpoint, data=b'{"expiresIn":300}', method="POST",
            headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as response:
            signed = __import__("json").loads(response.read().decode("utf-8"))
        signed_path = signed.get("signedURL") or signed.get("signedUrl")
        if not signed_path:
            raise ValueError("Could not create a secure download link.")
        return redirect(signed_path if signed_path.startswith("http") else f"{SUPABASE_URL}/storage/v1{signed_path}")
    except Exception:
        flash("Download link could not be created. Please try again.", "danger")
        return redirect(url_for("orders"))

@app.route("/admin", methods=["GET", "POST"])
@ready
@admin
def admin_books():
    db.postgrest.auth(session["access_token"])
    cats = db.table("categories").select("*").order("name").execute().data
    if request.method == "POST":
        try:
            book_id = str(uuid.uuid4())
            cover_url = upload_cover(request.files.get("cover")) or request.form.get("cover_url", "").strip() or None
            pdf_path = upload_digital_pdf(request.files.get("digital_pdf"), book_id)
            db.table("books").insert({
                "id": book_id, "pdf_path": pdf_path,
                "title": request.form["title"].strip(), "author": request.form["author"].strip(),
                "description": request.form.get("description", "").strip() or None,
                "price": float(request.form["price"]), "stock_quantity": int(request.form["stock"]),
                "category_id": request.form.get("category") or None, "cover_url": cover_url, "is_active": True
            }).execute()
            flash("Book added to your catalogue.", "success")
        except Exception as exc:
            flash(str(exc) if isinstance(exc, ValueError) else "Book could not be added. Check the details and try again.", "danger")
        return redirect(url_for("admin_books"))
    books = db.table("books").select("*,categories(name)").order("created_at", desc=True).execute().data
    return render_template("admin.html", books=books, categories=cats)

@app.route("/admin/books/<book_id>/edit", methods=["GET", "POST"])
@ready
@admin
def edit_book(book_id):
    db.postgrest.auth(session["access_token"])
    book = db.table("books").select("*").eq("id", book_id).maybe_single().execute().data
    if not book:
        return render_template("404.html"), 404
    if request.method == "POST":
        try:
            cover_url = upload_cover(request.files.get("cover")) or request.form.get("cover_url", "").strip() or book.get("cover_url")
            pdf_path = upload_digital_pdf(request.files.get("digital_pdf"), book_id) or book.get("pdf_path")
            db.table("books").update({
                "pdf_path": pdf_path, "title": request.form["title"].strip(), "author": request.form["author"].strip(),
                "description": request.form.get("description", "").strip() or None,
                "price": float(request.form["price"]), "stock_quantity": int(request.form["stock"]),
                "category_id": request.form.get("category") or None, "cover_url": cover_url,
                "is_active": request.form.get("is_active") == "on"
            }).eq("id", book_id).execute()
            flash("Book updated.", "success")
            return redirect(url_for("admin_books"))
        except Exception as exc:
            flash(str(exc) if isinstance(exc, ValueError) else "Book could not be updated.", "danger")
    cats = db.table("categories").select("*").order("name").execute().data
    return render_template("edit_book.html", book=book, categories=cats)

@app.post("/admin/books/<book_id>/delete")
@ready
@admin
def delete_book(book_id):
    db.postgrest.auth(session["access_token"])
    # Soft-delete so historic order items and invoices keep their book reference.
    db.table("books").update({"is_active": False}).eq("id", book_id).execute()
    flash("Book removed from the public catalogue.", "success")
    return redirect(url_for("admin_books"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))
