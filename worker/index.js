const JSON_HEADERS = { "content-type": "application/json; charset=utf-8" };
const COOKIE = "tb_session";

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), { status, headers: { ...JSON_HEADERS, ...extra } });
}
function cookieValue(request, name) {
  const raw = request.headers.get("Cookie") || "";
  const pair = raw.split(";").map(x => x.trim()).find(x => x.startsWith(name + "="));
  return pair ? decodeURIComponent(pair.slice(name.length + 1)) : "";
}
function sessionCookie(token, maxAge = 60 * 60 * 24 * 7) {
  return `${COOKIE}=${encodeURIComponent(token)}; Path=/; Max-Age=${maxAge}; HttpOnly; Secure; SameSite=Lax`;
}
function clearCookie() {
  return `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax`;
}
function safeEqualOrigin(request) {
  const origin = request.headers.get("Origin");
  if (!origin) return true;
  return origin === new URL(request.url).origin;
}
function requiredEnv(env) {
  if (!env.SUPABASE_URL || !env.SUPABASE_ANON_KEY) throw new Error("Supabase environment is not configured.");
}
async function sb(env, path, { method = "GET", token, body, headers = {} } = {}) {
  requiredEnv(env);
  const h = { apikey: env.SUPABASE_ANON_KEY, ...headers };
  if (token) h.Authorization = `Bearer ${token}`;
  else h.Authorization = `Bearer ${env.SUPABASE_ANON_KEY}`;
  if (body !== undefined && !h["Content-Type"]) h["Content-Type"] = "application/json";
  const response = await fetch(env.SUPABASE_URL.replace(/\/$/, "") + path, {
    method, headers: h, body: body === undefined ? undefined : (body instanceof ArrayBuffer || body instanceof Uint8Array ? body : JSON.stringify(body))
  });
  const text = await response.text();
  let data;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!response.ok) {
    const error = new Error(data?.msg || data?.message || data?.error_description || data?.error || "Supabase request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}
async function currentUser(request, env) {
  const token = cookieValue(request, COOKIE);
  if (!token) return null;
  try {
    const user = await sb(env, "/auth/v1/user", { token });
    const profiles = await sb(env, `/rest/v1/profiles?select=full_name,role&id=eq.${encodeURIComponent(user.id)}&limit=1`, { token });
    const profile = profiles?.[0] || {};
    return { id: user.id, email: user.email, name: profile.full_name || user.user_metadata?.full_name || "", role: profile.role || "customer", token };
  } catch { return null; }
}
async function adminUser(request, env) {
  const user = await currentUser(request, env);
  if (!user) throw Object.assign(new Error("Please sign in."), { status: 401 });
  if (user.role !== "admin") throw Object.assign(new Error("Administrator permission required."), { status: 403 });
  return user;
}
async function sendEmail(env, to, subject, text, html) {
  if (!to || !env.RESEND_API_KEY || !env.EMAIL_FROM) return false;
  try {
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({ from: env.EMAIL_FROM, to: [to], subject, text, html })
    });
    return r.ok;
  } catch (e) { console.error("Email send failed", e); return false; }
}
async function notifyOrder(env, order, user, shipping) {
  const id = String(order?.id || "See your order history");
  const total = Number(order?.total_amount);
  const amount = Number.isFinite(total) ? `R ${total.toFixed(2)}` : "See your order history";
  const items = (order?.order_items || []).map(x => `${x.title_snapshot || "Book"} × ${x.quantity || 1}`).join("\n") || "See your order history.";
  const safe = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
  await sendEmail(env, user.email, "Timbuktu Books order confirmation",
    `Hello ${user.name || "Customer"},\nYour order has been placed.\nOrder: ${id}\nTotal: ${amount}\nItems:\n${items}`,
    `<p>Hello ${safe(user.name || "Customer")},</p><p>Your order has been placed.</p><p>Order: ${safe(id)}<br>Total: ${safe(amount)}</p><pre>${safe(items)}</pre>`);
  const store = env.ORDER_NOTIFICATION_EMAIL || "petersello224@gmail.com";
  await sendEmail(env, store, "New Timbuktu Books order",
    `Order: ${id}\nCustomer: ${user.name} (${user.email})\nTotal: ${amount}\nItems:\n${items}\nDelivery address: ${shipping.address || ""}\nPhone: ${shipping.phone || ""}`,
    `<p>New order ${safe(id)}</p><p>Customer: ${safe(user.name)} (${safe(user.email)})<br>Total: ${safe(amount)}</p><pre>${safe(items)}</pre><p>Delivery: ${safe(shipping.address)}<br>Phone: ${safe(shipping.phone)}</p>`);
}
async function handleApi(request, env, url) {
  const path = url.pathname.replace(/^\/api/, "") || "/";
  const method = request.method;
  if (method !== "GET" && !safeEqualOrigin(request)) return json({ error: "Invalid request origin." }, 403);
  try {
    if (path === "/health" && method === "GET") return json({ ok: true, service: "timbuktu-books-worker" });
    if (path === "/books" && method === "GET") {
      const q = url.searchParams.get("q")?.trim();
      let query = "select=*,categories(name)&is_active=eq.true&order=created_at.desc";
      if (q) query += "&or=" + encodeURIComponent(`(title.ilike.%${q}%,author.ilike.%${q}%)`);
      const books = await sb(env, "/rest/v1/books?" + query);
      const categories = await sb(env, "/rest/v1/categories?select=*&order=name.asc");
      return json({ books, categories });
    }
    if (path === "/auth/signup" && method === "POST") {
      const b = await request.json();
      if (!b.email || !b.password || String(b.password).length < 8) return json({ error: "Enter a valid email and a password of at least 8 characters." }, 400);
      const data = await sb(env, "/auth/v1/signup", { method: "POST", body: { email: b.email, password: b.password, data: { full_name: b.name || "" } } });
      return json({ user: data.user, message: "Account created. Check your email if confirmation is enabled." }, 201);
    }
    if (path === "/auth/login" && method === "POST") {
      const b = await request.json();
      const data = await sb(env, "/auth/v1/token?grant_type=password", { method: "POST", body: { email: b.email, password: b.password } });
      const profiles = await sb(env, `/rest/v1/profiles?select=full_name,role&id=eq.${encodeURIComponent(data.user.id)}&limit=1`, { token: data.access_token });
      const profile = profiles?.[0] || {};
      return json({ user: { id: data.user.id, email: data.user.email, name: profile.full_name || "", role: profile.role || "customer" } }, 200, { "Set-Cookie": sessionCookie(data.access_token) });
    }
    if (path === "/auth/logout" && method === "POST") return json({ ok: true }, 200, { "Set-Cookie": clearCookie() });
    if (path === "/me" && method === "GET") {
      const user = await currentUser(request, env);
      return json({ user: user ? { id: user.id, email: user.email, name: user.name, role: user.role } : null });
    }
    if (path === "/orders" && method === "GET") {
      const user = await currentUser(request, env);
      if (!user) return json({ error: "Please sign in." }, 401);
      const rows = await sb(env, `/rest/v1/orders?select=*,order_items(*,books(id,title,pdf_path))&user_id=eq.${encodeURIComponent(user.id)}&order=created_at.desc`, { token: user.token });
      return json({ orders: rows });
    }
    if (path === "/checkout" && method === "POST") {
      const user = await currentUser(request, env);
      if (!user) return json({ error: "Please sign in before checkout." }, 401);
      const b = await request.json();
      if (!Array.isArray(b.items) || !b.items.length || !b.name?.trim() || !b.address?.trim()) return json({ error: "Add books and complete the delivery name and address." }, 400);
      const items = b.items.map(x => ({ book_id: x.book_id, quantity: Math.max(1, Math.min(20, Number(x.quantity) || 1)) }));
      const result = await sb(env, "/rest/v1/rpc/place_order", { method: "POST", token: user.token, body: { p_items: items, p_shipping_name: b.name.trim(), p_shipping_address: { address: b.address.trim(), phone: String(b.phone || "").trim() } } });
      let orderId = result?.id || (Array.isArray(result) ? result[0]?.id : null);
      let orderQuery = `/rest/v1/orders?select=*,order_items(*)&user_id=eq.${encodeURIComponent(user.id)}&order=created_at.desc&limit=1`;
      if (orderId) orderQuery += `&id=eq.${encodeURIComponent(orderId)}`;
      const orders = await sb(env, orderQuery, { token: user.token });
      if (orders?.[0]) await notifyOrder(env, { ...orders[0], order_items: orders[0].order_items || [] }, user, b);
      return json({ ok: true, order: orders?.[0] || result, emailNoticeConfigured: !!(env.RESEND_API_KEY && env.EMAIL_FROM) }, 201);
    }
    if (path.startsWith("/download/") && method === "GET") {
      const user = await currentUser(request, env);
      if (!user) return json({ error: "Please sign in." }, 401);
      const bookId = decodeURIComponent(path.slice("/download/".length));
      const paid = await sb(env, `/rest/v1/orders?select=id&user_id=eq.${encodeURIComponent(user.id)}&status=eq.paid`, { token: user.token });
      const ids = (paid || []).map(x => x.id);
      if (!ids.length) return json({ error: "A completed payment is required before downloading." }, 403);
      const purchase = await sb(env, `/rest/v1/order_items?select=id&book_id=eq.${encodeURIComponent(bookId)}&order_id=in.(${ids.map(encodeURIComponent).join(",")})&limit=1`, { token: user.token });
      const books = await sb(env, `/rest/v1/books?select=pdf_path,title&id=eq.${encodeURIComponent(bookId)}&limit=1`, { token: user.token });
      if (!purchase?.length || !books?.[0]?.pdf_path) return json({ error: "This digital book is not available on your account." }, 403);
      const signed = await sb(env, `/storage/v1/object/sign/digital-books/${books[0].pdf_path.split("/").map(encodeURIComponent).join("/")}`, { method: "POST", token: user.token, body: { expiresIn: 300 } });
      const signedUrl = signed?.signedURL || signed?.signedUrl;
      if (!signedUrl) throw new Error("Could not create a secure download link.");
      return Response.redirect(signedUrl.startsWith("http") ? signedUrl : env.SUPABASE_URL.replace(/\/$/, "") + "/storage/v1" + signedUrl, 302);
    }
    const pdfUploadMatch = path.match(/^\/admin\/books\/([^/]+)\/pdf$/);
    if (pdfUploadMatch && method === "POST") {
      const user = await adminUser(request, env);
      const bookId = decodeURIComponent(pdfUploadMatch[1]);
      const length = Number(request.headers.get("Content-Length") || 0);
      if (length > 26 * 1024 * 1024) return json({ error: "PDF is too large. Maximum size is 25 MB." }, 413);
      const form = await request.formData();
      const file = form.get("pdf");
      if (!file || typeof file.arrayBuffer !== "function") return json({ error: "Choose a PDF file to upload." }, 400);
      if (file.size > 25 * 1024 * 1024) return json({ error: "PDF is too large. Maximum size is 25 MB." }, 413);
      if (file.type !== "application/pdf" && !String(file.name || "").toLowerCase().endsWith(".pdf")) return json({ error: "Only PDF files are accepted." }, 415);
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (new TextDecoder().decode(bytes.slice(0, 5)) !== "%PDF-") return json({ error: "The selected file is not a valid PDF." }, 415);
      const objectPath = bookId + "/" + Date.now() + "-" + crypto.randomUUID() + ".pdf";
      await sb(env, "/storage/v1/object/digital-books/" + objectPath.split("/").map(encodeURIComponent).join("/"), { method: "POST", token: user.token, body: bytes, headers: { "Content-Type": "application/pdf", "x-upsert": "false" } });
      const updated = await sb(env, "/rest/v1/books?id=eq." + encodeURIComponent(bookId), { method: "PATCH", token: user.token, headers: { Prefer: "return=representation" }, body: { pdf_path: objectPath } });
      if (!updated?.length) throw Object.assign(new Error("PDF uploaded but the book record could not be updated."), { status: 500 });
      return json({ ok: true, pdf_path: objectPath, book: updated[0] });
    }
    if (path === "/admin/books" && method === "GET") {
      const user = await adminUser(request, env);
      const books = await sb(env, "/rest/v1/books?select=*,categories(name)&order=created_at.desc", { token: user.token });
      const categories = await sb(env, "/rest/v1/categories?select=*&order=name.asc", { token: user.token });
      return json({ books, categories });
    }
    if (path === "/admin/books" && method === "POST") {
      const user = await adminUser(request, env);
      const b = await request.json();
      if (!b.title?.trim() || !b.author?.trim() || !Number.isFinite(Number(b.price)) || Number(b.price) < 0) return json({ error: "Title, author and a valid price are required." }, 400);
      const rows = await sb(env, "/rest/v1/books", { method: "POST", token: user.token, headers: { Prefer: "return=representation" }, body: { title: b.title.trim(), author: b.author.trim(), description: b.description || null, price: Number(b.price), stock_quantity: Math.max(0, Number(b.stock_quantity) || 0), category_id: b.category_id || null, cover_url: b.cover_url || null, pdf_path: b.pdf_path || null, is_active: true } });
      return json({ book: rows?.[0] }, 201);
    }
    return json({ error: "Not found." }, 404);
  } catch (error) {
    console.error("API error", path, error);
    const status = error.status && error.status >= 400 && error.status < 600 ? error.status : 500;
    return json({ error: status >= 500 ? "Something went wrong. Please try again." : error.message }, status);
  }
}
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) return handleApi(request, env, url);
    if (env.ASSETS) {
      const asset = await env.ASSETS.fetch(request);
      if (asset.status !== 404) return asset;
    }
    return new Response("Timbuktu Books Worker is running. Open / for the storefront or /api/health for status.", {
      headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" }
    });
  }
};
