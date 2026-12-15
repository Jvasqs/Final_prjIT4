
import sqlite3
import pandas as pd
import streamlit as st


# ==============================================================
# INVENTORY MANAGEMENT
# ==============================================================

def render_inventory_tab(current_user_id, get_conn, log_activity):

    # Divide the page into two columns
    left, right = st.columns([1, 1.6])

    # ==========================================================
    # LEFT COLUMN: ADD INGREDIENT
    # ==============================================================

    with left.container(border=True):

        st.subheader("Add Ingredient")

        # Ingredient information
        name = st.text_input(
            "Ingredient name",
            key="ingredient_name"
        )

        qty = st.number_input(
            "Starting quantity",
            min_value=0.0,
            value=0.0,
            key="starting_quantity"
        )

        unit = st.selectbox(
            "Unit",
            ["g", "ml", "pcs", "kg", "L"],
            key="ingredient_unit"
        )

        minimum = st.number_input(
            "Low-stock alert level",
            min_value=0.0,
            value=100.0,
            key="ingredient_minimum"
        )

        # Save the new ingredient
        if st.button("Save Ingredient", type="primary"):

            if not name.strip():

                st.warning("Enter an ingredient name.")

            else:

                try:

                    with get_conn() as conn:

                        cur = conn.execute(
                            """
                            INSERT INTO ingredients
                            (
                                ingredient_name,
                                quantity,
                                unit,
                                minimum_stock
                            )
                            VALUES (?, ?, ?, ?)
                            """,
                            (
                                name.strip(),
                                qty,
                                unit,
                                minimum
                            )
                        )

                        # Record initial stock if quantity is greater than zero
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
                                VALUES (?, ?, 'Stock In', ?, 'Initial stock')
                                """,
                                (
                                    cur.lastrowid,
                                    current_user_id,
                                    qty
                                )
                            )

                    # Record admin activity
                    log_activity(
                        current_user_id,
                        "Added Ingredient",
                        name.strip()
                    )

                    st.success("Ingredient saved.")
                    st.rerun()

                except sqlite3.IntegrityError:

                    st.error("That ingredient already exists.")

        # ======================================================
        # ADJUST STOCK
        # ======================================================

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

            # Create a list of ingredients for the dropdown
            imap = {
                f'{r["ingredient_name"]} ({r["quantity"]:g} {r["unit"]})':
                    dict(r)
                for r in ingredients
            }

            chosen = st.selectbox(
                "Ingredient to adjust",
                list(imap),
                key="adjust_ingredient"
            )

            movement = st.selectbox(
                "Movement",
                ["Stock In", "Stock Out", "Adjustment"],
                key="stock_movement_type"
            )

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

            if st.button("Update Stock"):

                item = imap[chosen]

                old_qty = float(item["quantity"])

                # Calculate the new stock quantity
                if movement == "Stock In":

                    new_qty = old_qty + amount
                    movement_amount = amount

                elif movement == "Stock Out":

                    if amount > old_qty:

                        st.error(
                            "You cannot remove more than the available stock."
                        )

                        st.stop()

                    new_qty = old_qty - amount
                    movement_amount = amount

                else:

                    # Adjustment sets the actual physical stock quantity
                    new_qty = amount

                    # Record the difference between old and new stock
                    movement_amount = abs(new_qty - old_qty)

                # Save inventory changes
                with get_conn() as conn:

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
                            reason.strip() or "Manual adjustment"
                        )
                    )

                # Record admin activity
                log_activity(
                    current_user_id,
                    "Stock Movement",
                    f'{item["ingredient_name"]}: {movement}, '
                    f'{old_qty:g} to {new_qty:g}'
                )

                st.success("Stock updated.")
                st.rerun()

        else:

            st.info(
                "Add an ingredient to start tracking stock."
            )

    # ==========================================================
    # RIGHT COLUMN: CURRENT INVENTORY
    # ==============================================================

    with right.container(border=True):

        st.subheader("Current Inventory")

        st.caption(
            "Search for ingredients by name, quantity, unit, or stock status."
        )

        # ======================================================
        # INVENTORY SEARCH BAR
        # ======================================================

        search = st.text_input(
            "🔎 Search Inventory",
            placeholder="Search ingredients...",
            key="inventory_search"
        )

        # Optional stock status filter
        status_filter = st.selectbox(
            "Filter by Stock Status",
            [
                "All",
                "LOW STOCK",
                "In Stock"
            ],
            key="inventory_status_filter"
        )

        # ======================================================
        # GET INVENTORY DATA
        # ======================================================

        with get_conn() as conn:

            rows = conn.execute(
                """
                SELECT
                    ingredient_id,
                    ingredient_name,
                    quantity,
                    unit,
                    minimum_stock,
                    updated_at
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if rows:

            # Convert database records into a DataFrame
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

            # ==================================================
            # SEARCH FILTER
            # ==================================================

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

            # ==================================================
            # STATUS FILTER
            # ==================================================

            if status_filter != "All":

                df = df[
                    df["Status"] == status_filter
                ]

            # ==================================================
            # INVENTORY SUMMARY
            # ==================================================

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

            # ==================================================
            # DISPLAY SEARCH RESULTS
            # ==================================================

            if not df.empty:

                st.dataframe(
                    df,
                    use_container_width=True,
                    hide_index=True
                )

            else:

                st.warning(
                    "No matching ingredients found."
                )

        else:

            st.info(
                "No ingredients have been added yet."
            )


# ==============================================================
# SUPPLIER AND RESTOCK MANAGEMENT
# ==============================================================

def render_purchases_tab(current_user_id, get_conn, log_activity):

    left, right = st.columns(2)

    # ==========================================================
    # LEFT COLUMN: ADD SUPPLIER
    # ==============================================================

    with left.container(border=True):

        st.subheader("Add Supplier")

        name = st.text_input(
            "Supplier name",
            key="supplier_name"
        )

        phone = st.text_input(
            "Contact number",
            key="supplier_phone"
        )

        email = st.text_input(
            "Email address",
            key="supplier_email"
        )

        address = st.text_input(
            "Address",
            key="supplier_address"
        )

        if st.button("Save Supplier", type="primary"):

            if not name.strip():

                st.warning("Enter a supplier name.")

            else:

                try:

                    with get_conn() as conn:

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

                    st.success("Supplier saved.")
                    st.rerun()

                except sqlite3.IntegrityError:

                    st.error(
                        "Could not save supplier. Check whether the supplier already exists."
                    )

        # ======================================================
        # SUPPLIER LIST
        # ======================================================

        st.divider()
        st.subheader("Supplier List")

        with get_conn() as conn:

            sups = conn.execute(
                """
                SELECT
                    supplier_name,
                    contact_number,
                    email
                FROM suppliers
                ORDER BY supplier_name
                """
            ).fetchall()

        if sups:

            st.dataframe(
                pd.DataFrame([
                    dict(row) for row in sups
                ]),
                use_container_width=True,
                hide_index=True
            )

        else:

            st.info("No suppliers recorded.")

    # ==========================================================
    # RIGHT COLUMN: RECORD RESTOCK PURCHASE
    # ==============================================================

    with right.container(border=True):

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
                SELECT ingredient_id, ingredient_name, unit
                FROM ingredients
                ORDER BY ingredient_name
                """
            ).fetchall()

        if sups and ings:

            # Create supplier and ingredient dropdowns
            smap = {
                r["supplier_name"]: r["supplier_id"]
                for r in sups
            }

            imap = {
                f'{r["ingredient_name"]} ({r["unit"]})':
                    r["ingredient_id"]
                for r in ings
            }

            supplier = st.selectbox(
                "Supplier",
                list(smap),
                key="purchase_supplier"
            )

            ingredient = st.selectbox(
                "Ingredient",
                list(imap),
                key="purchase_ingredient"
            )

            quantity = st.number_input(
                "Quantity purchased",
                min_value=0.01,
                value=10.0,
                key="purchase_quantity"
            )

            cost = st.number_input(
                "Cost per unit (₱)",
                min_value=0.0,
                value=50.0,
                key="purchase_unit_cost"
            )

            # Calculate purchase total
            total = quantity * cost

            st.metric(
                "Purchase Total",
                f"₱{total:,.2f}"
            )

            # Save purchase and increase inventory
            if st.button(
                "Record Purchase & Add Stock",
                type="primary"
            ):

                try:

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
                                smap[supplier],
                                current_user_id,
                                total
                            )
                        )

                        purchase_id = cur.lastrowid

                        ingredient_id = imap[ingredient]

                        # Save purchase item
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

                        # Automatically increase inventory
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

                    log_activity(
                        current_user_id,
                        "Recorded Purchase",
                        f"{ingredient}: +{quantity:g}"
                    )

                    st.success(
                        "Purchase saved and stock increased."
                    )

                    st.rerun()

                except sqlite3.IntegrityError as error:

                    st.error(
                        f"Could not record purchase: {error}"
                    )

        else:

            st.info(
                "Add at least one supplier and one ingredient first."
            )
