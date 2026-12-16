import streamlit as st

from database import verify_user


THEME = {
    "page_bg": "#ffe4c4",
    "card_bg_url": "https://i.pinimg.com/1200x/2c/74/bd/2c74bde9bbea6d84d5ee1aab1cf1d066.jpg",
    "card_overlay": "rgba(25, 14, 8, 0.58)",
    "pattern_size": "380px auto",
    "inner_bg": "#FFFDF9",
    "input_bg": "#F5EBE0",
    "btn_bg": "#8B4513",
    "btn_hover": "#6E360E",
}


def show_login():

    card_bg_css = (
        f'linear-gradient({THEME["card_overlay"]}, {THEME["card_overlay"]}), '
        f'url("{THEME["card_bg_url"]}")'
    )

    st.markdown(f"""
    <style>
    .stApp, [data-testid="stAppViewContainer"] {{
        background: {THEME["page_bg"]} !important;
        background-color: {THEME["page_bg"]} !important;
    }}

    .st-key-outer_card,
    div[data-testid="stVerticalBlockBorderWrapper"].st-key-outer_card {{
        background: {card_bg_css} !important;
        background-size: {THEME["pattern_size"]} !important;
        background-repeat: repeat !important;
        background-position: center !important;
        border: none !important;
        border-radius: 24px !important;
        box-shadow: 0 22px 50px rgba(44, 30, 22, 0.35) !important;
        padding: 36px 40px !important;
        max-width: 900px;
        margin: 1.5rem auto;
    }}

    .st-key-outer_card > div {{
        background: transparent !important;
        background-color: transparent !important;
    }}

    .stApp .split-left,
    .stApp .split-left h1,
    .stApp .split-left h1 span {{
        color: #FFFFFF !important;
        -webkit-text-fill-color: #FFFFFF !important;
    }}

    .split-left {{
        padding: 16px;
        min-height: 330px;
        display: flex;
        flex-direction: column;
        justify-content: center;
    }}

    .stApp .split-left h1 {{
        font-size: 36px !important;
        font-weight: 800 !important;
        line-height: 1.15 !important;
        margin: 14px 0 8px 0 !important;
        text-shadow: 0 2px 10px rgba(0, 0, 0, 0.85) !important;
    }}

    .stApp .split-left p {{
        color: #FFE4C4 !important;
        -webkit-text-fill-color: #FFE4C4 !important;
        font-size: 14px !important;
        text-shadow: 0 1px 6px rgba(0, 0, 0, 0.85) !important;
    }}

    .split-badge {{
        background: rgba(139, 69, 19, 0.92);
        color: #FFE4C4 !important;
        padding: 6px 14px;
        border-radius: 20px;
        width: fit-content;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1.2px;
    }}

    .st-key-inner_card,
    div[data-testid="stVerticalBlockBorderWrapper"].st-key-inner_card {{
        background: {THEME["inner_bg"]} !important;
        background-color: {THEME["inner_bg"]} !important;
        border: 1px solid #E6CCB2 !important;
        border-radius: 18px !important;
        box-shadow: 0 12px 30px rgba(0, 0, 0, 0.35) !important;
        padding: 26px !important;
    }}

    .card-title {{
        text-align: center;
        font-weight: 800;
        font-size: 20px;
        color: #2C1E16 !important;
        margin-bottom: 10px;
        letter-spacing: 0.8px;
    }}

    .st-key-inner_card label p {{
        color: #4A3222 !important;
        font-weight: 600 !important;
    }}

    .st-key-inner_card [data-testid="stTextInputRootElement"],
    .st-key-inner_card [data-baseweb="input"],
    .st-key-inner_card [data-baseweb="base-input"] {{
        background-color: {THEME["input_bg"]} !important;
        border-radius: 999px !important;
        border: 1px solid #D4A373 !important;
        padding-left: 10px !important;
    }}

    .st-key-inner_card input {{
        color: #2C1E16 !important;
        -webkit-text-fill-color: #2C1E16 !important;
        background-color: transparent !important;
    }}

    .st-key-inner_card input::placeholder {{
        color: #8C735B !important;
        -webkit-text-fill-color: #8C735B !important;
    }}

    .st-key-inner_card button[kind="primary"] {{
        background: {THEME["btn_bg"]} !important;
        color: white !important;
        border-radius: 30px !important;
        border: 0 !important;
        font-weight: 700 !important;
        padding: 10px 18px !important;
        margin-top: 8px !important;
    }}

    .st-key-inner_card button[kind="primary"]:hover {{
        background: {THEME["btn_hover"]} !important;
    }}

    .st-key-inner_card button[kind="primary"] p {{
        color: white !important;
    }}
    </style>
    """, unsafe_allow_html=True)

    # MAIN LOGIN CARD
    with st.container(border=True, key="outer_card"):

        left, right = st.columns(
            [1.1, 1],
            vertical_alignment="center"
        )

        # LEFT WELCOME PANEL
        with left:
            st.markdown("""
            <div class="split-left">
                <div class="split-badge">☕ SPECIALTY COFFEE & POS</div>
                <h1 style="color: #FFFFFF !important;">
                    WELCOME<br>
                    <span style="font-size:24px; font-weight:600; color: #FFFFFF !important;">to</span><br>
                    CALM BREW
                </h1>
                <p style="color: #FFE4C4 !important;">
                    Crafted for coffee lovers and creative minds.
                    Sign in to manage orders and menu items.
                </p>
            </div>
            """, unsafe_allow_html=True)

        # RIGHT LOGIN PANEL
        with right:
            with st.container(border=True, key="inner_card"):

                st.markdown(
                    '<div class="card-title">CALM BREW</div>',
                    unsafe_allow_html=True
                )

                st.subheader("Log In")

                fname = st.text_input(
                    "First Name",
                    key="login_fname",
                    placeholder="Enter your first name"
                )

                pwd = st.text_input(
                    "Password",
                    type="password",
                    key="login_pass",
                    placeholder="Enter your password"
                )

                if st.button(
                    "Log In",
                    type="primary",
                    use_container_width=True
                ):

                    if not fname.strip() or not pwd:
                        st.warning(
                            "Please enter your first name and password."
                        )

                    else:
                        user = verify_user(fname, pwd)

                        if user:
                            st.session_state.update(
                                logged_in=True,
                                user_id=user[0],
                                username=user[1],
                                role=user[2],
                                page="DASHBOARD",
                                cart={},
                            )

                            st.rerun()

                        else:
                            st.error(
                                "We couldn't log you in. "
                                "Check your name and password."
                            )
