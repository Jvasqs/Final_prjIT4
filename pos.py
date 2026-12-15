import base64
from pathlib import Path
import sqlite3
import streamlit as st
from database import db_session

SIZE_OPTIONS = ["Small (8 oz)", "Medium (12 oz)", "Large (16 oz)"]
SIZE_META = {
    # "saved_as" is the name used by Drink Sizes & Prices on the menu screen
    "Small (8 oz)": {"saved_as": "8oz Small", "scale": 8.0 / 12.0},
    "Medium (12 oz)": {"saved_as": "12oz Medium", "scale": 1.0},
    "Large (16 oz)": {"saved_as": "16oz Large", "scale": 16.0 / 12.0},
}


def _is_drink(item) -> bool:
    """True for every sub-category under the Drinks main category."""
    return item.get("main_category") == "Drinks"


def _calc_size_price(base_price, size_option, large_addon=30.0, saved=None) -> float:
    """Uses the price set on the menu screen; otherwise 12oz base, Small -addon, Large +addon."""
    name = SIZE_META[size_option]["saved_as"]
    if saved and name in saved:
        return float(saved[name])
    if size_option == "Small (8 oz)":
        return float(max(0.0, base_price - large_addon))
    if size_option == "Large (16 oz)":
        return float(base_price + large_addon)
    return float(base_price)


# ============================================================================
# 1. DATA & IMAGE HELPERS
# ============================================================================
def _ensure_pos_columns(get_conn):
    """Ensures the needed columns and tables exist if POS loads before Admin."""
    with get_conn() as conn:
        for alter_sql in [
            "ALTER TABLE products ADD COLUMN image_url TEXT DEFAULT ''",
            "ALTER TABLE products ADD COLUMN medium_addon REAL DEFAULT 15.0",
            "ALTER TABLE products ADD COLUMN large_addon REAL DEFAULT 30.0",
            "ALTER TABLE order_items ADD COLUMN size_option TEXT",
        ]:
            try:
                conn.execute(alter_sql)
            except sqlite3.OperationalError:
                pass
        try:
            conn.execute("ALTER TABLE categories ADD COLUMN main_category TEXT DEFAULT 'Pastries'")
        except sqlite3.OperationalError:
            pass
        else:
            conn.execute(
                """UPDATE categories SET main_category='Drinks'
                   WHERE category_name LIKE '%soda%' OR category_name LIKE '%coffee%'"""
            )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS product_sizes(
                   product_id INTEGER, size_name TEXT, price REAL,
                   PRIMARY KEY(product_id, size_name))"""
        )


def _get_product_img_src(img_path: str) -> str:
    if not img_path:
        return ""
    if img_path.startswith(("http://", "https://")):
        return img_path

    file_path = Path(__file__).parent / img_path
    if not file_path.exists():
        return ""

    ext = file_path.suffix.lstrip(".").lower() or "jpeg"
    ext = "jpeg" if ext == "jpg" else ext
    encoded = base64.b64encode(file_path.read_bytes()).decode()
    return f"data:image/{ext};base64,{encoded}"


def _fetch_menu_data(get_conn):
    _ensure_pos_columns(get_conn)
    with get_conn() as conn:
        categories = conn.execute(
            "SELECT category_name FROM categories WHERE category_name<>'Archived' ORDER BY category_name"
        ).fetchall()
        rows = conn.execute(
            """
            SELECT p.product_id, p.product_name, p.description, p.price,
                   COALESCE(p.large_addon, 30.0) AS large_addon,
                   c.category_name, c.main_category,
                   COALESCE(p.image_url, '') AS image_url
            FROM products p
            JOIN categories c ON c.category_id = p.category_id
            WHERE p.availability = 'Available'
            ORDER BY c.category_name, p.product_name
            """
        ).fetchall()
        size_rows = conn.execute("SELECT product_id, size_name, price FROM product_sizes").fetchall()

    products = [dict(r) for r in rows]
    for product in products:
        product["size_prices"] = {
            s["size_name"]: float(s["price"]) for s in size_rows if s["product_id"] == product["product_id"]
        }
    return [c["category_name"] for c in categories], products


def _add_to_cart(product, size_option=None):
    pid = int(product["product_id"])
    base_price = float(product["price"])
    lrg_addon = float(product.get("large_addon", 30.0))
    saved = product.get("size_prices", {})
    is_drink = _is_drink(product)

    if is_drink:
        size_option = size_option or "Medium (12 oz)"
        final_price = _calc_size_price(base_price, size_option, lrg_addon, saved)
        cart_key = f"{pid}_{size_option}"
        display_name = f"{product['product_name']} — {size_option}"
    else:
        size_option = None
        final_price = base_price
        cart_key = f"{pid}_regular"
        display_name = product["product_name"]

    cart = st.session_state["cart"]
    if cart_key in cart:
        cart[cart_key]["quantity"] += 1
    else:
        cart[cart_key] = {
            "product_id": pid,
            "base_name": product["product_name"],
            "name": display_name,
            "base_price": base_price,
            "large_addon": lrg_addon,
            "size_prices": saved,
            "main_category": product.get("main_category"),
            "size_option": size_option,
            "price": final_price,
            "quantity": 1,
        }


# ============================================================================
# 2. CUP SIZE POPUP (8oz Small / 12oz Medium default / 16oz Large)
# ============================================================================
@st.dialog("Select Cup Size & Ounces")
def _open_size_modal(product):
    base_price = float(product["price"])
    lrg_addon = float(product.get("large_addon", 30.0))

    st.markdown(f"### ☕ {product['product_name']}")
    st.caption("Base recipe size: Medium (12 oz)")

    for size_opt in SIZE_OPTIONS:
        price = _calc_size_price(base_price, size_opt, lrg_addon, product.get("size_prices"))
        if st.button(
            f"{size_opt}  —  ₱{price:,.2f}",
            key=f"modal_{product['product_id']}_{size_opt}",
            type="primary" if size_opt == "Medium (12 oz)" else "secondary",
            use_container_width=True,
        ):
            _add_to_cart(product, size_option=size_opt)
            st.rerun()


# ============================================================================
# 3. DATABASE CHECKOUT & INVENTORY LOGIC (WITH 12OZ BASELINE SCALING)
# ============================================================================
def _process_checkout(user_id, cart, subtotal, discount, total, received, method):
    with db_session() as conn:
        active_cashier_id = user_id
        if active_cashier_id is None:
            row = conn.execute("SELECT user_id FROM users ORDER BY user_id LIMIT 1").fetchone()
            active_cashier_id = row["user_id"] if row else 1

        # Step A: Total scaled ingredients needed across the cart
        ingredient_needs = {}
        for item in cart.values():
            size_opt = item.get("size_option")
            scale = SIZE_META[size_opt]["scale"] if size_opt in SIZE_META else 1.0
            recipe = conn.execute(
                """
                SELECT ri.ingredient_id, ri.quantity_used, i.ingredient_name, i.quantity, i.unit
                FROM recipe_items ri
                JOIN ingredients i ON i.ingredient_id = ri.ingredient_id
                WHERE ri.product_id = ?
                """,
                (item["product_id"],),
            ).fetchall()

            for row in recipe:
                need = ingredient_needs.setdefault(
                    row["ingredient_id"],
                    {
                        "amount": 0.0,
                        "name": row["ingredient_name"],
                        "available": float(row["quantity"]),
                        "unit": row["unit"],
                    },
                )
                usage = float(row["quantity_used"]) * scale * item["quantity"]
                need["amount"] = round(need["amount"] + usage, 4)

        # Step B: Verify stock before saving
        for need in ingredient_needs.values():
            if need["amount"] > need["available"]:
                raise ValueError(
                    f"Not enough {need['name']}. Needed {need['amount']:g} {need['unit']}, "
                    f"available {need['available']:g} {need['unit']}."
                )

        # Step C: Order header
        cur = conn.execute(
            """
            INSERT INTO orders(cashier_id, subtotal, discount, total_amount,
                               amount_received, change_amount, payment_method, status)
            VALUES(?,?,?,?,?,?,?,'Completed')
            """,
            (active_cashier_id, subtotal, discount, total, received, received - total, method),
        )
        order_id = cur.lastrowid

        # Step D: Order line items, including the size sold
        for item in cart.values():
            conn.execute(
                """
                INSERT INTO order_items(order_id, product_id, quantity, unit_price, line_total, size_option)
                VALUES(?,?,?,?,?,?)
                """,
                (order_id, item["product_id"], item["quantity"], item["price"],
                 item["price"] * item["quantity"], item.get("size_option")),
            )

        # Step E: Deduct ingredients and log stock movement
        for iid, need in ingredient_needs.items():
            deduct_qty = round(need["amount"], 2)
            conn.execute(
                "UPDATE ingredients SET quantity = quantity - ?, updated_at = CURRENT_TIMESTAMP WHERE ingredient_id = ?",
                (deduct_qty, iid),
            )
            conn.execute(
                """
                INSERT INTO stock_movements(ingredient_id, user_id, movement_type, quantity, reason)
                VALUES(?, ?, 'Stock Out', ?, ?)
                """,
                (iid, active_cashier_id, deduct_qty, f"Order #{order_id} recipe usage"),
            )

        # Step F: Log cashier activity
        conn.execute(
            "INSERT INTO activity_logs(user_id, activity, description) VALUES(?, ?, ?)",
            (active_cashier_id, "Completed Order", f"Order #{order_id} — ₱{total:,.2f}"),
        )

    return order_id


# ============================================================================
# 4. UI COMPONENTS
# ============================================================================
def _render_menu_panel(category_names, products):
    with st.container(border=True):
        st.markdown("### ☕ Calm Brew Menu")
        st.caption("Filter by category and tap **+ ADD TO ORDER** to add items.")

        st.markdown('<div class="section-tag">Categories</div>', unsafe_allow_html=True)
        cat_cols = st.columns(5)
        for idx, cat in enumerate(["All"] + category_names):
            is_active = st.session_state["selected_category"] == cat
            if cat_cols[idx % 5].button(
                cat.upper(),
                key=f"cat_{cat}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
            ):
                st.session_state["selected_category"] = cat
                st.rerun()

        st.divider()

        selected_cat = st.session_state["selected_category"]
        visible = [p for p in products if selected_cat in ("All", p["category_name"])]
        if not visible:
            st.info("No available products in this category.")
            return

        cols = st.columns(3, gap="medium")
        for idx, product in enumerate(visible):
            with cols[idx % 3]:
                src = _get_product_img_src(product["image_url"])
                img_html = (
                    f'<img src="{src}" style="width:100%; height:160px; object-fit:cover; border-radius:12px; margin-bottom:10px;">'
                    if src
                    else '<div style="width:100%; height:160px; background:#7F5539; border-radius:12px; margin-bottom:10px; display:flex; align-items:center; justify-content:center; font-size:40px;">☕</div>'
                )
                st.markdown(
                    f'<div class="product-card">{img_html}'
                    f'<div style="font-size:11px; font-weight:700; color:#8B4513; text-transform:uppercase; letter-spacing:0.8px;">{product["category_name"]}</div>'
                    f'<div style="font-weight:800; font-size:16px; color:#2C1E16; margin:3px 0;">{product["product_name"]}</div>'
                    f'<div style="font-weight:700; font-size:15px; color:#5C4033;">₱{product["price"]:,.2f}</div>'
                    f"</div>",
                    unsafe_allow_html=True,
                )
                if st.button("+ ADD TO ORDER", key=f"add_{product['product_id']}", type="primary", use_container_width=True):
                    if _is_drink(product):
                        _open_size_modal(product)
                    else:
                        _add_to_cart(product)
                        st.rerun()


def _render_receipt_summary():
    receipt = st.session_state.get("last_receipt")
    if not receipt:
        return

    st.divider()
    st.success(f"Order #{receipt['order_id']} completed!")
    st.markdown(f"#### Receipt — Order #{receipt['order_id']}")
    for item in receipt["items"]:
        st.write(f"{item['name']} × {item['quantity']} — ₱{item['price'] * item['quantity']:,.2f}")
    st.write(f"Subtotal: ₱{receipt['subtotal']:,.2f}")
    st.write(f"Discount: ₱{receipt['discount']:,.2f}")
    st.markdown(f"**Total: ₱{receipt['total']:,.2f}**")
    st.write(
        f"Payment: {receipt['method']} | Received: ₱{receipt['received']:,.2f} | "
        f"Change: ₱{receipt['change']:,.2f}"
    )
    if st.button("Clear Receipt", use_container_width=True):
        st.session_state.pop("last_receipt", None)
        st.rerun()


def _render_order_panel(user_id):
    with st.container(border=True):
        st.markdown("### 🧾 Current Order")
        cart = st.session_state["cart"]

        if not cart:
            st.markdown(
                '<div class="cart-item-card" style="padding:26px 14px; text-align:center; color:#7F5539; font-size:14px;">'
                "No items in the order yet.<br>Tap <b>+ ADD TO ORDER</b> on the left to start.</div>",
                unsafe_allow_html=True,
            )
        else:
            for cart_key, item in list(cart.items()):
                st.markdown(
                    f'<div class="cart-item-card">'
                    f'<div style="display:flex; justify-content:space-between; align-items:center;">'
                    f'<span style="font-weight:800; font-size:15px; color:#2C1E16;">{item["name"]}</span>'
                    f'<span style="font-weight:800; font-size:15px; color:#8B4513;">₱{item["price"] * item["quantity"]:,.2f}</span>'
                    f"</div>"
                    f'<div style="font-size:12.5px; color:#6F4E37; margin-top:2px;">₱{item["price"]:,.2f} each × {item["quantity"]}</div>'
                    f"</div>",
                    unsafe_allow_html=True,
                )
                b1, b2, b3 = st.columns([1, 1, 1.2])
                if b1.button("− 1", key=f"dec_{cart_key}", use_container_width=True):
                    if item["quantity"] > 1:
                        item["quantity"] -= 1
                    else:
                        del cart[cart_key]
                    st.rerun()
                if b2.button("+ 1", key=f"inc_{cart_key}", use_container_width=True):
                    item["quantity"] += 1
                    st.rerun()
                if b3.button("Remove", key=f"rem_{cart_key}", use_container_width=True):
                    del cart[cart_key]
                    st.rerun()

                # Change size inside the current order (drinks only)
                if _is_drink(item):
                    current_size = item.get("size_option") or "Medium (12 oz)"
                    new_size = st.selectbox(
                        "Size", SIZE_OPTIONS, index=SIZE_OPTIONS.index(current_size), key=f"size_sel_{cart_key}"
                    )
                    if new_size != current_size:
                        updated = dict(item)
                        updated["size_option"] = new_size
                        updated["price"] = _calc_size_price(
                            item["base_price"], new_size, item["large_addon"], item.get("size_prices")
                        )
                        updated["name"] = f"{item['base_name']} — {new_size}"
                        new_key = f"{item['product_id']}_{new_size}"
                        del cart[cart_key]
                        if new_key in cart:
                            cart[new_key]["quantity"] += updated["quantity"]
                        else:
                            cart[new_key] = updated
                        st.rerun()

        st.divider()
        st.markdown('<div class="section-tag">Order Summary</div>', unsafe_allow_html=True)

        subtotal = sum(item["price"] * item["quantity"] for item in cart.values())
        discount = st.number_input("Discount (₱)", min_value=0.0, max_value=float(subtotal), value=0.0, step=5.0)
        total = max(0.0, subtotal - discount)

        st.markdown(
            f'<div class="receipt-row"><span>Subtotal</span><span>₱{subtotal:,.2f}</span></div>'
            f'<div class="receipt-row"><span>Discount</span><span>- ₱{discount:,.2f}</span></div>'
            f'<div class="receipt-total"><span>TOTAL</span><span style="color:#198754;">₱{total:,.2f}</span></div>',
            unsafe_allow_html=True,
        )

        st.divider()
        st.markdown('<div class="section-tag">Payment</div>', unsafe_allow_html=True)

        pay_cols = st.columns(3)
        for idx, method in enumerate(["Cash", "GCash", "Card"]):
            if pay_cols[idx].button(
                method,
                key=f"pay_{method}",
                type="primary" if st.session_state["payment_method"] == method else "secondary",
                use_container_width=True,
            ):
                st.session_state["payment_method"] = method
                st.rerun()

        method = st.session_state["payment_method"]
        if method == "Cash":
            received = st.number_input("Cash Received (₱)", min_value=0.0, value=float(total), step=10.0)
            st.markdown(
                f'<div class="change-banner"><span>Change</span>'
                f'<span style="color:#8B4513;">₱{max(0.0, received - total):,.2f}</span></div>',
                unsafe_allow_html=True,
            )
        else:
            received = total
            st.caption(f"Exact amount (₱{total:,.2f}) will be charged via {method}.")

        if cart and received < total:
            st.warning("Cash received is less than the total due.")

        if st.button(
            "✓ COMPLETE ORDER",
            type="primary",
            use_container_width=True,
            disabled=(not cart or received < total),
        ):
            try:
                order_id = _process_checkout(user_id, cart, subtotal, discount, total, received, method)
                st.session_state["last_receipt"] = {
                    "order_id": order_id,
                    "items": [dict(x) for x in cart.values()],
                    "subtotal": subtotal,
                    "discount": discount,
                    "total": total,
                    "received": received,
                    "change": received - total,
                    "method": method,
                }
                st.session_state["cart"] = {}
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Order was not saved. Details: {exc}")

        if cart:
            if st.button("CLEAR ENTIRE ORDER", use_container_width=True):
                st.session_state["cart"] = {}
                st.rerun()

        _render_receipt_summary()


# ============================================================================
# 5. MAIN ENTRY POINT
# ============================================================================
def render_pos_terminal(user_id, get_conn):
    st.markdown(
        """
        <style>
        div[data-testid="stColumn"] > div[data-testid="stVerticalBlock"] > div[data-testid="stVerticalBlockBorderWrapper"],
        div[data-testid="stColumn"] div[data-testid="stVerticalBlock"][style*="border"],
        div[data-testid="stColumn"] div[data-testid="stLayoutWrapper"] > div[data-testid="stVerticalBlock"] {
            background-color: #FFFFFF !important;
            border-radius: 16px !important;
            padding: 18px !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.session_state.setdefault("cart", {})
    st.session_state.setdefault("selected_category", "All")
    st.session_state.setdefault("payment_method", "Cash")

    categories, products = _fetch_menu_data(get_conn)
    if not products:
        st.info("There are no available products yet. Ask the administrator to add menu items.")
        return

    menu_col, order_col = st.columns([1.65, 1], gap="large")
    with menu_col:
        _render_menu_panel(categories, products)
    with order_col:
        _render_order_panel(user_id)
