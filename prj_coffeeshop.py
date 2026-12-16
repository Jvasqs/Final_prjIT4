import base64
import secrets
from pathlib import Path
import sqlite3
import streamlit as st

from admin import show_admin_dashboard
from database import get_connection, init_db
from login import show_login
from pos import render_pos_terminal


# ============================================================================
# 1. PAGE CONFIGURATION & DATABASE INITIALIZATION
# ============================================================================

st.set_page_config(
    page_title="Calm Brew POS",
    page_icon="☕",
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_resource
def _setup_database():
    init_db()
    with get_connection() as conn:
        for sql in (
            "ALTER TABLE products ADD COLUMN image_url TEXT DEFAULT ''",
            "ALTER TABLE ingredients ADD COLUMN unit_cost REAL NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass

        # login sessions that survive a browser refresh
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token      TEXT PRIMARY KEY,
                user_id    INTEGER NOT NULL,
                username   TEXT,
                role       TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )


_setup_database()


# ============================================================================
# 2. SESSION STATE
# ============================================================================

st.session_state.setdefault("logged_in", False)
st.session_state.setdefault("page", "HOME")
st.session_state.setdefault("cart", {})


# ============================================================================
# 3. PERSISTENT LOGIN / PAGE (survives browser refresh)
# ============================================================================

SESSION_HOURS = 12
VALID_PAGES = {"HOME", "LOGIN", "DASHBOARD"}


def _create_auth_token():
    token = secrets.token_urlsafe(24)
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM auth_sessions "
            "WHERE created_at < datetime('now', ?)",
            (f"-{SESSION_HOURS} hours",),
        )
        conn.execute(
            "INSERT INTO auth_sessions (token, user_id, username, role) "
            "VALUES (?, ?, ?, ?)",
            (
                token,
                st.session_state.get("user_id"),
                st.session_state.get("username"),
                st.session_state.get("role"),
            ),
        )
    return token


def _delete_auth_token(token):
    if not token:
        return
    with get_connection() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))


def _restore_session_from_url():
    """After a refresh, bring back the login and page from the URL."""
    if st.session_state.get("_restore_done"):
        return
    st.session_state["_restore_done"] = True

    token = st.query_params.get("s")
    if token and not st.session_state.get("logged_in"):
        with get_connection() as conn:
            row = conn.execute(
                "SELECT user_id, username, role FROM auth_sessions "
                "WHERE token = ? AND created_at >= datetime('now', ?)",
                (token, f"-{SESSION_HOURS} hours"),
            ).fetchone()
        if row:
            st.session_state.update(
                logged_in=True,
                user_id=row[0],
                username=row[1],
                role=row[2],
                auth_token=token,
            )
        else:
            st.query_params.pop("s", None)

    url_page = str(st.query_params.get("page", "")).upper()
    if url_page in VALID_PAGES:
        st.session_state["page"] = url_page


def _sync_url_state():
    """Keep ?s=<token>&page=<PAGE> in the URL in step with the session."""
    logged_in = st.session_state.get("logged_in", False)

    # user just logged in (login.py sets logged_in) -> issue a token
    if logged_in and not st.session_state.get("auth_token"):
        st.session_state["auth_token"] = _create_auth_token()

    if logged_in:
        if st.query_params.get("s") != st.session_state["auth_token"]:
            st.query_params["s"] = st.session_state["auth_token"]
    elif "s" in st.query_params:
        del st.query_params["s"]

    page = st.session_state.get("page", "HOME")
    if st.query_params.get("page") != page:
        st.query_params["page"] = page


def logout():
    _delete_auth_token(st.session_state.get("auth_token"))

    keys_to_clear = [
        "logged_in",
        "user_id",
        "username",
        "role",
        "cart",
        "last_receipt",
        "auth_token",
    ]

    for key in keys_to_clear:
        st.session_state.pop(key, None)

    st.session_state["logged_in"] = False
    st.session_state["page"] = "HOME"
    st.query_params.clear()

    st.rerun()


# ============================================================================
# 4. LOAD STYLESHEET
# ============================================================================

def _load_stylesheet():
    css_file = Path(__file__).parent / "style.css"

    css = (
        css_file.read_text(encoding="utf-8")
        if css_file.exists()
        else ""
    )

    st.markdown(
        f"<style>{css}</style>",
        unsafe_allow_html=True,
    )


# ============================================================================
# 5. NAVIGATION BAR
# ============================================================================

def _render_navbar():
    logo_path = Path(__file__).parent / "static" / "loggo.jpg"

    if logo_path.exists():
        encoded = base64.b64encode(
            logo_path.read_bytes()
        ).decode()

        logo_html = (
            f'<img src="data:image/jpeg;base64,{encoded}" '
            f'class="brand-logo" alt="Calm Brew logo">'
        )
    else:
        logo_html = (
            '<span class="brand-name">CALM BREW POS</span>'
        )

    logged_in = st.session_state.get("logged_in", False)
    page = st.session_state.get("page", "HOME")
    is_admin = (
        logged_in
        and st.session_state.get("role", "").lower() == "admin"
    )

    if logged_in and is_admin:
        col1, col2, col3, col4 = st.columns(
            [5.8, 1.2, 1.5, 1.2],
            vertical_alignment="center",
        )
    elif logged_in:
        col1, col2, col3 = st.columns(
            [7, 1.2, 1.2],
            vertical_alignment="center",
        )
    else:
        col1, col2 = st.columns(
            [8.5, 1.2],
            vertical_alignment="center",
        )

    with col1:
        st.markdown(
            logo_html,
            unsafe_allow_html=True,
        )

    if logged_in:
        role_label = st.session_state.get(
            "role", "Cashier"
        ).capitalize()

        with col2:
            st.markdown(
                f'<span class="cashier-badge">{role_label}</span>',
                unsafe_allow_html=True,
            )

        if is_admin:
            with col3:
                if page == "DASHBOARD":
                    if st.button(
                        "← Back to POS",
                        key="navbar_pos_toggle",
                        use_container_width=True,
                    ):
                        st.session_state["page"] = "HOME"
                        st.rerun()
                else:
                    if st.button(
                        "Admin Dashboard",
                        key="navbar_dashboard_toggle",
                        use_container_width=True,
                    ):
                        st.session_state["page"] = "DASHBOARD"
                        st.rerun()

            with col4:
                if st.button(
                    "Log Out",
                    key="navbar_admin_logout",
                    use_container_width=True,
                ):
                    logout()

        else:
            with col3:
                if st.button(
                    "Log Out",
                    key="navbar_cashier_logout",
                    use_container_width=True,
                ):
                    logout()

    else:
        with col2:
            if page == "LOGIN":
                if st.button(
                    "← Back to POS",
                    key="navbar_back_home",
                    use_container_width=True,
                ):
                    st.session_state["page"] = "HOME"
                    st.rerun()
            else:
                if st.button(
                    "Log In",
                    key="navbar_login",
                    type="primary",
                    use_container_width=True,
                ):
                    st.session_state["page"] = "LOGIN"
                    st.rerun()

    st.markdown(
        "<hr style='margin: 0.5rem 0 1rem 0; opacity: 0.25;'>",
        unsafe_allow_html=True,
    )


# ============================================================================
# 6. MAIN APPLICATION ROUTER
# ============================================================================

def main():
    _restore_session_from_url()
    _load_stylesheet()
    _render_navbar()
    _sync_url_state()

    page = st.session_state.get("page", "HOME")
    user_id = st.session_state.get("user_id")
    logged_in = st.session_state.get("logged_in", False)
    role = st.session_state.get("role", "").lower()

    # LOGIN PAGE
    if page == "LOGIN" and not logged_in:
        show_login()
        return

    # ADMIN DASHBOARD
    if page == "DASHBOARD":
        if not logged_in or role != "admin":
            st.session_state["page"] = "HOME"
            st.query_params["page"] = "HOME"
            st.rerun()
            return

        show_admin_dashboard(user_id)
        return

    # POS TERMINAL
    render_pos_terminal(
        user_id,
        get_connection,
    )


# ============================================================================
# 7. RUN APPLICATION
# ============================================================================

if __name__ == "__main__":
    main()
