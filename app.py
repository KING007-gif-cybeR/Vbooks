import os
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()
app=Flask(__name__)
app.secret_key=os.getenv("FLASK_SECRET_KEY","dev-only-change-me")
url,key=os.getenv("SUPABASE_URL"),os.getenv("SUPABASE_ANON_KEY")
db=create_client(url,key) if url and key else None

def ready(fn):
    @wraps(fn)
    def run(*a,**kw):
        if db is None: return render_template("setup.html"),503
        return fn(*a,**kw)
    return run

def admin(fn):
    @wraps(fn)
    def run(*a,**kw):
        if not session.get("user") or session["user"].get("role")!="admin":
            flash("Admin access required.","warning"); return redirect(url_for("index"))
        return fn(*a,**kw)
    return run

@app.context_processor
def globals():
    return {"user":session.get("user"),"cart_count":sum(x["quantity"] for x in session.get("cart",[]))}

@app.get("/")
@ready
def index():
    books=db.table("books").select("*,categories(name)").eq("is_active",True).order("created_at",desc=True).execute().data
    cats=db.table("categories").select("*").order("name").execute().data
    return render_template("index.html",books=books,categories=cats)

@app.get("/books/<book_id>")
@ready
def book_detail(book_id):
    book=db.table("books").select("*,categories(name)").eq("id",book_id).eq("is_active",True).maybe_single().execute().data
    if not book: return render_template("404.html"),404
    return render_template("book.html",book=book)

@app.get("/search")
@ready
def search():
    q=request.args.get("q","").strip()
    books=db.table("books").select("*,categories(name)").eq("is_active",True).or_(f"title.ilike.%{q}%,author.ilike.%{q}%").execute().data if q else []
    cats=db.table("categories").select("*").order("name").execute().data
    return render_template("index.html",books=books,categories=cats,heading=f"Search: {q}")

@app.get("/category/<slug>")
@ready
def category(slug):
    c=db.table("categories").select("*").eq("slug",slug).maybe_single().execute().data
    if not c: return render_template("404.html"),404
    books=db.table("books").select("*,categories(name)").eq("category_id",c["id"]).eq("is_active",True).execute().data
    cats=db.table("categories").select("*").order("name").execute().data
    return render_template("index.html",books=books,categories=cats,heading=c["name"])

@app.route("/signup",methods=["GET","POST"])
@ready
def signup():
    if request.method=="POST":
        try:
            db.auth.sign_up({"email":request.form["email"],"password":request.form["password"],"options":{"data":{"full_name":request.form.get("name","")}}})
            flash("Account created. Check your email if confirmation is enabled.","success"); return redirect(url_for("login"))
        except Exception: flash("Could not create account. Check the details and try again.","danger")
    return render_template("auth.html",mode="Create account")

@app.route("/login",methods=["GET","POST"])
@ready
def login():
    if request.method=="POST":
        try:
            r=db.auth.sign_in_with_password({"email":request.form["email"],"password":request.form["password"]})
            p=db.table("profiles").select("full_name,role").eq("id",r.user.id).maybe_single().execute().data or {}
            session["user"]={"id":r.user.id,"email":r.user.email,"name":p.get("full_name",""),"role":p.get("role","customer")}
            session["access_token"]=r.session.access_token
            flash("Welcome back.","success"); return redirect(url_for("index"))
        except Exception: flash("Sign-in failed. Check your email and password.","danger")
    return render_template("auth.html",mode="Sign in")

@app.get("/logout")
def logout():
    session.clear(); return redirect(url_for("index"))

@app.post("/cart/add/<book_id>")
@ready
def add(book_id):
    b=db.table("books").select("id,title,price,cover_url,stock_quantity").eq("id",book_id).eq("is_active",True).maybe_single().execute().data
    if not b or b["stock_quantity"]<1: flash("Book unavailable.","warning"); return redirect(request.referrer or url_for("index"))
    cart=session.get("cart",[]); found=next((x for x in cart if x["book_id"]==book_id),None)
    if found: found["quantity"]=min(found["quantity"]+1,int(b["stock_quantity"]))
    else: cart.append({"book_id":b["id"],"title":b["title"],"price":float(b["price"]),"cover_url":b.get("cover_url"),"quantity":1})
    session["cart"]=cart; flash("Added to your bag.","success"); return redirect(request.referrer or url_for("index"))

@app.get("/cart")
def cart():
    items=session.get("cart",[]); total=sum(x["price"]*x["quantity"] for x in items)
    return render_template("cart.html",items=items,total=total)

@app.post("/cart/remove/<book_id>")
def remove(book_id):
    session["cart"]=[x for x in session.get("cart",[]) if x["book_id"]!=book_id]; return redirect(url_for("cart"))

@app.route("/checkout",methods=["GET","POST"])
@ready
def checkout():
    if not session.get("user"): return redirect(url_for("login"))
    items=session.get("cart",[])
    if not items: return redirect(url_for("cart"))
    total=sum(x["price"]*x["quantity"] for x in items)
    if request.method=="POST":
        payload=[{"book_id":x["book_id"],"quantity":x["quantity"]} for x in items]
        try:
            db.postgrest.auth(session["access_token"])
            db.rpc("place_order",{"p_items":payload,"p_shipping_name":request.form["name"],"p_shipping_address":{"address":request.form["address"],"phone":request.form.get("phone","")}}).execute()
            session["cart"]=[]; flash("Order placed.","success"); return redirect(url_for("orders"))
        except Exception: flash("Order could not be placed. Check stock and try again.","danger")
    return render_template("checkout.html",items=items,total=total)

@app.get("/orders")
@ready
def orders():
    if not session.get("user"): return redirect(url_for("login"))
    db.postgrest.auth(session["access_token"])
    rows=db.table("orders").select("*,order_items(*)").eq("user_id",session["user"]["id"]).order("created_at",desc=True).execute().data
    return render_template("orders.html",orders=rows)

@app.route("/admin",methods=["GET","POST"])
@ready
@admin
def admin_books():
    db.postgrest.auth(session["access_token"])
    cats=db.table("categories").select("*").order("name").execute().data
    if request.method=="POST":
        db.table("books").insert({"title":request.form["title"],"author":request.form["author"],"description":request.form.get("description"),"price":float(request.form["price"]),"stock_quantity":int(request.form["stock"]),"category_id":request.form.get("category") or None,"cover_url":request.form.get("cover_url") or None,"is_active":True}).execute()
        flash("Book added.","success")
    books=db.table("books").select("*").order("created_at",desc=True).execute().data
    return render_template("admin.html",books=books,categories=cats)

if __name__=="__main__": app.run(host="0.0.0.0",port=int(os.getenv("PORT",5000)))
