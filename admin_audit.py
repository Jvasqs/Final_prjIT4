
import sqlite3
import pandas as pd
import streamlit as st


# ============================================================================
# ADMIN AUTHORIZATION
# ============================================================================

def _is_admin(user_id, get_conn):

    if user_id is None:
        return False

    with get_conn() as conn:
        user = conn.execute(
            "SELECT role FROM users WHERE user_id = ?",
            (user_id,)
        ).fetchone()

    return bool(
        user and str(user["role"]).strip().lower() == "admin"
    )


# ============================================================================
# FETCH SALES
# ============================================================================

def _get_sales(get_conn):

    with get_conn() as conn:
        return conn.execute("""
            SELECT
                o.order_id,
                o.order_date,
                u.firstname AS cashier,
                o.subtotal,
                o.discount,
                o.total_amount,
                o.payment_method,
                o.status
            FROM orders o
            LEFT JOIN users u
                ON u.user_id = o.cashier_id
            ORDER BY o.order_id DESC
        """).fetchall()


# ============================================================================
# PAST SALES
# ============================================================================

def _render_past_sales(get_conn):

    st.subheader("🧾 Past Sales")

    sales = _get_sales(get_conn)

    if not sales:
        st.info("No sales transactions recorded.")
        return

    df = pd.DataFrame([dict(row) for row in sales])

    completed = df[df["status"] == "Completed"]

    col1, col2, col3 = st.columns(3)

    col1.metric("Total Orders", len(df))

    col2.metric("Completed Orders", len(completed))

    col3.metric(
        "Total Sales",
        f"₱{completed['total_amount'].fillna(0).sum():,.2f}"
    )

    st.divider()

    # SALES FILTERS

    st.markdown("### Transaction History")

    search = st.text_input(
        "Search Order ID or Cashier",
        placeholder="Enter order number or cashier name..."
    )

    filtered = df.copy()

    if search.strip():

        filtered = filtered[
            filtered["order_id"].astype(str).str.contains(
                search.strip(), case=False
            )
            |
            filtered["cashier"].fillna("").str.contains(
                search.strip(), case=False
            )
        ]

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True
    )

    st.divider()

    # ORDER DETAILS

    st.markdown("### Order Details")

    order_options = {
        f"Order #{row['order_id']} | "
        f"₱{float(row['total_amount'] or 0):,.2f} | "
        f"{row['order_date']}": row["order_id"]
        for row in sales
    }

    selected = st.selectbox(
        "Select Transaction",
        list(order_options),
        key="audit_order_selection"
    )

    order_id = order_options[selected]

    with get_conn() as conn:

        order = conn.execute("""
            SELECT *
            FROM orders
            WHERE order_id = ?
        """, (order_id,)).fetchone()

        items = conn.execute("""
            SELECT
                p.product_name,
                oi.quantity,
                oi.unit_price,
                oi.line_total
            FROM order_items oi
            LEFT JOIN products p
                ON p.product_id = oi.product_id
            WHERE oi.order_id = ?
        """, (order_id,)).fetchall()

    if order:

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Subtotal",
            f"₱{order['subtotal']:,.2f}"
        )

        c2.metric(
            "Discount",
            f"₱{order['discount']:,.2f}"
        )

        c3.metric(
            "Total",
            f"₱{order['total_amount']:,.2f}"
        )

        st.write(f"**Order Number:** #{order_id}")
        st.write(f"**Payment Method:** {order['payment_method']}")
        st.write(f"**Status:** {order['status']}")

    st.markdown("#### Purchased Products")

    if items:

        st.dataframe(
            pd.DataFrame([dict(row) for row in items]),
            use_container_width=True,
            hide_index=True
        )

    else:
        st.info("No products found for this transaction.")


# ============================================================================
# RESET SALES
# ============================================================================

def _render_reset_sales(get_conn):

    st.subheader("⚠️ Reset Sales Records")

    st.warning(
        "This permanently deletes all sales transactions and order items. "
        "Inventory, recipes, products, suppliers and user accounts "
        "will remain unchanged."
    )

    with get_conn() as conn:

        order_count = conn.execute(
            "SELECT COUNT(*) FROM orders"
        ).fetchone()[0]

        total_sales = conn.execute("""
            SELECT COALESCE(SUM(total_amount), 0)
            FROM orders
            WHERE status = 'Completed'
        """).fetchone()[0]

    c1, c2 = st.columns(2)

    c1.metric("Orders to Delete", order_count)

    c2.metric(
        "Completed Sales",
        f"₱{total_sales:,.2f}"
    )

    if order_count == 0:
        st.success("There are no sales records to reset.")
        return

    st.divider()

    st.markdown("### Confirm Reset")

    st.caption(
        "This action cannot be undone. Back up your database first."
    )

    confirmation = st.text_input(
        'Type "RESET SALES" to confirm',
        key="audit_reset_confirmation"
    )

    if st.button(
        "🗑️ Reset All Sales",
        type="primary",
        use_container_width=True,
        key="audit_reset_button"
    ):

        if confirmation != "RESET SALES":

            st.error("Confirmation text does not match.")

            return

        try:

            with get_conn() as conn:

                # Delete order items first.
                conn.execute(
                    "DELETE FROM order_items"
                )

                # Delete order records.
                conn.execute(
                    "DELETE FROM orders"
                )

                # Reset SQLite auto-increment counters.
                sequence_exists = conn.execute("""
                    SELECT 1
                    FROM sqlite_master
                    WHERE type = 'table'
                    AND name = 'sqlite_sequence'
                """).fetchone()

                if sequence_exists:

                    conn.execute("""
                        DELETE FROM sqlite_sequence
                        WHERE name IN ('orders', 'order_items')
                    """)

            st.success("All sales records have been reset.")

            st.rerun()

        except sqlite3.Error as error:

            st.error(f"Database error: {error}")


# ============================================================================
# MAIN AUDIT PAGE
# ============================================================================

def render_audit_tab(current_user_id, get_conn, log_activity=None):

    # Verify administrator directly from the database.
    if not _is_admin(current_user_id, get_conn):

        st.error("Access denied. Administrator access required.")

        return

    st.title("📊 Past Sales & Reset")

    st.caption(
        "View previous transactions and manage sales records."
    )

    tabs = st.tabs([
        "🧾 Past Sales",
        "🔄 Reset Sales"
    ])

    with tabs[0]:

        _render_past_sales(get_conn)

    with tabs[1]:

        _render_reset_sales(get_conn)
