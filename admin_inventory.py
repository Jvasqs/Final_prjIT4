
import sqlite3
import pandas as pd
import streamlit as st


# ==============================================================
# 1. DATABASE COMPATIBILITY / PRICE COLUMN
# ==============================================================

def ensure_ingredient_price_column(get_conn):
    """
    Add unit_cost to older databases.
    Existing ingredient records are preserved.
    """

    with get_conn() as conn:

        columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(ingredients)"
            ).fetchall()
        }

        if "unit_cost" not in columns:

            conn.execute("""
                ALTER TABLE ingredients
                ADD COLUMN unit_cost REAL NOT NULL DEFAULT 0
            """)


# ==============================================================
# 2. INVENTORY MANAGEMENT
# ==============================================================

def render_inventory_tab(current_user_id, get_conn, log_activity):

    # Make sure older databases have the price column.
    ensure_ingredient_price_column(get_conn)

    # Main page layout
    left, right = st.columns([1, 1.6])

    # ==========================================================
    # LEFT COLUMN: INGREDIENT MANAGEMENT
    # ==========================================================

    with left.container(border=True):

        # ------------------------------------------------------
        # 2.1 ADD INGREDIENT
        # ------------------------------------------------------

        st.subheader("Add Ingredient")

        name = st.text_input(
            "Ingredient name",
            key="ingredient_name"
        )

        col_qty, col_unit = st.columns(2)

        with col_qty:
            qty = st.number_input(
                "Starting quantity",
                min_value=0.0,
                value=0.0,
                key="starting_quantity"
            )

        with col_unit:
            unit = st.selectbox(
                "Unit",
                ["g", "ml", "pcs", "kg", "L"],
                key="ingredient_unit"
            )

        col_cost, col_min = st.columns(2)

        with col_cost:
            unit_cost = st.number_input(
                "Unit price (₱)",
                min_value=0.0,
                value=0.0,
                step=0.50,
                help="Price per 1 g, 1 ml, 1 pc, etc.",
                key="starting_unit_cost"
            )

        with col_min:
            minimum = st.number_input(
                "Low-stock alert level",
                min_value=0.0,
                value=100.0,
                key="ingredient_minimum"
            )

        if st.button(
            "Save Ingredient",
            type="primary",
            use_container_width=True,
            key="save_new_ingredient_btn"
        ):

            if not name.strip():

                st.warning("Enter an ingredient name.")

            else:

                try:

                    with get_conn() as conn:

                        # Check for duplicate ingredient names
                        duplicate = conn.execute(
                            """
                            SELECT ingredient_id
                            FROM ingredients
                            WHERE ingredient_name = ? COLLATE NOCASE
                            """,
                            (name.strip(),)
                        ).fetchone()

                        if duplicate:
                            st.error("Ingredient already exists.")
                            st.stop()

                        # Save ingredient information
                        cur = conn.execute(
                            """
                            INSERT INTO ingredients
                            (
                                ingredient_name,
                                quantity,
                                unit,
                                minimum_stock,
                                unit_cost
                            )
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                name.strip(),
                                qty,
                                unit,
                                minimum,
                                unit_cost
                            )
                        )

                        ingredient_id = cur.lastrowid

                        # Record starting stock
                        if qty > 0:

                            conn.execute(
                                """
                                INSERT INTO stock_movements
                                (
                                    ingredient_id,
                                    user_id,
                                    movement_type,
                                    quantity,
                                    reason
                                )
                                VALUES (?, ?, 'Stock In', ?, ?)
                                """,
                                (
                                    ingredient_id,
                                    current_user_id,
                                    qty,
                                    "Initial stock"
                                )
                            )

                    # Record admin activity
                    log_activity(
                        current_user_id,
                        "Added Ingredient",
                        f"{name.strip()} | "
                        f"{qty:g} {unit} | "
                        f"₱{unit_cost:,.2f}/{unit}"
                    )

                    st.success("Ingredient saved successfully.")
                    st.rerun()

                except sqlite3.IntegrityError:
                    st.error("Could not save ingredient. Check the information.")

                except Exception as error:
                    st.error(f"An error occurred: {error}")

        # ------------------------------------------------------
        # 2.2 ADJUST STOCK
        # ------------------------------------------------------

        st.divider()
        st.subheader("Adjust Stock")

        with get_conn() as conn:

            ingredients = conn.execute(
                """
                SELECT
                    ingredient_id,
                    ingredient_name,
                    quantity,
                    unit
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if ingredients:

            imap = {
                f'{r["ingredient_name"]} '
                f'({r["quantity"]:g} {r["unit"]})':
                    dict(r)
                for r in ingredients
            }

            chosen = st.selectbox(
                "Ingredient to adjust",
                list(imap),
                key="adjust_ingredient"
            )

            item = imap[chosen]

            st.caption(
                f'Available stock: {item["quantity"]:g} '
                f'{item["unit"]}'
            )

            col_mov, col_amt = st.columns(2)

            with col_mov:
                movement = st.selectbox(
                    "Movement",
                    ["Stock In", "Stock Out", "Adjustment"],
                    key="stock_movement_type"
                )

            with col_amt:
                amount = st.number_input(
                    "Quantity",
                    min_value=0.01,
                    value=1.0,
                    key="stock_adjustment_amount"
                )

            reason = st.text_input(
                "Reason",
                placeholder="e.g. Physical stock count",
                key="stock_adjustment_reason"
            )

            if st.button(
                "Update Stock",
                use_container_width=True
            ):

                old_qty = float(item["quantity"])

                # Calculate new stock quantity
                if movement == "Stock In":

                    new_qty = old_qty + amount
                    movement_amount = amount
                    movement_reason = reason.strip() or "Manual stock in"

                elif movement == "Stock Out":

                    if amount > old_qty:
                        st.error(
                            "You cannot remove more than the available stock."
                        )
                        st.stop()

                    new_qty = old_qty - amount
                    movement_amount = amount
                    movement_reason = reason.strip() or "Manual stock out"

                else:

                    # Adjustment represents the actual physical stock.
                    new_qty = amount
                    movement_amount = abs(new_qty - old_qty)

                    if new_qty > old_qty:
                        movement_reason = reason.strip() or "Stock count increase"
                    elif new_qty < old_qty:
                        movement_reason = reason.strip() or "Stock count decrease"
                    else:
                        movement_reason = reason.strip() or "No stock difference"

                try:

                    with get_conn() as conn:

                        # Update ingredient quantity
                        conn.execute(
                            """
                            UPDATE ingredients
                            SET quantity = ?,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE ingredient_id = ?
                            """,
                            (
                                new_qty,
                                item["ingredient_id"]
                            )
                        )

                        # Record movement only when quantity changes
                        if movement_amount > 0:

                            conn.execute(
                                """
                                INSERT INTO stock_movements
                                (
                                    ingredient_id,
                                    user_id,
                                    movement_type,
                                    quantity,
                                    reason
                                )
                                VALUES (?, ?, ?, ?, ?)
                                """,
                                (
                                    item["ingredient_id"],
                                    current_user_id,
                                    movement,
                                    movement_amount,
                                    movement_reason
                                )
                            )

                    log_activity(
                        current_user_id,
                        "Stock Movement",
                        f'{item["ingredient_name"]}: '
                        f'{movement}, {old_qty:g} to {new_qty:g}'
                    )

                    st.success("Stock updated successfully.")
                    st.rerun()

                except Exception as error:
                    st.error(f"Could not update stock: {error}")

        else:

            st.info("Add an ingredient to start tracking stock.")

        # ------------------------------------------------------
        # 2.3 UPDATE EXISTING INGREDIENT PRICE
        # ------------------------------------------------------

        st.divider()
        st.subheader("Update Ingredient Price")

        with get_conn() as conn:

            price_ingredients = conn.execute(
                """
                SELECT
                    ingredient_id,
                    ingredient_name,
                    unit,
                    unit_cost
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if price_ingredients:

            price_map = {
                f'{r["ingredient_name"]} ({r["unit"]})':
                    dict(r)
                for r in price_ingredients
            }

            selected_price_item = st.selectbox(
                "Select ingredient",
                list(price_map),
                key="price_ingredient"
            )

            selected_item = price_map[selected_price_item]

            current_price = float(
                selected_item["unit_cost"] or 0
            )

            # Display existing price
            st.metric(
                "Current Unit Price",
                f'₱{current_price:,.2f} / {selected_item["unit"]}'
            )

            # Enter new price
            new_price = st.number_input(
                "New Unit Price (₱)",
                min_value=0.0,
                value=current_price,
                step=0.50,
                format="%.2f",
                key=f'new_price_{selected_item["ingredient_id"]}'
            )

            if st.button(
                "Update Ingredient Price",
                type="primary",
                use_container_width=True
            ):

                if new_price == current_price:

                    st.info("No price changes detected.")

                else:

                    try:

                        with get_conn() as conn:

                            conn.execute(
                                """
                                UPDATE ingredients
                                SET unit_cost = ?,
                                    updated_at = CURRENT_TIMESTAMP
                                WHERE ingredient_id = ?
                                """,
                                (
                                    new_price,
                                    selected_item["ingredient_id"]
                                )
                            )

                        log_activity(
                            current_user_id,
                            "Updated Ingredient Price",
                            f'{selected_item["ingredient_name"]}: '
                            f'₱{current_price:,.2f} to '
                            f'₱{new_price:,.2f}'
                        )

                        st.success("Ingredient price updated.")
                        st.rerun()

                    except Exception as error:
                        st.error(f"Could not update price: {error}")

        else:

            st.info("Add ingredients before updating their prices.")

    # ==========================================================
    # RIGHT COLUMN: CURRENT INVENTORY
    # ==============================================================

    with right.container(border=True):

        st.subheader("Current Inventory")

        st.caption(
            "Monitor ingredient quantities, prices, and stock levels."
        )

        # ------------------------------------------------------
        # 2.4 SEARCH AND FILTER
        # ------------------------------------------------------

        col_search, col_filter = st.columns([2, 1])

        with col_search:
            search = st.text_input(
                "🔎 Search Inventory",
                placeholder="Search ingredients...",
                key="inventory_search"
            )

        with col_filter:
            status_filter = st.selectbox(
                "Stock Status",
                ["All", "LOW STOCK", "In Stock"],
                key="inventory_status_filter"
            )

        # ------------------------------------------------------
        # 2.5 RETRIEVE INVENTORY
        # ------------------------------------------------------

        with get_conn() as conn:

            rows = conn.execute(
                """
                SELECT
                    ingredient_id,
                    ingredient_name,
                    quantity,
                    unit,
                    unit_cost,
                    minimum_stock,
                    updated_at
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if rows:

            df = pd.DataFrame([
                dict(row) for row in rows
            ])

            # Determine stock status
            df["Status"] = df.apply(
                lambda row:
                    "LOW STOCK"
                    if row["quantity"] <= row["minimum_stock"]
                    else "In Stock",
                axis=1
            )

            # --------------------------------------------------
            # SEARCH FILTER
            # --------------------------------------------------

            if search.strip():

                search_text = search.strip().lower()

                search_mask = df.apply(
                    lambda row: row.astype(str)
                    .str.lower()
                    .str.contains(
                        search_text,
                        regex=False
                    )
                    .any(),
                    axis=1
                )

                df = df[search_mask]

            # --------------------------------------------------
            # STATUS FILTER
            # --------------------------------------------------

            if status_filter != "All":

                df = df[
                    df["Status"] == status_filter
                ]

            # --------------------------------------------------
            # 2.6 INVENTORY SUMMARY
            # --------------------------------------------------

            total_items = len(rows)

            low_count = sum(
                1 for row in rows
                if row["quantity"] <= row["minimum_stock"]
            )

            matching_items = len(df)

            m1, m2, m3 = st.columns(3)

            m1.metric(
                "Total Ingredients",
                total_items
            )

            m2.metric(
                "Low Stock",
                low_count
            )

            m3.metric(
                "Search Results",
                matching_items
            )

            st.divider()

            # --------------------------------------------------
            # 2.7 DISPLAY INVENTORY TABLE
            # --------------------------------------------------

            if not df.empty:

                display_df = df.rename(
                    columns={
                        "ingredient_id": "ID",
                        "ingredient_name": "Ingredient",
                        "quantity": "Quantity",
                        "unit": "Unit",
                        "unit_cost": "Unit Price (₱)",
                        "minimum_stock": "Minimum Stock",
                        "updated_at": "Last Updated"
                    }
                )

                st.dataframe(
                    display_df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Unit Price (₱)": st.column_config.NumberColumn(
                            format="₱%.2f"
                        )
                    }
                )

            else:

                st.warning("No matching ingredients found.")

        else:

            st.info("No ingredients have been added yet.")

        # ------------------------------------------------------
        # 2.8 STOCK MOVEMENT HISTORY
        # ------------------------------------------------------

        st.divider()

        with st.expander("View Stock Movement History"):

            with get_conn() as conn:

                movements = conn.execute(
                    """
                    SELECT
                        sm.movement_id,
                        i.ingredient_name,
                        sm.movement_type,
                        sm.quantity,
                        i.unit,
                        sm.reason,
                        u.firstname || ' ' || u.lastname AS recorded_by,
                        sm.movement_date
                    FROM stock_movements sm
                    JOIN ingredients i
                        ON sm.ingredient_id = i.ingredient_id
                    JOIN users u
                        ON sm.user_id = u.user_id
                    ORDER BY sm.movement_date DESC,
                             sm.movement_id DESC
                    LIMIT 100
                    """
                ).fetchall()

            if movements:

                st.dataframe(
                    pd.DataFrame([
                        dict(row) for row in movements
                    ]),
                    use_container_width=True,
                    hide_index=True
                )

            else:

                st.info("No stock movements recorded.")


# ==============================================================
# 3. SUPPLIER AND RESTOCK MANAGEMENT
# ==============================================================

def render_purchases_tab(current_user_id, get_conn, log_activity):

    ensure_ingredient_price_column(get_conn)

    left, right = st.columns(2)

    # ==========================================================
    # LEFT COLUMN: SUPPLIER MANAGEMENT
    # ==============================================================

    with left.container(border=True):

        # ------------------------------------------------------
        # 3.1 ADD SUPPLIER
        # ------------------------------------------------------

        st.subheader("Add Supplier")

        name = st.text_input(
            "Supplier name",
            key="supplier_name"
        )

        col_phone, col_email = st.columns(2)

        with col_phone:
            phone = st.text_input(
                "Contact number",
                key="supplier_phone"
            )

        with col_email:
            email = st.text_input(
                "Email address",
                key="supplier_email"
            )

        address = st.text_input(
            "Address",
            key="supplier_address"
        )

        if st.button(
            "Save Supplier",
            type="primary",
            use_container_width=True
        ):

            if not name.strip():

                st.warning("Enter a supplier name.")

            else:

                try:

                    with get_conn() as conn:

                        # Prevent duplicate supplier names
                        duplicate = conn.execute(
                            """
                            SELECT supplier_id
                            FROM suppliers
                            WHERE supplier_name = ? COLLATE NOCASE
                            """,
                            (name.strip(),)
                        ).fetchone()

                        if duplicate:
                            st.error("Supplier already exists.")
                            st.stop()

                        conn.execute(
                            """
                            INSERT INTO suppliers
                            (
                                supplier_name,
                                contact_number,
                                email,
                                address
                            )
                            VALUES (?, ?, ?, ?)
                            """,
                            (
                                name.strip(),
                                phone.strip(),
                                email.strip(),
                                address.strip()
                            )
                        )

                    log_activity(
                        current_user_id,
                        "Added Supplier",
                        name.strip()
                    )

                    st.success("Supplier saved successfully.")
                    st.rerun()

                except sqlite3.IntegrityError:
                    st.error("Could not save supplier.")

                except Exception as error:
                    st.error(f"An error occurred: {error}")

        # ------------------------------------------------------
        # 3.2 SUPPLIER LIST
        # ------------------------------------------------------

        st.divider()
        st.subheader("Supplier List")

        with get_conn() as conn:

            sups = conn.execute(
                """
                SELECT
                    supplier_id,
                    supplier_name,
                    contact_number,
                    email,
                    address
                FROM suppliers
                ORDER BY supplier_name
                """
            ).fetchall()

        if sups:

            supplier_df = pd.DataFrame([
                dict(row) for row in sups
            ])

            supplier_df = supplier_df.rename(
                columns={
                    "supplier_id": "ID",
                    "supplier_name": "Supplier",
                    "contact_number": "Contact Number",
                    "email": "Email",
                    "address": "Address"
                }
            )

            st.dataframe(
                supplier_df,
                use_container_width=True,
                hide_index=True
            )

        else:

            st.info("No suppliers recorded.")

    # ==========================================================
    # RIGHT COLUMN: RESTOCK PURCHASE
    # ==============================================================

    with right.container(border=True):

        # ------------------------------------------------------
        # 3.3 RECORD RESTOCK PURCHASE
        # ------------------------------------------------------

        st.subheader("Record Restock Purchase")

        with get_conn() as conn:

            sups = conn.execute(
                """
                SELECT supplier_id, supplier_name
                FROM suppliers
                ORDER BY supplier_name
                """
            ).fetchall()

            ings = conn.execute(
                """
                SELECT
                    ingredient_id,
                    ingredient_name,
                    unit,
                    quantity,
                    unit_cost
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if sups and ings:

            # Supplier dropdown
            smap = {
                f'{r["supplier_name"]} (ID: {r["supplier_id"]})':
                    r["supplier_id"]
                for r in sups
            }

            # Ingredient dropdown
            imap = {
                f'{r["ingredient_name"]} ({r["unit"]})':
                    dict(r)
                for r in ings
            }

            col_sup, col_ing = st.columns(2)

            with col_sup:

                supplier = st.selectbox(
                    "Supplier",
                    list(smap),
                    key="purchase_supplier"
                )

            with col_ing:

                ingredient = st.selectbox(
                    "Ingredient",
                    list(imap),
                    key="purchase_ingredient"
                )

            selected_ingredient = imap[ingredient]

            # Display current stock
            st.caption(
                f'Current stock: '
                f'{selected_ingredient["quantity"]:g} '
                f'{selected_ingredient["unit"]}'
            )

            col_pqty, col_pcost = st.columns(2)

            with col_pqty:

                quantity = st.number_input(
                    "Quantity purchased",
                    min_value=0.01,
                    value=10.0,
                    key="purchase_quantity"
                )

            with col_pcost:

                cost = st.number_input(
                    "Actual purchase cost per unit (₱)",
                    min_value=0.0,
                    value=float(selected_ingredient["unit_cost"] or 0),
                    step=0.50,
                    format="%.2f",
                    key=f'purchase_unit_cost_{selected_ingredient["ingredient_id"]}'
                )

            # Calculate purchase total
            total = quantity * cost

            st.metric(
                "Purchase Total",
                f"₱{total:,.2f}"
            )

            # --------------------------------------------------
            # SAVE PURCHASE AND INCREASE INVENTORY
            # --------------------------------------------------

            if st.button(
                "Record Purchase & Add Stock",
                type="primary",
                use_container_width=True
            ):

                try:

                    supplier_id = smap[supplier]
                    ingredient_id = selected_ingredient["ingredient_id"]

                    with get_conn() as conn:

                        # Create purchase record
                        cur = conn.execute(
                            """
                            INSERT INTO purchases
                            (
                                supplier_id,
                                user_id,
                                total_amount,
                                status
                            )
                            VALUES (?, ?, ?, 'Received')
                            """,
                            (
                                supplier_id,
                                current_user_id,
                                total
                            )
                        )

                        purchase_id = cur.lastrowid

                        # Save historical purchase item
                        conn.execute(
                            """
                            INSERT INTO purchase_items
                            (
                                purchase_id,
                                ingredient_id,
                                quantity,
                                unit_cost,
                                subtotal
                            )
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                purchase_id,
                                ingredient_id,
                                quantity,
                                cost,
                                total
                            )
                        )

                        # Automatically increase current inventory
                        conn.execute(
                            """
                            UPDATE ingredients
                            SET quantity = quantity + ?,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE ingredient_id = ?
                            """,
                            (
                                quantity,
                                ingredient_id
                            )
                        )

                        # Record stock movement
                        conn.execute(
                            """
                            INSERT INTO stock_movements
                            (
                                ingredient_id,
                                user_id,
                                movement_type,
                                quantity,
                                reason
                            )
                            VALUES (?, ?, 'Stock In', ?, ?)
                            """,
                            (
                                ingredient_id,
                                current_user_id,
                                quantity,
                                f"Purchase #{purchase_id} from {supplier}"
                            )
                        )

                    # Record admin activity
                    log_activity(
                        current_user_id,
                        "Recorded Purchase",
                        f'{ingredient}: +{quantity:g} | '
                        f'₱{total:,.2f}'
                    )

                    st.success(
                        "Purchase saved and inventory increased successfully."
                    )

                    st.rerun()

                except Exception as error:

                    st.error(
                        f"Could not record purchase: {error}"
                    )

        else:

            st.info(
                "Add at least one supplier and one ingredient first."
            )

        # ------------------------------------------------------
        # 3.4 PURCHASE HISTORY
        # ------------------------------------------------------

        st.divider()

        with st.expander("View Purchase History"):

            with get_conn() as conn:

                purchases = conn.execute(
                    """
                    SELECT
                        p.purchase_id,
                        s.supplier_name,
                        u.firstname || ' ' || u.lastname AS recorded_by,
                        p.total_amount,
                        p.status,
                        p.purchase_date
                    FROM purchases p
                    JOIN suppliers s
                        ON p.supplier_id = s.supplier_id
                    JOIN users u
                        ON p.user_id = u.user_id
                    ORDER BY p.purchase_date DESC,
                             p.purchase_id DESC
                    LIMIT 100
                    """
                ).fetchall()

            if purchases:

                purchase_df = pd.DataFrame([
                    dict(row) for row in purchases
                ])

                purchase_df = purchase_df.rename(
                    columns={
                        "purchase_id": "Purchase ID",
                        "supplier_name": "Supplier",
                        "recorded_by": "Recorded By",
                        "total_amount": "Total Amount (₱)",
                        "status": "Status",
                        "purchase_date": "Purchase Date"
                    }
                )

                st.dataframe(
                    purchase_df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Total Amount (₱)": st.column_config.NumberColumn(
                            format="₱%.2f"
                        )
                    }
                )

            else:

                st.info("No purchase records found.")
