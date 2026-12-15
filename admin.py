
import pandas as pd
import streamlit as st

from database import get_connection, log_activity
from admin_menu import (
    render_menu_tab,
    render_product_availability_tab,
    render_product_cost_tab,
)
from admin_inventory import (
    render_inventory_tab,
    render_purchases_tab,
)


# ============================================================================
# ADMIN ACCESS CHECK
# ============================================================================

def _is_admin(current_user_id):
    if current_user_id is None:
        return False

    with get_connection() as conn:
        user = conn.execute(
            "SELECT role FROM users WHERE user_id = ?",
            (current_user_id,),
        ).fetchone()

    return (
        user is not None
        and str(user["role"]).lower() == "admin"
    )


# ============================================================================
# DASHBOARD METRICS
# ============================================================================

def _get_dashboard_metrics(conn):
    sales = conn.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM orders
        WHERE status = 'Completed'
        AND date(order_date) = date('now', 'localtime')
        """
    ).fetchone()[0]

    orders = conn.execute(
        """
        SELECT COUNT(*)
        FROM orders
        WHERE status = 'Completed'
        AND date(order_date) = date('now', 'localtime')
        """
    ).fetchone()[0]

    product_cols = {
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(products)"
        ).fetchall()
    }

    if "is_deleted" in product_cols:
        product_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM products
            WHERE is_deleted = 0
            """
        ).fetchone()[0]
    else:
        product_count = conn.execute(
            "SELECT COUNT(*) FROM products"
        ).fetchone()[0]

    low_stock = conn.execute(
        """
        SELECT COUNT(*)
        FROM ingredients
        WHERE quantity <= minimum_stock
        """
    ).fetchone()[0]

    return sales, orders, product_count, low_stock


# ============================================================================
# OVERVIEW DATA
# ============================================================================

def _get_recent_orders(conn):
    return conn.execute(
        """
        SELECT
            o.order_id,
            u.firstname,
            o.order_date,
            o.total_amount,
            o.payment_method
        FROM orders o
        JOIN users u ON u.user_id = o.cashier_id
        ORDER BY o.order_id DESC
        LIMIT 8
        """
    ).fetchall()


def _get_inventory_alerts(conn):
    return conn.execute(
        """
        SELECT
            ingredient_name,
            quantity,
            unit,
            minimum_stock
        FROM ingredients
        WHERE quantity <= minimum_stock
        ORDER BY quantity ASC
        """
    ).fetchall()


def _get_payment_summary(conn):
    return conn.execute(
        """
        SELECT
            payment_method,
            SUM(total_amount) AS total
        FROM orders
        WHERE status = 'Completed'
        GROUP BY payment_method
        ORDER BY total DESC
        """
    ).fetchall()


# ============================================================================
# KPI CARDS
# ============================================================================

def _render_metric_cards(sales, orders, products, low_stock):
    metric_columns = st.columns(4, gap="medium")

    metrics = [
        ("Today's Sales", f"₱{sales:,.2f}"),
        ("Orders Today", f"{orders:,}"),
        ("Menu Products", f"{products:,}"),
        ("Low Stock Items", f"{low_stock:,}"),
    ]

    for column, (label, value) in zip(metric_columns, metrics):
        with column:
            with st.container(border=True):
                st.metric(
                    label=label,
                    value=value,
                )


# ============================================================================
# OVERVIEW TAB
# ============================================================================

def _render_overview(recent, low, payment):
    left, right = st.columns(
        [1.2, 1],
        gap="large",
    )

    with left:
        with st.container(border=True):
            st.subheader("Recent Orders")
            st.caption("Latest recorded transactions")

            if recent:
                recent_df = pd.DataFrame(
                    [dict(row) for row in recent]
                )

                st.dataframe(
                    recent_df,
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info("No orders have been recorded yet.")

    with right:
        with st.container(border=True):
            st.subheader("Inventory Alerts")
            st.caption("Ingredients that have reached their minimum stock")

            if low:
                low_df = pd.DataFrame(
                    [dict(row) for row in low]
                )

                st.dataframe(
                    low_df,
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.success(
                    "All ingredients are above their minimum stock level."
                )

    st.write("")

    with st.container(border=True):
        st.subheader("Sales by Payment Method")
        st.caption("Completed sales grouped by payment method")

        if payment:
            payment_df = pd.DataFrame(
                [dict(row) for row in payment]
            )

            payment_df["total"] = pd.to_numeric(
                payment_df["total"],
                errors="coerce",
            ).fillna(0)

            st.bar_chart(
                payment_df.set_index("payment_method")["total"],
                use_container_width=True,
            )
        else:
            st.info(
                "Sales charts will appear after the first completed order."
            )


# ============================================================================
# MAIN ADMIN DASHBOARD
# ============================================================================

def show_admin_dashboard(current_user_id):

    # Always verify access using the database.
    if not _is_admin(current_user_id):
        st.error(
            "Access denied. Only administrators can access this dashboard."
        )
        return

    st.title("Calm Brew Admin Dashboard")
    st.caption(
        "Manage sales, products, recipes, inventory, and suppliers."
    )

    # Load dashboard information.
    with get_connection() as conn:
        sales, orders, product_count, low_stock = (
            _get_dashboard_metrics(conn)
        )

        recent = _get_recent_orders(conn)
        low = _get_inventory_alerts(conn)
        payment = _get_payment_summary(conn)

    # KPI CARDS
    _render_metric_cards(
        sales,
        orders,
        product_count,
        low_stock,
    )

    st.write("")

    # DASHBOARD TABS
    tabs = st.tabs([
        "Overview",
        "Menu & Recipes",
        "Product Availability",
        "Product Cost & Profit",
        "Inventory",
        "Suppliers & Restock",
    ])

    # OVERVIEW
    with tabs[0]:
        _render_overview(
            recent,
            low,
            payment,
        )

    # MENU & RECIPES
    with tabs[1]:
        render_menu_tab(
            current_user_id,
            get_connection,
            log_activity,
        )

    # PRODUCT AVAILABILITY
    with tabs[2]:
        render_product_availability_tab(
            current_user_id,
            get_connection,
            log_activity,
        )

    # PRODUCT COST & PROFIT
    with tabs[3]:
        render_product_cost_tab(get_connection)

    # INVENTORY
    with tabs[4]:
        render_inventory_tab(
            current_user_id,
            get_connection,
            log_activity,
        )

    # SUPPLIERS & RESTOCK
    with tabs[5]:
        render_purchases_tab(
            current_user_id,
            get_connection,
            log_activity,
        )
