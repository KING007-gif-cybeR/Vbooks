import os
import uuid
import base64
import hashlib
import hmac
import secrets
from cryptography.fernet import Fernet, InvalidToken
import mimetypes
import urllib.request
import urllib.error
from functools import wraps
from urllib.parse import quote
from flask import Flask, render_template, request, redirect, url_for, session, flash
from dotenv import load_dotenv
from supabase import create_client
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()
app = Flask(__name__)
_secret = os.getenv("FLASK_SECRET_KEY")
if not _secret:
    if os.getenv("RENDER") == "true" or os.getenv("FLASK_ENV") == "production":
        raise RuntimeError("FLASK_SECRET_KEY must be configured in production.")
    _secret = "local-development-only-change-me"
app.secret_key = _secret
_token_key = base64.urlsafe_b64encode(hashlib.sha256((_secret + ":timbuktu-session-token").encode()).digest())
_token_cipher = Fernet(_token_key)
app.config["MAX_CONTENT_LENGTH"] = 55 * 1024 * 1024

# Render terminates TLS at its edge proxy. Trust only the forwarded scheme so
# Flask can issue Secure cookies while the public connection remains HTTPS.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "true").lower() == "true",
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
COVER_BUCKET = "book-covers"
PDF_BUCKET = "digital-books"
MAX_PDF_SIZE = 50 * 1024 * 1024
ALLOWED_COVERS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

def store_access_token(token):
    session["access_token_enc"] = _token_cipher.encrypt(token.encode()).decode()
    session.pop("access_token", None)


def get_access_token():
    encrypted = session.get("access_token_enc")
    if not encrypted:
        session.pop("access_token", None)
        return None
    try:
        return _token_cipher.decrypt(encrypted.encode()).decode()
    except (InvalidToken, ValueError, TypeError):
        session.clear()
        return None


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.before_request
def protect_state_changing_requests():
    if request.method == "POST":
        supplied = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not supplied or not hmac.compare_digest(supplied, expected):
            from flask import abort
            abort(400, description="The form security token is missing or expired. Please refresh and try again.")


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
        token = get_access_token()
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
    token = get_access_token()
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
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {get_access_token()}",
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
    return {"user": session.get("user"), "cart_count": sum(x["quantity"] for x in session.get("cart", [])), "csrf_token": csrf_token}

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
            store_access_token(r.session.access_token)
            session.pop("_csrf_token", None)
            flash("Welcome back.", "success")
            return redirect(url_for("admin_books") if p.get("role") == "admin" and request.args.get("next") == "admin" else url_for("index"))
        except Exception:
            flash("Sign-in failed. Check your email and password.", "danger")
    return render_template("auth.html", mode="Sign in", next=request.args.get("next", ""))

@app.post("/logout")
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
            db.postgrest.auth(get_access_token())
            db.rpc("place_order", {"p_items": payload, "p_shipping_name": request.form["name"],
                "p_shipping_address": {"address": request.form["address"], "phone": request.form.get("phone", "")}}).execute()
            session["cart"] = []
            flash("Order placed.", "success")
            return redirect(url_for("orders"))
        except Exception:
            flash("Order could not be placed. Check stock and try again.", "danger")
    return render_template("checkout.html", items=items, total=total)

@app.get("/orders")
@ready
def orders():
    if not session.get("user"):
        return redirect(url_for("login"))
    db.postgrest.auth(get_access_token())
    rows = db.table("orders").select("*,order_items(*,books(id,title,pdf_path))").eq("user_id", session["user"]["id"]).order("created_at", desc=True).execute().data
    return render_template("orders.html", orders=rows)

@app.get("/download/<book_id>")
@ready
def download_digital_book(book_id):
    current = session.get("user")
    token = get_access_token()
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
    db.postgrest.auth(get_access_token())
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
    db.postgrest.auth(get_access_token())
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
    db.postgrest.auth(get_access_token())
    # Soft-delete so historic order items and invoices keep their book reference.
    db.table("books").update({"is_active": False}).eq("id", book_id).execute()
    flash("Book removed from the public catalogue.", "success")
    return redirect(url_for("admin_books"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))
