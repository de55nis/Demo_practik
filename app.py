from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from pathlib import Path
import sqlite3

from flask import Flask, abort, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tropa.sqlite"

app = Flask(__name__)
app.secret_key = "development-only-change-for-production"


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def discounted_price(base_price_cents, product_id, db):
    was_ordered = db.execute(
        """
        SELECT 1
        FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        JOIN product_variants pv ON pv.id = oi.product_variant_id
        WHERE pv.product_id = ? AND o.order_date >= '2027-05-01'
          AND o.order_date < '2027-06-01'
        LIMIT 1
        """,
        (product_id,),
    ).fetchone()
    if was_ordered:
        return base_price_cents
    return int(
        (Decimal(base_price_cents) * Decimal("0.75")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


@app.route("/", methods=["GET", "POST"])
def catalog():
    db = get_db()
    category = request.args.get("category", "")
    search = request.args.get("search", "").strip()
    sort = request.args.get("sort", "name")

    query = """
        SELECT p.id, p.article, p.name, p.image, p.base_price_cents,
               p.description, p.material,
               c.name AS category, m.name AS manufacturer,
               COALESCE(SUM(pv.stock), 0) AS stock
        FROM products p
        JOIN categories c ON c.id = p.category_id
        JOIN manufacturers m ON m.id = p.manufacturer_id
        LEFT JOIN product_variants pv ON pv.product_id = p.id
        WHERE 1 = 1
    """
    params = []
    if category:
        query += " AND c.name = ?"
        params.append(category)
    if search:
        query += " AND (p.name LIKE ? OR p.description LIKE ?)"
        params.extend((f"%{search}%", f"%{search}%"))
    query += " GROUP BY p.id"

    products = [dict(row) for row in db.execute(query, params).fetchall()]
    for product in products:
        product["price"] = discounted_price(
            product["base_price_cents"], product["id"], db
        )

    if sort == "price_desc":
        products.sort(key=lambda item: item["price"], reverse=True)
    elif sort == "price_asc":
        products.sort(key=lambda item: item["price"])
    else:
        products.sort(key=lambda item: item["name"])

    categories = [
        row["name"] for row in db.execute("SELECT name FROM categories ORDER BY name")
    ]
    db.close()
    return render_template(
        "catalog.html",
        products=products,
        categories=categories,
        selected_category=category,
        search=search,
        sort=sort,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    db = get_db()
    error = None
    if request.method == "POST":
        login_name = request.form.get("login", "").strip()
        user = db.execute(
            "SELECT * FROM users WHERE login = ?", (login_name,)
        ).fetchone()
        if user:
            session["user_id"] = user["id"]
            session["full_name"] = (
                f"{user['last_name']} {user['first_name']} {user['middle_name']}"
            )
            session["role"] = user["role"]
            db.close()
            return redirect(url_for("catalog"))
        error = "Пользователь с таким логином не найден."
    db.close()
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("catalog"))


@app.route("/product/<int:product_id>")
def product_detail(product_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    product = db.execute(
        """
        SELECT p.*, c.name AS category, m.name AS manufacturer,
               COALESCE(SUM(pv.stock), 0) AS stock
        FROM products p
        JOIN categories c ON c.id = p.category_id
        JOIN manufacturers m ON m.id = p.manufacturer_id
        LEFT JOIN product_variants pv ON pv.product_id = p.id
        WHERE p.id = ?
        GROUP BY p.id
        """,
        (product_id,),
    ).fetchone()
    if product is None:
        db.close()
        abort(404)
    variants = db.execute(
        """
        SELECT pv.id, v.value, pv.stock
        FROM product_variants pv
        JOIN variants v ON v.id = pv.variant_id
        WHERE pv.product_id = ? AND pv.stock > 0
        ORDER BY v.value
        """,
        (product_id,),
    ).fetchall()
    price = discounted_price(product["base_price_cents"], product_id, db)
    db.close()
    return render_template(
        "product.html", product=product, variants=variants, price=price
    )


@app.route("/checkout", methods=["POST"])
def checkout():
    if "user_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    product_variant_id = int(request.form["product_variant_id"])
    quantity = int(request.form["quantity"])
    pv = db.execute(
        """
        SELECT pv.*, p.base_price_cents, p.id AS product_id
        FROM product_variants pv
        JOIN products p ON p.id = pv.product_id
        WHERE pv.id = ?
        """,
        (product_variant_id,),
    ).fetchone()
    if pv is None:
        db.close()
        abort(404)
    if quantity <= 0:
        db.close()
        return "Количество должно быть положительным целым числом.", 400
    if quantity > pv["stock"]:
        db.close()
        return f"Доступно только {pv['stock']} шт.", 400

    price = discounted_price(pv["base_price_cents"], pv["product_id"], db)
    number = str(db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM orders").fetchone()[0])
    db.execute(
        "INSERT INTO orders(number, order_date, user_id) VALUES (?, '2027-06-01', ?)",
        (number, session["user_id"]),
    )
    order_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.execute(
        """
        INSERT INTO order_items(order_id, product_variant_id, quantity, price_cents)
        VALUES (?, ?, ?, ?)
        """,
        (order_id, product_variant_id, quantity, price),
    )
    db.execute(
        "UPDATE product_variants SET stock = stock - ? WHERE id = ?",
        (quantity, product_variant_id),
    )
    db.commit()
    db.close()
    return redirect(url_for("catalog"))


if __name__ == "__main__":
    app.run(debug=True)
