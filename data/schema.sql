CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    country TEXT NOT NULL CHECK (trim(country) <> ''),
    email TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (email LIKE '_%@_%._%')
) STRICT;

CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (trim(name) <> '')
) STRICT;

CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (trim(name) <> ''),
    category_id INTEGER NOT NULL REFERENCES categories(id),
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    price REAL GENERATED ALWAYS AS (price_cents / 100.0) VIRTUAL
) STRICT;

CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL CHECK (date IS date(date, '+0 days')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled', 'refunded')),
    amount_cents INTEGER NOT NULL DEFAULT 0 CHECK (amount_cents >= 0),
    amount REAL GENERATED ALWAYS AS (amount_cents / 100.0) VIRTUAL
) STRICT;

CREATE TABLE order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents > 0),
    unit_price REAL GENERATED ALWAYS AS (unit_price_cents / 100.0) VIRTUAL,
    PRIMARY KEY (order_id, product_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX users_country_name ON users(country, name);
CREATE INDEX products_category_price ON products(category_id, price_cents);
CREATE INDEX products_price ON products(price_cents);
CREATE INDEX orders_user_date ON orders(user_id, date);
CREATE INDEX orders_date ON orders(date);
CREATE INDEX orders_status_date ON orders(status, date);
CREATE INDEX order_items_product ON order_items(product_id);

-- Populate an empty header first. Prevent replacement of a populated header with zero.
CREATE TRIGGER orders_empty_at_insert
AFTER INSERT ON orders
WHEN NEW.amount_cents <> 0 OR EXISTS (SELECT 1 FROM order_items WHERE order_id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'Create an empty order before inserting its items');
END;

CREATE TRIGGER orders_validate_total
BEFORE UPDATE OF amount_cents ON orders
WHEN NEW.amount_cents <> (
    SELECT coalesce(sum(quantity * unit_price_cents), 0)
    FROM order_items WHERE order_id = NEW.id
)
BEGIN
    SELECT RAISE(ABORT, 'Order amount must equal the sum of its items');
END;

CREATE TRIGGER items_add_total
AFTER INSERT ON order_items
BEGIN
    UPDATE orders SET amount_cents = (
        SELECT sum(quantity * unit_price_cents) FROM order_items WHERE order_id = NEW.order_id
    ) WHERE id = NEW.order_id;
END;

CREATE TRIGGER items_remove_total
AFTER DELETE ON order_items
BEGIN
    UPDATE orders SET amount_cents = (
        SELECT coalesce(sum(quantity * unit_price_cents), 0)
        FROM order_items WHERE order_id = OLD.order_id
    ) WHERE id = OLD.order_id;
END;

-- Recompute both headers if an item moves between orders.
CREATE TRIGGER items_update_total
AFTER UPDATE ON order_items
BEGIN
    UPDATE orders SET amount_cents = (
        SELECT coalesce(sum(quantity * unit_price_cents), 0)
        FROM order_items WHERE order_id = orders.id
    ) WHERE id IN (OLD.order_id, NEW.order_id);
END;
