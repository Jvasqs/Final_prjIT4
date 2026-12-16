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
                "ALTER TABLE categories ADD COLUMN main_category TEXT DEFAULT 'Drinks'"
            )
        except sqlite3.OperationalError:
            pass

        conn.execute(
            """
            UPDATE categories
            SET main_category = 'Pastries'
            WHERE LOWER(TRIM(category_name)) LIKE '%pastr%'
              AND category_name <> 'Archived'
            """
        )

        conn.execute(
            """
            UPDATE categories
            SET main_category = 'Drinks'
            WHERE (main_category IS NULL OR main_category NOT IN ('Drinks', 'Pastries'))
              AND category_name <> 'Archived'
            """
        )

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

# ==========================================================
# 5. DRINK SIZE MANAGEMENT
# ==========================================================

def _render_size_panel(current_user_id, get_conn, log_activity):
    """Allow the admin to set separate prices for each drink size."""
    st.subheader("Drink Sizes & Prices")

    with get_conn() as conn:
        drinks = conn.execute(
            """
            SELECT p.product_id, p.product_name
            FROM products p
            JOIN categories c ON c.category_id = p.category_id
            WHERE c.main_category = 'Drinks'
              AND COALESCE(p.is_deleted, 0) = 0
            ORDER BY p.product_name
            """
        ).fetchall()

    if not drinks:
        st.info("Add a drink first.")
        return

    names = {row["product_id"]: row["product_name"] for row in drinks}
    product_id = st.selectbox(
        "Drink", list(names), format_func=names.get, key="size_drink"
    )
    saved_prices = _sizes(get_conn, product_id)

    st.caption("A size left at ₱0 uses the normal product selling price.")
    prices = {}
    columns = st.columns(3)

    for size, column in zip(SIZES, columns):
        prices[size] = column.number_input(
            f"{size} price (₱)",
            min_value=0.0,
            value=saved_prices.get(size, 0.0),
            step=5.0,
            key=f"size_price_{product_id}_{size}"
        )

    if st.button("Save Sizes", type="primary"):
        with get_conn() as conn:
            conn.execute(
                "DELETE FROM product_sizes WHERE product_id = ?",
                (product_id,)
            )
            conn.executemany(
                """
                INSERT INTO product_sizes (product_id, size_name, price)
                VALUES (?, ?, ?)
                """,
                [
                    (product_id, size, price)
                    for size, price in prices.items()
                    if price > 0
                ]
            )

        log_activity(current_user_id, "Updated Sizes", names[product_id])
        _flash(f"Sizes saved for {names[product_id]}.")


def choose_size(get_conn, product_id, base_price):
    """Return (size_name, selling_price, recipe_multiplier) for a drink."""
    ensure_category_schema(get_conn)

    with get_conn() as conn:
        is_drink = conn.execute(
            """
            SELECT 1
            FROM products p
            JOIN categories c ON c.category_id = p.category_id
            WHERE p.product_id = ? AND c.main_category = 'Drinks'
            """,
            (product_id,)
        ).fetchone()

    if not is_drink:
        return None, float(base_price), 1.0

    saved_prices = _sizes(get_conn, product_id)
    selected_size = st.radio(
        "Size",
        SIZES,
        index=1,
        format_func=lambda size: (
            f"{size} · ₱{saved_prices.get(size, float(base_price)):,.2f}"
        ),
        horizontal=True,
        key=f"order_size_{product_id}"
    )

    return (
        selected_size,
        saved_prices.get(selected_size, float(base_price)),
        SIZE_RULE[selected_size]
    )


# ==========================================================
# 6. PRODUCT DELETION
# ==========================================================

def _delete_product(get_conn, product_id):
    """Delete an unused product; retain a hidden record if it was sold."""
    with get_conn() as conn:
        sold = conn.execute(
            """
            SELECT 1
            FROM order_items
            WHERE product_id = ?
            LIMIT 1
            """,
            (product_id,)
        ).fetchone()

        # Remove recipe links before deleting or archiving the product.
        conn.execute(
            "DELETE FROM recipe_items WHERE product_id = ?",
            (product_id,)
        )

        if sold:
            conn.execute(
                """
                UPDATE products
                SET is_deleted = 1,
                    availability = 'Unavailable',
                    product_name = product_name || ' (deleted #' || product_id || ')'
                WHERE product_id = ?
                """,
                (product_id,)
            )
        else:
            conn.execute(
                "DELETE FROM products WHERE product_id = ?",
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
# 7. MENU AND RECIPE MANAGEMENT
# ==========================================================

def render_menu_tab(current_user_id, get_conn, log_activity):
    """Main admin interface for categories, products, recipes, sizes and photos."""
    _ensure_image_column(get_conn)
    ensure_category_schema(get_conn)

    if "menu_flash" in st.session_state:
        st.success(st.session_state.pop("menu_flash"))

    st.header("Menu & Recipe Management")

    category_tab, product_tab, recipe_tab, size_tab, photo_tab = st.tabs(
        ["Categories", "Add Product", "Recipes", "Drink Sizes", "Product Photos"]
    )

    # ------------------------------------------------------
    # 7A. CATEGORY TAB
    # ------------------------------------------------------
    with category_tab:
        _render_category_panel(current_user_id, get_conn, log_activity)

    # ------------------------------------------------------
    # 7B. ADD PRODUCT TAB
    # ------------------------------------------------------
    with product_tab:
        categories = _get_categories(get_conn)
        ingredients = _get_ingredients(get_conn)

        category_map = {
            f'{row["main_category"]} › {row["category_name"]}': row["category_id"]
            for row in categories
        }
        ingredient_map = {
            f'{row["ingredient_name"]} ({row["unit"]})': row["ingredient_id"]
            for row in ingredients
        }

        if not category_map:
            st.info("Create a category first.")
        elif not ingredient_map:
            st.info("Add ingredients in Inventory first.")
        else:
            form_version = st.session_state.get("add_form_version", 0)

            col1, col2 = st.columns(2)
            with col1:
                category_label = st.selectbox(
                    "Category", list(category_map), key=f"add_category_{form_version}"
                )
            with col2:
                product_name = st.text_input(
                    "Product name", key=f"add_product_name_{form_version}"
                )

            description = st.text_area(
                "Short description", key=f"add_product_description_{form_version}"
            )

            col3, col4 = st.columns(2)
            with col3:
                selling_price = st.number_input(
                    "Selling price (₱)", min_value=0.0, value=100.0,
                    step=5.0, key=f"add_product_price_{form_version}"
                )
            with col4:
                availability = st.selectbox(
                    "Availability", ["Available", "Unavailable"],
                    key=f"add_product_availability_{form_version}"
                )

            is_drink = category_label.startswith("Drinks ›")
            recipe_heading = "12oz base recipe" if is_drink else "per serving"
            st.markdown(f"**Recipe ingredients ({recipe_heading})**")

            new_recipe = st.session_state.setdefault("new_product_recipe", {})
            recipe_col1, recipe_col2, recipe_col3 = st.columns(
                [2.5, 1.2, 1], vertical_alignment="bottom"
            )
            ingredient_label = recipe_col1.selectbox(
                "Ingredient", list(ingredient_map), key="new_recipe_ingredient"
            )
            quantity = recipe_col2.number_input(
                "Quantity", min_value=0.01, value=10.0, step=1.0,
                key="new_recipe_amount"
            )

            if recipe_col3.button(
                "＋ Add", key="add_recipe_ingredient", use_container_width=True
            ):
                ingredient_id = ingredient_map[ingredient_label]
                new_recipe[ingredient_id] = (ingredient_label, float(quantity))
                st.rerun()

            if new_recipe:
                recipe_list_col, _ = st.columns([2, 1])
                with recipe_list_col:
                    with st.container(border=True):
                        for ingredient_id, (label, amount) in list(new_recipe.items()):
                            left, right = st.columns(
                                [3.5, 1], vertical_alignment="center"
                            )
                            left.write(f"**{label}**: `{amount:g}`")
                            if right.button(
                                "Remove", key=f"remove_new_recipe_{ingredient_id}",
                                use_container_width=True
                            ):
                                del new_recipe[ingredient_id]
                                st.rerun()

            image_col1, image_col2 = st.columns(2)
            with image_col1:
                uploaded_photo = st.file_uploader(
                    "Product photo (optional)",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"new_product_photo_{form_version}"
                )
            with image_col2:
                image_url = st.text_input(
                    "Or paste image URL", key=f"new_product_image_url_{form_version}"
                )

            if st.button("Save Product", type="primary"):
                if not product_name.strip():
                    st.warning("Enter a product name.")
                elif not new_recipe:
                    st.warning("Add at least one recipe ingredient.")
                else:
                    final_image = _save_uploaded_image(uploaded_photo, image_url)
                    try:
                        with get_conn() as conn:
                            cursor = conn.execute(
                                """
                                INSERT INTO products
                                    (category_id, product_name, description,
                                     price, availability, image_url)
                                VALUES (?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    category_map[category_label], product_name.strip(),
                                    description.strip(), selling_price,
                                    availability, final_image
                                )
                            )
                            conn.executemany(
                                """
                                INSERT INTO recipe_items
                                    (product_id, ingredient_id, quantity_used)
                                VALUES (?, ?, ?)
                                """,
                                [
                                    (cursor.lastrowid, ingredient_id, amount)
                                    for ingredient_id, (_, amount) in new_recipe.items()
                                ]
                            )

                        log_activity(current_user_id, "Added Product", product_name.strip())
                        st.session_state["new_product_recipe"] = {}
                        st.session_state["add_form_version"] = form_version + 1
                        _flash("Product added successfully.")
                    except sqlite3.IntegrityError as error:
                        st.error(f"Could not add product: {error}")

    # ------------------------------------------------------
    # 7C. RECIPE MANAGEMENT TAB
    # ------------------------------------------------------
    with recipe_tab:
        products = _get_active_products(get_conn)
        ingredients = _get_ingredients(get_conn)

        if not products or not ingredients:
            st.info("Add at least one product and one ingredient first.")
        else:
            product_map = {row["product_name"]: row["product_id"] for row in products}
            ingredient_map = {
                f'{row["ingredient_name"]} ({row["unit"]})': row["ingredient_id"]
                for row in ingredients
            }

            with st.container(border=True):
                col1, col2, col3, col4 = st.columns(
                    [2.5, 2.5, 1.5, 1.5], vertical_alignment="bottom"
                )
                with col1:
                    selected_product = st.selectbox(
                        "Select product", list(product_map), key="recipe_product"
                    )
                with col2:
                    selected_ingredient = st.selectbox(
                        "Select ingredient", list(ingredient_map), key="recipe_ingredient"
                    )
                with col3:
                    amount = st.number_input(
                        "Qty per serving", min_value=0.01, value=1.0,
                        step=0.5, key="recipe_quantity"
                    )
                with col4:
                    save_recipe = st.button(
                        "Save Ingredient", type="primary", use_container_width=True
                    )

            product_id = product_map[selected_product]
            ingredient_id = ingredient_map[selected_ingredient]

            with get_conn() as conn:
                is_drink = conn.execute(
                    """
                    SELECT 1 FROM products p
                    JOIN categories c ON c.category_id = p.category_id
                    WHERE p.product_id = ? AND c.main_category = 'Drinks'
                    """,
                    (product_id,)
                ).fetchone()

            if is_drink:
                st.caption("Enter the recipe amount for the 12oz base size.")

            if save_recipe:
                with get_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO recipe_items (product_id, ingredient_id, quantity_used)
                        VALUES (?, ?, ?)
                        ON CONFLICT(product_id, ingredient_id)
                        DO UPDATE SET quantity_used = excluded.quantity_used
                        """,
                        (product_id, ingredient_id, amount)
                    )
                log_activity(
                    current_user_id, "Updated Recipe",
                    f"{selected_product}: {selected_ingredient}, {amount:g}"
                )
                _flash("Recipe ingredient saved.")

            with get_conn() as conn:
                linked_ingredients = conn.execute(
                    """
                    SELECT ri.ingredient_id, i.ingredient_name, i.unit, ri.quantity_used
                    FROM recipe_items ri
                    JOIN ingredients i ON i.ingredient_id = ri.ingredient_id
                    WHERE ri.product_id = ?
                    ORDER BY i.ingredient_name
                    """,
                    (product_id,)
                ).fetchall()

            st.subheader(f"Recipe for {selected_product}")
            if linked_ingredients:
                with st.container(border=True):
                    header1, header2, header3 = st.columns([3, 1.5, 1])
                    header1.markdown("**Ingredient**")
                    header2.markdown("**Amount**")
                    header3.markdown("**Action**")

                    for row in linked_ingredients:
                        col1, col2, col3 = st.columns(
                            [3, 1.5, 1], vertical_alignment="center"
                        )
                        col1.write(row["ingredient_name"])
                        col2.markdown(f'`{row["quantity_used"]:g} {row["unit"]}`')
                        if col3.button(
                            "Remove",
                            key=f"remove_recipe_{product_id}_{row['ingredient_id']}",
                            use_container_width=True
                        ):
                            with get_conn() as conn:
                                conn.execute(
                                    """
                                    DELETE FROM recipe_items
                                    WHERE product_id = ? AND ingredient_id = ?
                                    """,
                                    (product_id, row["ingredient_id"])
                                )
                            log_activity(
                                current_user_id, "Removed Recipe Ingredient",
                                f"{selected_product}: {row['ingredient_name']}"
                            )
                            st.rerun()
            else:
                st.info("No recipe ingredients linked to this product.")

    # ------------------------------------------------------
    # 7D. DRINK SIZES TAB
    # ------------------------------------------------------
    with size_tab:
        _render_size_panel(current_user_id, get_conn, log_activity)

    # ------------------------------------------------------
    # 7E. PRODUCT PHOTOS TAB
    # ------------------------------------------------------
    with photo_tab:
        products = _get_active_products(get_conn)
        if products:
            product_map = {row["product_name"]: row["product_id"] for row in products}
            selected_product = st.selectbox(
                "Select product", list(product_map), key="photo_product"
            )

            col1, col2 = st.columns(2)
            with col1:
                uploaded_photo = st.file_uploader(
                    "Upload new product photo",
                    type=["png", "jpg", "jpeg", "webp"],
                    key="replacement_product_photo"
                )
            with col2:
                image_url = st.text_input(
                    "Or paste new image URL", key="replacement_product_url"
                )

            if st.button("Update Product Photo", type="primary"):
                final_image = _save_uploaded_image(uploaded_photo, image_url)
                if not final_image:
                    st.warning("Upload a photo or paste an image URL.")
                else:
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE products SET image_url = ? WHERE product_id = ?",
                            (final_image, product_map[selected_product])
                        )
                    log_activity(current_user_id, "Updated Product Photo", selected_product)
                    _flash("Product photo updated.")
        else:
            st.info("Add a product first.")


# ==========================================================
# 8. PRODUCT AVAILABILITY MANAGEMENT
# ==========================================================

def render_product_availability_tab(current_user_id, get_conn, log_activity):
    """Search products, update availability, and delete/archive products."""
    _ensure_image_column(get_conn)
    ensure_category_schema(get_conn)

    st.header("Product Availability")
    st.caption("Search products, change their availability, or remove them.")

    search_col, filter_col = st.columns([2, 1])
    with search_col:
        search_text = st.text_input(
            "🔎 Search Products",
            placeholder="Search by product name or category...",
            key="availability_search"
        )
    with filter_col:
        status_filter = st.selectbox(
            "Availability filter",
            ["All", "Available", "Unavailable"],
            key="availability_status_filter"
        )

    rows = _get_active_products(get_conn)
    if not rows:
        st.info("No products have been added yet.")
        return

    dataframe = pd.DataFrame([dict(row) for row in rows])

    if search_text.strip():
        query = search_text.strip().lower()
        matches = (
            dataframe["product_name"].astype(str).str.lower().str.contains(query, regex=False)
            | dataframe["category_name"].astype(str).str.lower().str.contains(query, regex=False)
        )
        dataframe = dataframe[matches]

    if status_filter != "All":
        dataframe = dataframe[dataframe["availability"] == status_filter]

    if dataframe.empty:
        st.info("No matching products found.")
        return

    for _, row in dataframe.iterrows():
        product_id = int(row["product_id"])
        with st.container(border=True):
            col1, col2, col3, col4 = st.columns(
                [3, 1.2, 1.5, 1], vertical_alignment="center"
            )
            col1.markdown(
                f"**{row['product_name']}**  \n"
                f"`{row['main_category']} › {row['category_name']}`"
            )
            col2.write(f"₱{float(row['price']):,.2f}")

            new_status = col3.selectbox(
                "Status",
                ["Available", "Unavailable"],
                index=0 if row["availability"] == "Available" else 1,
                key=f"avail_select_{product_id}",
                label_visibility="collapsed"
            )

            if new_status != row["availability"]:
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE products SET availability = ? WHERE product_id = ?",
                        (new_status, product_id)
                    )
                log_activity(
                    current_user_id, "Updated Product Availability",
                    f"{row['product_name']} -> {new_status}"
                )
                st.rerun()

            if col4.button(
                "Delete", key=f"del_prod_{product_id}", use_container_width=True
            ):
                _delete_product(get_conn, product_id)
                log_activity(current_user_id, "Deleted Product", row["product_name"])
                st.rerun()
