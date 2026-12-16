from pathlib import Path
import sqlite3
import uuid
import pandas as pd
import streamlit as st


MAIN_CATEGORIES = ["Drinks", "Pastries"]
SIZE_RULE = {
    "8oz Small": 8 / 12,
    "12oz Medium": 1.0,
    "16oz Large": 16 / 12,
}
SIZES = list(SIZE_RULE)


# ==========================================================
# DATABASE SCHEMA HELPERS
# ==========================================================

def _ensure_image_column(get_conn):
    with get_conn() as conn:
        for sql in (
            "ALTER TABLE products ADD COLUMN image_url TEXT DEFAULT ''",
            "ALTER TABLE products ADD COLUMN is_deleted INTEGER DEFAULT 0",
        ):
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass


def ensure_category_schema(get_conn):
    with get_conn() as conn:
        try:
            conn.execute(
                "ALTER TABLE categories ADD COLUMN main_category TEXT DEFAULT 'Pastries'"
            )
        except sqlite3.OperationalError:
            pass

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS product_sizes (
                product_id INTEGER,
                size_name TEXT,
                price REAL,
                PRIMARY KEY(product_id, size_name)
            )
            """
        )

        for old, new in zip(("Small", "Medium", "Large"), SIZES):
            conn.execute(
                "UPDATE product_sizes SET size_name=? WHERE size_name=?",
                (new, old)
            )

        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS remove_product_sizes
            AFTER DELETE ON products
            BEGIN
                DELETE FROM product_sizes WHERE product_id=OLD.product_id;
            END
            """
        )


def _size_amounts(base, unit):
    return ", ".join(
        f"{size}: {base * multiplier:.2f} {unit}"
        for size, multiplier in SIZE_RULE.items()
    )


def _save_uploaded_image(uploaded_file, link_text):
    final_img = link_text.strip()

    if uploaded_file is not None:
        img_dir = Path("static/products")
        img_dir.mkdir(parents=True, exist_ok=True)

        save_path = img_dir / (
            f"{uuid.uuid4().hex}{Path(uploaded_file.name).suffix}"
        )
        save_path.write_bytes(uploaded_file.getbuffer())
        final_img = str(save_path)

    return final_img


def _flash(message):
    st.session_state["menu_flash"] = message
    st.rerun()


def _get_active_products(get_conn):
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT
                p.product_id,
                p.product_name,
                p.category_id,
                p.description,
                p.price,
                p.availability,
                COALESCE(p.image_url, '') AS image_url,
                c.category_name,
                COALESCE(c.main_category, 'Pastries') AS main_category
            FROM products p
            JOIN categories c ON c.category_id = p.category_id
            WHERE COALESCE(p.is_deleted, 0) = 0
            ORDER BY p.product_name
            """
        ).fetchall()


def _get_categories(get_conn):
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT category_id, category_name, main_category
            FROM categories
            WHERE category_name <> 'Archived'
            ORDER BY main_category, category_name
            """
        ).fetchall()


def _get_ingredients(get_conn):
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT ingredient_id, ingredient_name, unit
            FROM ingredients
            ORDER BY ingredient_name
            """
        ).fetchall()


# ==========================================================
# CATEGORY MANAGEMENT
# ==========================================================

def _render_category_panel(current_user_id, get_conn, log_activity):

    st.subheader("Categories")

    main = st.radio(
        "Main category",
        MAIN_CATEGORIES,
        horizontal=True,
        key="new_main_category"
    )

    col_name, col_desc = st.columns(2)
    with col_name:
        name = st.text_input("Sub-category name", key="new_category_name")
    with col_desc:
        desc = st.text_input("Category description", key="new_category_desc")

    if st.button("Save Category", type="primary", key="save_new_category"):

        if not name.strip() or name.strip().lower() == "archived":
            st.warning("Enter a valid category name.")
        else:
            try:
                with get_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO categories
                        (category_name, description, main_category)
                        VALUES (?, ?, ?)
                        """,
                        (name.strip(), desc.strip(), main)
                    )

                log_activity(
                    current_user_id,
                    "Added Category",
                    f"{main}: {name.strip()}"
                )
                _flash("Category saved.")

            except sqlite3.IntegrityError:
                st.error("That category already exists.")

    rows = _get_categories(get_conn)

    if not rows:
        return

    by_id = {row["category_id"]: row for row in rows}

    with st.expander("Edit Category"):
        cid = st.selectbox(
            "Category to edit",
            list(by_id),
            format_func=lambda i: (
                f'{by_id[i]["main_category"]} › {by_id[i]["category_name"]}'
            )
        )

        selected = by_id[cid]

        c_edit1, c_edit2 = st.columns(2)
        with c_edit1:
            new_name = st.text_input(
                "New category name",
                selected["category_name"],
                key=f"rename_category_{cid}"
            )
        with c_edit2:
            new_main = st.selectbox(
                "Main category",
                MAIN_CATEGORIES,
                index=(
                    MAIN_CATEGORIES.index(selected["main_category"])
                    if selected["main_category"] in MAIN_CATEGORIES else 0
                ),
                key=f"move_category_{cid}"
            )

        if st.button("Save Category Changes", type="primary"):
            if not new_name.strip() or new_name.strip().lower() == "archived":
                st.warning("Enter a valid category name.")
            else:
                try:
                    with get_conn() as conn:
                        conn.execute(
                            """
                            UPDATE categories
                            SET category_name=?, main_category=?
                            WHERE category_id=?
                            """,
                            (new_name.strip(), new_main, cid)
                        )

                    log_activity(
                        current_user_id,
                        "Edited Category",
                        f'{selected["category_name"]} -> {new_name.strip()}'
                    )
                    _flash("Category updated.")

                except sqlite3.IntegrityError:
                    st.error("That category name is already used.")

    with st.expander("Remove Category"):
        st.caption(
            "Removing a category also removes its products. Products that "
            "already have sales are hidden so your sales history stays correct."
        )

        for row in rows:
            c_left, c_right = st.columns([4, 1], vertical_alignment="center")
            c_left.write(
                f'{row["main_category"]} › **{row["category_name"]}**'
            )

            with get_conn() as conn:
                count = conn.execute(
                    "SELECT COUNT(*) FROM products "
                    "WHERE category_id=? AND COALESCE(is_deleted, 0)=0",
                    (row["category_id"],)
                ).fetchone()[0]

            confirmed = False

            if count:
                with c_right.popover("Remove", use_container_width=True):
                    st.warning(
                        f"This will also remove {count} product(s) "
                        f'in "{row["category_name"]}".'
                    )
                    confirmed = st.button(
                        "Confirm Remove",
                        key=f"confirm_remove_category_{row['category_id']}",
                        type="primary",
                        use_container_width=True
                    )
            else:
                confirmed = c_right.button(
                    "Remove",
                    key=f"remove_category_{row['category_id']}",
                    use_container_width=True
                )

            if confirmed:
                _remove_category(get_conn, row["category_id"])

                log_activity(
                    current_user_id,
                    "Removed Category",
                    f'{row["category_name"]} ({count} product(s))'
                )
                _flash("Category removed.")


# ==========================================================
# DRINK SIZES
# ==========================================================

def _sizes(get_conn, product_id):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT size_name, price
            FROM product_sizes
            WHERE product_id=?
            """,
            (product_id,)
        ).fetchall()

    return {
        row["size_name"]: float(row["price"])
        for row in rows
    }


def _render_size_panel(current_user_id, get_conn, log_activity):

    st.subheader("Drink Sizes & Prices")

    with get_conn() as conn:
        drinks = conn.execute(
            """
            SELECT p.product_id, p.product_name
            FROM products p
            JOIN categories c ON c.category_id=p.category_id
            WHERE c.main_category='Drinks'
            AND COALESCE(p.is_deleted, 0)=0
            ORDER BY p.product_name
            """
        ).fetchall()

    if not drinks:
        st.info("Add a drink first.")
        return

    names = {
        row["product_id"]: row["product_name"]
        for row in drinks
    }

    pid = st.selectbox(
        "Drink",
        list(names),
        format_func=names.get,
        key="size_drink"
    )

    saved = _sizes(get_conn, pid)

    st.caption("A size left at ₱0 uses the normal product selling price.")

    prices = {}

    cols = st.columns(3)

    for size, col in zip(SIZES, cols):
                prices[size] = col.number_input(
            f"{size} price (₱)",
            min_value=0.0,
            value=saved.get(size, 0.0),
            step=5.0,
            key=f"size_price_{pid}_{size}"
        )

    if st.button("Save Sizes", type="primary"):
        with get_conn() as conn:
            conn.execute(
                "DELETE FROM product_sizes WHERE product_id=?",
                (pid,)
            )

            conn.executemany(
                """
                INSERT INTO product_sizes(product_id, size_name, price)
                VALUES (?, ?, ?)
                """,
                [
                    (pid, size, price)
                    for size, price in prices.items()
                    if price > 0
                ]
            )

        log_activity(
            current_user_id,
            "Updated Sizes",
            names[pid]
        )
        _flash(f'Sizes saved for {names[pid]}.')


def choose_size(get_conn, product_id, base_price):
    """Return (size_name, selling_price, recipe_multiplier)."""

    ensure_category_schema(get_conn)

    with get_conn() as conn:
        drink = conn.execute(
            """
            SELECT 1
            FROM products p
            JOIN categories c ON c.category_id=p.category_id
            WHERE p.product_id=?
            AND c.main_category='Drinks'
            """,
            (product_id,)
        ).fetchone()

    if not drink:
        return None, float(base_price), 1.0

    saved = _sizes(get_conn, product_id)

    size = st.radio(
        "Size",
        SIZES,
        index=1,
        format_func=lambda s: (
            f"{s} · ₱{saved.get(s, float(base_price)):,.2f}"
        ),
        horizontal=True,
        key=f"order_size_{product_id}"
    )

    return (
        size,
        saved.get(size, float(base_price)),
        SIZE_RULE[size]
    )


# ==========================================================
# PRODUCT DELETION
# ==========================================================

def _delete_product(get_conn, product_id):
    with get_conn() as conn:
        sold = conn.execute(
            """
            SELECT 1 FROM order_items
            WHERE product_id=?
            LIMIT 1
            """,
            (product_id,)
        ).fetchone()

        conn.execute(
            "DELETE FROM recipe_items WHERE product_id=?",
            (product_id,)
        )

        if sold:
            conn.execute(
                """
                UPDATE products
                SET is_deleted=1,
                    availability='Unavailable',
                    product_name=product_name || ' (deleted #' || product_id || ')'
                WHERE product_id=?
                """,
                (product_id,)
            )
        else:
            conn.execute(
                "DELETE FROM products WHERE product_id=?",
                (product_id,)
            )


def _remove_category(get_conn, category_id):
    """Remove a category together with its products.

    Products that were never sold are deleted. Products that already appear
    in past orders are hidden (soft-deleted) and moved to the hidden
    'Archived' category so sales history stays intact.
    """
    with get_conn() as conn:
        product_ids = [
            r[0] for r in conn.execute(
                "SELECT product_id FROM products WHERE category_id=?",
                (category_id,)
            ).fetchall()
        ]

    for pid in product_ids:
        _delete_product(get_conn, pid)
        try:
            with get_conn() as conn:
                conn.execute(
                    "DELETE FROM product_sizes WHERE product_id=? "
                    "AND NOT EXISTS "
                    "(SELECT 1 FROM products WHERE product_id=?)",
                    (pid, pid)
                )
        except sqlite3.OperationalError:
            pass

    with get_conn() as conn:
        left = conn.execute(
            "SELECT COUNT(*) FROM products WHERE category_id=?",
            (category_id,)
        ).fetchone()[0]

        if left:
            conn.execute(
                """
                INSERT OR IGNORE INTO categories
                (category_name, description, main_category)
                VALUES ('Archived', 'Hidden category for removed items', 'Pastries')
                """
            )
            archived_id = conn.execute(
                "SELECT category_id FROM categories WHERE category_name='Archived'"
            ).fetchone()[0]
            conn.execute(
                "UPDATE products SET category_id=? WHERE category_id=?",
                (archived_id, category_id)
            )

        conn.execute(
            "DELETE FROM categories WHERE category_id=?",
            (category_id,)
        )


# ==========================================================
# MENU & RECIPE MANAGEMENT
# ==========================================================

def render_menu_tab(current_user_id, get_conn, log_activity):

    _ensure_image_column(get_conn)
    ensure_category_schema(get_conn)

    if "menu_flash" in st.session_state:
        st.success(st.session_state.pop("menu_flash"))

    st.header("Menu & Recipe Management")

    category_tab, product_tab, recipe_tab, size_tab, photo_tab = st.tabs([
        "Categories",
        "Add Product",
        "Recipes",
        "Drink Sizes",
        "Product Photos"
    ])

    # CATEGORIES
    with category_tab:
        _render_category_panel(
            current_user_id, get_conn, log_activity
        )

    # ADD PRODUCT
    with product_tab:

        cats = _get_categories(get_conn)
        ingredients = _get_ingredients(get_conn)

        cmap = {
            f'{row["main_category"]} › {row["category_name"]}':
                row["category_id"]
            for row in cats
        }

        imap = {
            f'{row["ingredient_name"]} ({row["unit"]})':
                row["ingredient_id"]
            for row in ingredients
        }

        if not cmap:
            st.info("Create a category first.")
        elif not imap:
            st.info("Add ingredients in Inventory first.")
        else:
            version = st.session_state.get("add_form_version", 0)

            col_p1, col_p2 = st.columns(2)
            with col_p1:
                category = st.selectbox(
                    "Category",
                    list(cmap),
                    key=f"add_category_{version}"
                )
            with col_p2:
                name = st.text_input(
                    "Product name",
                    key=f"add_product_name_{version}"
                )

            description = st.text_area(
                "Short description",
                key=f"add_product_description_{version}"
            )

            col_p3, col_p4 = st.columns(2)
            with col_p3:
                price = st.number_input(
                    "Selling price (₱)",
                    min_value=0.0,
                    value=100.0,
                    step=5.0,
                    key=f"add_product_price_{version}"
                )
            with col_p4:
                availability = st.selectbox(
                    "Availability",
                    ["Available", "Unavailable"],
                    key=f"add_product_availability_{version}"
                )

            is_drink = category.startswith("Drinks ›")

            st.markdown(
                f"**Recipe ingredients ({'12oz base recipe' if is_drink else 'per serving'})**"
            )

            recipe = st.session_state.setdefault(
                "new_product_recipe", {}
            )

            c1, c2, c3 = st.columns([2.5, 1.2, 1], vertical_alignment="bottom")

            ingredient_label = c1.selectbox(
                "Ingredient",
                list(imap),
                key="new_recipe_ingredient"
            )

            amount = c2.number_input(
                "Quantity",
                min_value=0.01,
                value=10.0,
                step=1.0,
                key="new_recipe_amount"
            )

            if c3.button("＋ Add", key="add_recipe_ingredient", use_container_width=True):
                recipe[imap[ingredient_label]] = (
                    ingredient_label,
                    float(amount)
                )
                st.rerun()

            if recipe:
                list_col, _ = st.columns([2, 1])
                with list_col:
                    with st.container(border=True):
                        for ingredient_id, (label, qty) in list(recipe.items()):
                            left, right = st.columns([3.5, 1], vertical_alignment="center")
                            left.write(f"**{label}**: `{qty:g}`")
                            if right.button(
                                "Remove",
                                key=f"remove_new_recipe_{ingredient_id}",
                                use_container_width=True
                            ):
                                del recipe[ingredient_id]
                                st.rerun()

            col_img1, col_img2 = st.columns(2)
            with col_img1:
                photo = st.file_uploader(
                    "Product photo (optional)",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"new_product_photo_{version}"
                )
            with col_img2:
                image_url = st.text_input(
                    "Or paste image URL",
                    key=f"new_product_image_url_{version}"
                )

            if st.button("Save Product", type="primary"):

                if not name.strip():
                    st.warning("Enter a product name.")
                elif not recipe:
                    st.warning("Add at least one recipe ingredient.")
                else:
                    final_image = _save_uploaded_image(
                        photo, image_url
                    )

                    try:
                        with get_conn() as conn:
                            cur = conn.execute(
                                """
                                INSERT INTO products
                                (
                                    category_id,
                                    product_name,
                                    description,
                                    price,
                                    availability,
                                    image_url
                                )
                                VALUES (?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    cmap[category],
                                    name.strip(),
                                    description.strip(),
                                    price,
                                    availability,
                                    final_image
                                )
                            )

                            conn.executemany(
                                """
                                INSERT INTO recipe_items
                                (product_id, ingredient_id, quantity_used)
                                VALUES (?, ?, ?)
                                """,
                                [
                                    (cur.lastrowid, iid, qty)
                                    for iid, (_, qty) in recipe.items()
                                ]
                            )

                        log_activity(
                            current_user_id,
                            "Added Product",
                            name.strip()
                        )

                        st.session_state["new_product_recipe"] = {}

                        st.session_state["add_form_version"] = version + 1
                        _flash("Product added successfully.")

                    except sqlite3.IntegrityError as error:
                        st.error(f"Could not add product: {error}")

    # RECIPES
    with recipe_tab:

        products = _get_active_products(get_conn)
        ingredients = _get_ingredients(get_conn)

        if not products or not ingredients:
            st.info("Add at least one product and one ingredient first.")
        else:
            pmap = {
                row["product_name"]: row["product_id"]
                for row in products
            }

            imap = {
                f'{row["ingredient_name"]} ({row["unit"]})':
                    row["ingredient_id"]
                for row in ingredients
            }

            with st.container(border=True):
                r_col1, r_col2, r_col3, r_col4 = st.columns(
                    [2.5, 2.5, 1.5, 1.5],
                    vertical_alignment="bottom"
                )

                with r_col1:
                    product = st.selectbox(
                        "Select product",
                        list(pmap),
                        key="recipe_product"
                    )

                with r_col2:
                    ingredient = st.selectbox(
                        "Select ingredient",
                        list(imap),
                        key="recipe_ingredient"
                    )

                with r_col3:
                    amount = st.number_input(
                        "Qty per serving",
                        min_value=0.01,
                        value=1.0,
                        step=0.5,
                        key="recipe_quantity"
                    )

                with r_col4:
                    save_recipe_clicked = st.button(
                        "Save Ingredient",
                        type="primary",
                        use_container_width=True
                    )

            with get_conn() as conn:
                is_drink = conn.execute(
                    """
                    SELECT 1
                    FROM products p
                    JOIN categories c ON c.category_id=p.category_id
                    WHERE p.product_id=?
                    AND c.main_category='Drinks'
                    """,
                    (pmap[product],)
                ).fetchone()

            if is_drink:
                st.caption(
                    "Enter the recipe amount for the 12oz base size."
                )

            if save_recipe_clicked:
                with get_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO recipe_items
                        (product_id, ingredient_id, quantity_used)
                        VALUES (?, ?, ?)
                        ON CONFLICT(product_id, ingredient_id)
                        DO UPDATE SET quantity_used=excluded.quantity_used
                        """,
                        (
                            pmap[product],
                            imap[ingredient],
                            amount
                        )
                    )

                log_activity(
                    current_user_id,
                    "Updated Recipe",
                    f"{product}: {ingredient}, {amount:g}"
                )
                _flash("Recipe ingredient saved.")

            with get_conn() as conn:
                linked = conn.execute(
                    """
                    SELECT
                        ri.ingredient_id,
                        i.ingredient_name,
                        i.unit,
                        ri.quantity_used
                    FROM recipe_items ri
                    JOIN ingredients i ON i.ingredient_id=ri.ingredient_id
                    WHERE ri.product_id=?
                    ORDER BY i.ingredient_name
                    """,
                    (pmap[product],)
                ).fetchall()

            st.subheader(f"Recipe for {product}")

            if linked:
                list_col, _ = st.columns([2, 1])
                with list_col:
                    with st.container(border=True):
                        h1, h2, h3 = st.columns([3, 1.5, 1])
                        h1.markdown("**Ingredient**")
                        h2.markdown("**Amount**")
                        h3.markdown("**Action**")
                        st.markdown(
                            "<hr style='margin: 4px 0 12px 0; opacity: 0.3;'>",
                            unsafe_allow_html=True
                        )

                        for row in linked:
                            c1, c2, c3 = st.columns(
                                [3, 1.5, 1],
                                vertical_alignment="center"
                            )
                            c1.write(row["ingredient_name"])
                            c2.markdown(f'`{row["quantity_used"]:g} {row["unit"]}`')

                            if c3.button(
                                "Remove",
                                key=f"remove_recipe_{pmap[product]}_{row['ingredient_id']}",
                                use_container_width=True
                            ):
                                with get_conn() as conn:
                                    conn.execute(
                                        """
                                        DELETE FROM recipe_items
                                        WHERE product_id=? AND ingredient_id=?
                                        """,
                                        (pmap[product], row["ingredient_id"])
                                    )

                                log_activity(
                                    current_user_id,
                                    "Removed Recipe Ingredient",
                                    f'{product}: {row["ingredient_name"]}'
                                )
                                st.rerun()
            else:
                st.info("No recipe ingredients linked to this product.")

    # DRINK SIZES
    with size_tab:
        _render_size_panel(
            current_user_id, get_conn, log_activity
        )

    # PRODUCT PHOTOS
    with photo_tab:

        products = _get_active_products(get_conn)

        if products:
            pmap = {
                row["product_name"]: row["product_id"]
                for row in products
            }

            selected = st.selectbox(
                "Select product",
                list(pmap),
                key="photo_product"
            )

            col_up, col_url = st.columns(2)
            with col_up:
                uploaded = st.file_uploader(
                    "Upload new product photo",
                    type=["png", "jpg", "jpeg", "webp"],
                    key="replacement_product_photo"
                )
            with col_url:
                url = st.text_input(
                    "Or paste new image URL",
                    key="replacement_product_url"
                )

            if st.button("Update Product Photo", type="primary"):
                final_image = _save_uploaded_image(uploaded, url)

                if not final_image:
                    st.warning("Upload a photo or paste an image URL.")
                else:
                    with get_conn() as conn:
                        conn.execute(
                            """
                            UPDATE products
                            SET image_url=?
                            WHERE product_id=?
                            """,
                            (final_image, pmap[selected])
                        )

                    log_activity(
                        current_user_id,
                        "Updated Product Photo",
                        selected
                    )
                    _flash("Product photo updated.")
        else:
            st.info("Add a product first.")


# ==========================================================
# PRODUCT AVAILABILITY
# ==========================================================

def render_product_availability_tab(
    current_user_id, get_conn, log_activity
):

    _ensure_image_column(get_conn)
    ensure_category_schema(get_conn)

    st.header("Product Availability")
    st.caption("Search products, change their availability, or remove them.")

    col_s, col_f = st.columns([2, 1])
    with col_s:
        search = st.text_input(
            "🔎 Search Products",
            placeholder="Search by product name or category...",
            key="availability_search"
        )
    with col_f:
        status_filter = st.selectbox(
            "Availability filter",
            ["All", "Available", "Unavailable"],
            key="availability_status_filter"
        )

    rows = _get_active_products(get_conn)

    if not rows:
        st.info("No products have been added yet.")
        return

    df = pd.DataFrame([dict(row) for row in rows])

    if search.strip():
        query = search.strip().lower()
        mask = (
            df["product_name"].astype(str).str.lower().str.contains(query, regex=False)
            | df["category_name"].astype(str).str.lower().str.contains(query, regex=False)
            | df["main_category"].astype(str).str.lower().str.contains(query, regex=False)
        )
        df = df[mask]

    if status_filter != "All":
        df = df[df["availability"] == status_filter]

    total = len(rows)
    available = sum(1 for row in rows if row["availability"] == "Available")
    unavailable = total - available

    a, b, c = st.columns(3)
    a.metric("Total Products", total)
    b.metric("Available", available)
    c.metric("Unavailable", unavailable)

    st.divider()

    if df.empty:
        st.warning("No matching products found.")
        return

    for _, product in df.iterrows():

        pid = int(product["product_id"])

        with st.container(border=True):

            left, middle, right = st.columns([3, 1.5, 1.5], vertical_alignment="center")

            with left:
                st.markdown(f"**{product['product_name']}**")
                st.caption(
                    f"{product['main_category']} › {product['category_name']}"
                )
                if product["description"]:
                    st.caption(product["description"])

            with middle:
                st.write(f"₱{float(product['price']):,.2f}")
                st.write(product["availability"])

            with right:
                new_status = (
                    "Unavailable"
                    if product["availability"] == "Available"
                    else "Available"
                )

                if st.button(
                    f"Set {new_status}",
                    key=f"set_availability_{pid}",
                    use_container_width=True
                ):
                    with get_conn() as conn:
                        conn.execute(
                            """
                            UPDATE products
                            SET availability=?
                            WHERE product_id=?
                            """,
                            (new_status, pid)
                        )

                    log_activity(
                        current_user_id,
                        "Changed Availability",
                        f'{product["product_name"]}: {new_status}'
                    )
                    st.rerun()

                with st.popover("Remove Product", use_container_width=True):
                    st.warning(
                        "Products with past sales will be hidden instead of physically deleted."
                    )

                    if st.button(
                        "Confirm Remove",
                        key=f"confirm_remove_{pid}",
                        type="primary",
                        use_container_width=True
                    ):
                        _delete_product(get_conn, pid)
                        log_activity(
                            current_user_id,
                            "Removed Product",
                            product["product_name"]
                        )
                        st.rerun()


# ==========================================================
# PRODUCT COST & ESTIMATED PROFIT
# ==========================================================

def render_product_cost_tab(get_conn):

    st.header("Product Cost & Estimated Profit")

    st.caption(
        "Ingredient costs use the latest received purchase price or the ingredient's saved unit price."
    )

    search = st.text_input(
        "🔎 Search Products",
        placeholder="Search by product name or category...",
        key="product_cost_search"
    )

    with get_conn() as conn:
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(ingredients)").fetchall()
        }
        if "unit_cost" not in cols:
            conn.execute(
                "ALTER TABLE ingredients ADD COLUMN unit_cost REAL NOT NULL DEFAULT 0"
            )

        rows = conn.execute(
            """
            WITH latest_cost AS (
                SELECT
                    pi.ingredient_id,
                    pi.unit_cost,
                    pi.purchase_item_id,
                    ROW_NUMBER() OVER (
                        PARTITION BY pi.ingredient_id
                        ORDER BY pi.purchase_item_id DESC
                    ) AS rn
                FROM purchase_items pi
                JOIN purchases pu
                    ON pu.purchase_id = pi.purchase_id
                WHERE pu.status = 'Received'
            ),
            recipe_cost AS (
                SELECT
                    ri.product_id,
                    SUM(
                        ri.quantity_used * COALESCE(
                            lc.unit_cost,
                            NULLIF(i.unit_cost, 0),
                            0
                        )
                    ) AS ingredient_cost,
                    COUNT(*) AS recipe_count,
                    SUM(
                        CASE
                            WHEN COALESCE(lc.unit_cost, NULLIF(i.unit_cost, 0), 0) <= 0 THEN 1
                            ELSE 0
                        END
                    ) AS missing_cost_count
                FROM recipe_items ri
                JOIN ingredients i
                    ON i.ingredient_id = ri.ingredient_id
                LEFT JOIN latest_cost lc
                    ON lc.ingredient_id = ri.ingredient_id
                    AND lc.rn = 1
                GROUP BY ri.product_id
            )
            SELECT
                p.product_id,
                p.product_name,
                p.price,
                c.category_name,
                COALESCE(c.main_category, 'Pastries') AS main_category,
                COALESCE(rc.ingredient_cost, 0) AS ingredient_cost,
                COALESCE(rc.recipe_count, 0) AS recipe_count,
                COALESCE(rc.missing_cost_count, 0) AS missing_cost_count
            FROM products p
            JOIN categories c
                ON c.category_id = p.category_id
            LEFT JOIN recipe_cost rc
                ON rc.product_id = p.product_id
            WHERE COALESCE(p.is_deleted, 0) = 0
            ORDER BY p.product_name
            """
        ).fetchall()

        missing_ingredients = conn.execute(
            """
            SELECT DISTINCT
                i.ingredient_name
            FROM ingredients i
            WHERE COALESCE(i.unit_cost, 0) <= 0
            AND NOT EXISTS (
                SELECT 1
                FROM purchase_items pi
                JOIN purchases pu
                    ON pu.purchase_id = pi.purchase_id
                WHERE pi.ingredient_id = i.ingredient_id
                AND pu.status = 'Received'
                AND pi.unit_cost > 0
            )
            ORDER BY i.ingredient_name
            """
        ).fetchall()

    if not rows:
        st.info("Add products to see cost and profit estimates.")
        return

    df = pd.DataFrame([dict(row) for row in rows])

    if search.strip():
        query = search.strip().lower()
        mask = (
            df["product_name"].astype(str).str.lower().str.contains(query, regex=False)
            | df["category_name"].astype(str).str.lower().str.contains(query, regex=False)
            | df["main_category"].astype(str).str.lower().str.contains(query, regex=False)
        )
        df = df[mask].copy()

    if df.empty:
        st.warning("No matching products found.")
        return

    df["estimated_profit"] = df["price"] - df["ingredient_cost"]

    df["cost_status"] = df.apply(
        lambda row: (
            "No recipe"
            if row["recipe_count"] == 0
            else "Missing unit price"
            if row["missing_cost_count"] > 0
            else "Complete"
        ),
        axis=1
    )

    m1, m2, m3 = st.columns(3)

    m1.metric("Products Shown", len(df))
    m2.metric(
        "Average Ingredient Cost",
        f'₱{df["ingredient_cost"].mean():,.2f}'
    )
    m3.metric(
        "Average Estimated Profit",
        f'₱{df["estimated_profit"].mean():,.2f}'
    )

    st.divider()

    display = df[
        [
            "product_name",
            "category_name",
            "price",
            "ingredient_cost",
            "estimated_profit",
            "cost_status"
        ]
    ].copy()

    display.columns = [
        "Product",
        "Category",
        "Selling Price (₱)",
        "Ingredient Cost (₱)",
        "Estimated Profit (₱)",
        "Cost Status"
    ]

    money_columns = [
        "Selling Price (₱)",
        "Ingredient Cost (₱)",
        "Estimated Profit (₱)"
    ]

    st.dataframe(
        display.style.format({
            column: "₱{:,.2f}"
            for column in money_columns
        }),
        use_container_width=True,
        hide_index=True
    )

    st.caption(
        "Estimated profit = selling price − ingredient cost. "
        "This is not net profit; it excludes labor, rent, utilities, packaging, "
        "and other operating expenses."
    )

    incomplete = df[df["cost_status"] != "Complete"]

    if not incomplete.empty:
        st.warning(
            f"{len(incomplete)} product(s) have incomplete cost information. "
            "Check their recipes or set a unit price for each ingredient in Inventory."
        )

        st.dataframe(
            incomplete[
                ["product_name", "recipe_count", "missing_cost_count", "cost_status"]
            ].rename(columns={
                "product_name": "Product",
                "recipe_count": "Recipe Ingredients",
                "missing_cost_count": "Ingredients Missing Unit Price",
                "cost_status": "Status"
            }),
            use_container_width=True,
            hide_index=True
        )

    if missing_ingredients:
        with st.expander("Ingredients with ₱0.00 unit price"):
            st.write(
                ", ".join(
                    row["ingredient_name"]
                    for row in missing_ingredients
                )
            )
