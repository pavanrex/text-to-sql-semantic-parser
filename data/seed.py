"""Deterministic synthetic orders, with USD prices expressed in cents."""

import random
import sqlite3
from datetime import date, timedelta

DEFAULT_SEED = 202503
AS_OF = date(2025, 12, 31)

CATALOG = {
    "Electronics": [
        ("Laptop", 109999), ("Phone", 64900), ("Tablet", 39900),
        ("Bluetooth Speaker", 7995), ("Wireless Mouse", 2499), ("USB-C Hub", 4599),
        ("Mechanical Keyboard", 12999), ("Monitor", 29950), ("Headphones", 15900),
        ("Pocket Projector", 49900),
    ],
    "Home & Kitchen": [
        ("Coffee Grinder", 6499), ("Linen Apron", 2200), ("Cast Iron Pan", 4795),
        ("Measuring Cups", 1299), ("Desk Lamp", 3400), ("Electric Kettle", 5499),
        ("Cutting Board", 2950), ("Ceramic Mug", 1099),
    ],
    "Sports & Outdoors": [
        ("Yoga Mat", 3299), ("Camping Tent", 18900), ("Water Bottle", 1850),
        ("Jump Rope", 899), ("Hiking Backpack", 9499), ("Tennis Racket", 11900),
        ("Resistance Bands", 1599), ("Bike Helmet", 7200),
    ],
    "Books & Stationery": [
        ("Travel Journal", 1699), ("Fountain Pen", 2600), ("City Atlas", 3999),
        ("Sketchbook", 1250), ("Pencil Set", 599), ("Recipe Book", 2495),
        ("SQL Handbook", 4899), ("Weekly Planner", 1499),
    ],
    "Apparel": [
        ("Cotton Shirt", 2599), ("Rain Jacket", 8900), ("Running Socks", 999),
        ("Wool Scarf", 3200), ("Canvas Belt", 1800), ("Denim Jeans", 6499),
        ("Baseball Cap", 2195), ("Fleece Hoodie", 5450),
    ],
    "Personal Care": [
        ("Hand Cream", 850), ("Shampoo", 1199), ("Face Wash", 1499),
        ("Sunscreen", 1995), ("Travel Soap", 450), ("Hair Brush", 1250),
        ("Electric Toothbrush", 5999), ("Bath Salts", 1799),
    ],
}

FIRST_NAMES = (
    "Alice Bob Charlie David Aiko Noor Mateo Priya Leo Amina Elena Kenji "
    "Fatima Omar Victor Anya Finn Zara Camille Arjun Rosa Mei Hugo Sara"
).split()
LAST_NAMES = (
    "Santos Kim Brown Malik Singh Wilson Sato Garcia Park Patel Silva Chen "
    "Ali Lopez Martin Costa Green Taylor Roy Novak Rossi Reed Ahmed Mori"
).split()
COUNTRIES = [
    "USA", "India", "Canada", "Germany", "Brazil", "Japan", "Australia",
    "France", "Mexico", "UK",
]


def seed_demo(conn: sqlite3.Connection, seed: int) -> None:
    rng = random.Random(seed)
    names = rng.sample([f"{a} {b}" for a in FIRST_NAMES for b in LAST_NAMES], 100)
    countries = COUNTRIES + rng.choices(COUNTRIES, weights=[20, 18, 10, 8, 8, 7, 6, 5, 4, 4], k=90)
    rng.shuffle(countries)
    conn.executemany(
        "INSERT INTO users(id, name, country, email) VALUES (?, ?, ?, ?)",
        ((i, name, country, f"customer{i:03}@example.test")
         for i, (name, country) in enumerate(zip(names, countries), start=1)),
    )

    prices = {}
    for category_id, (category, products) in enumerate(CATALOG.items(), start=1):
        conn.execute("INSERT INTO categories(id, name) VALUES (?, ?)", (category_id, category))
        for name, cents in products:
            product_id = len(prices) + 1
            prices[product_id] = cents
            conn.execute(
                "INSERT INTO products(id, name, category_id, price_cents) VALUES (?, ?, ?, ?)",
                (product_id, name, category_id, cents),
            )

    # Guarantee coverage while reserving ten customers and three products for anti-joins.
    buyers = list(range(1, 91))
    customers = buyers + rng.choices(buyers, k=410)
    rng.shuffle(customers)
    available = [p for p in prices if p not in {10, 34, 50}]
    days = [0, 3, 730] + [rng.randint(0, 730) for _ in range(497)]
    for order_id, (user_id, age) in enumerate(zip(customers, sorted(days, reverse=True)), 1):
        if age < 2:
            status = "pending"
        elif age < 7:
            status = "shipped"
        else:
            status = rng.choices(["delivered", "cancelled", "refunded"], [86, 9, 5])[0]
        ordered = AS_OF - timedelta(days=age)
        conn.execute(
            "INSERT INTO orders(id, user_id, date, status) VALUES (?, ?, ?, ?)",
            (order_id, user_id, ordered.isoformat(), status),
        )
        # Cycle the first product to ensure every available product occurs at least once.
        first = available[(order_id - 1) % len(available)]
        others = rng.sample([p for p in available if p != first], rng.randint(1, 4))
        for product_id in [first, *others]:
            quantity = rng.choices([1, 2, 3, 4, 5], [60, 23, 10, 5, 2])[0]
            discount = rng.choices([0, 5, 10, 20], [75, 10, 10, 5])[0]
            # Round a discounted unit once, half up to the nearest cent.
            unit_price = (prices[product_id] * (100 - discount) + 50) // 100
            conn.execute(
                "INSERT INTO order_items(order_id, product_id, quantity, unit_price_cents) "
                "VALUES (?, ?, ?, ?)",
                (order_id, product_id, quantity, unit_price),
            )
