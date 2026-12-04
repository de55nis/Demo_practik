from pathlib import Path
import sqlite3
import openpyxl

BASE_DIR = Path(__file__).resolve().parent
RESOURCE_DIR = BASE_DIR / "resources"
DB_PATH = BASE_DIR / "tropa.sqlite"


def as_text(value):
    return "" if value is None else str(value).strip()


def main():
    if DB_PATH.exists():
        DB_PATH.unlink()
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript((BASE_DIR / "schema.sql").read_text())

    def rows(filename):
        workbook = openpyxl.load_workbook(RESOURCE_DIR / filename, data_only=True)
        sheet = workbook.active
        values = list(sheet.iter_rows(min_row=2, values_only=True))
        return values

    categories = {}
    subcategories = {}
    manufacturers = {}

    products = rows("Products_import.xlsx")
    for article, category, subcategory, image, name, manufacturer, description, material, price in products:
        if category not in categories:
            db.execute("INSERT INTO categories(name) VALUES (?)", (category,))
            categories[category] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        category_id = categories[category]
        if subcategory not in subcategories:
            db.execute(
                "INSERT INTO subcategories(name, category_id) VALUES (?, ?)",
                (subcategory, category_id),
            )
            subcategories[subcategory] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        if manufacturer not in manufacturers:
            db.execute("INSERT INTO manufacturers(name) VALUES (?)", (manufacturer,))
            manufacturers[manufacturer] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute(
            """
            INSERT INTO products(article, name, category_id, subcategory_id,
                                 manufacturer_id, material, description, image, base_price_cents)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                article,
                name,
                category_id,
                subcategories[subcategory],
                manufacturers[manufacturer],
                material,
                description,
                image or "picture.png",
                int(round(float(price) * 100)),
            ),
        )

    variants = {}
    for row in rows("Variants_import.xlsx"):
        value = as_text(row[0])
        db.execute("INSERT OR IGNORE INTO variants(value) VALUES (?)", (value,))
        variants[value] = db.execute(
            "SELECT id FROM variants WHERE value = ?", (value,)
        ).fetchone()[0]

    users = {}
    for last, first, middle, login, role in rows("Users_import.xlsx"):
        db.execute(
            "INSERT INTO users(last_name, first_name, middle_name, login, role) VALUES (?, ?, ?, ?, ?)",
            (last, first, middle, login, role),
        )
        users[login] = db.execute("SELECT last_insert_rowid()").fetchone()[0]

    for name, manufacturer, variant_value, stock in rows("Stock_Items_import.xlsx"):
        product_id = db.execute(
            """
            SELECT p.id FROM products p
            JOIN manufacturers m ON m.id = p.manufacturer_id
            WHERE p.name = ? AND m.name = ?
            """,
            (name, manufacturer),
        ).fetchone()[0]
        db.execute(
            """
            INSERT INTO product_variants(product_id, variant_id, stock)
            VALUES (?, ?, ?)
            """,
            (product_id, variants[variant_value], int(stock)),
        )

    order_numbers = {}
    for number, order_date, fio, category, product_name, manufacturer, variant_value, quantity, price in rows("Orders_import.xlsx"):
        number = str(number)
        if number not in order_numbers:
            first_match = db.execute(
                "SELECT id FROM users WHERE last_name || ' ' || first_name || ' ' || middle_name = ?",
                (fio,),
            ).fetchone()
            user_id = first_match[0] if first_match else users["m.belov"]
            db.execute(
                "INSERT INTO orders(number, order_date, user_id) VALUES (?, ?, ?)",
                (number, order_date.strftime("%Y-%m-%d"), user_id),
            )
            order_numbers[number] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        pv = db.execute(
            """
            SELECT pv.id
            FROM product_variants pv
            JOIN variants v ON v.id = pv.variant_id
            JOIN products p ON p.id = pv.product_id
            JOIN manufacturers m ON m.id = p.manufacturer_id
            WHERE p.name = ? AND m.name = ? AND v.value = ?
            """,
            (product_name, manufacturer, variant_value),
        ).fetchone()
        if pv:
            db.execute(
                """
                INSERT OR IGNORE INTO order_items(order_id, product_variant_id, quantity, price_cents)
                VALUES (?, ?, ?, ?)
                """,
                (order_numbers[number], pv[0], int(quantity), int(round(float(price) * 100))),
            )

    db.commit()
    db.close()
    print(f"База создана: {DB_PATH}")


if __name__ == "__main__":
    main()
