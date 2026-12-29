"""
Family Tree Platform - 管理介面模組

此模組提供完整的家族樹平台管理介面，包括：
- 使用者認證與授權（登入、重設密碼）
- 家族成員管理（新增、編輯、刪除成員）
- 家族管理（家族設定、權限管理）
- 資料匯入/匯出功能
- 平台管理功能（僅限平台管理員）

主要功能：
- 提供三種使用者角色：家族成員、家族管理員、平台管理員
- 支援多國語言介面
- 響應式設計，適應不同裝置
- 資料匯出為多種格式（CSV, Excel, JSON）

注意：
- 此模組使用 Streamlit 框架建置網頁介面
- 依賴多個自訂模組處理資料庫操作、電子郵件發送等功能
- 新增 logging for user login and logout
"""
from dotenv import load_dotenv
import inspect
import logging
import os
import streamlit as st
from db_connection import DatabaseError
import db_utils as dbm
import email_utils as eu
import auth_utils as au
import family_accounts as fa
import family_picker
import funcUtils as fu
import nav
import pandas as pd
from media_urls import display_url

# Import database operations
from ops_dbMgmt import init_admin_features
import context_utils as cu
from public_urls import password_reset_base_url, portal_url
from portal_meta import forgot_password_requested, portal_page_title, portal_sidebar_state

# Load environment variables
load_dotenv()

# First paint is the login form. A blank APP_NAME used to leave the tab
# titled "Streamlit". The sidebar starts collapsed so it does not cover
# that form on a phone. Streamlit applies initial_sidebar_state once.
st.set_page_config(
    page_title=portal_page_title(),
    page_icon="🔒",
    layout="wide",
    initial_sidebar_state=portal_sidebar_state(False),
    menu_items=None  # This will be updated after login
)

def _send_reset_if_registered(email):
    """Send a reset link when the address is registered and still under the limit.

    Send failures stay in the log. The page always shows the same sentence.
    """
    log = logging.getLogger("ftpe")
    if not au.reset_may_send(email):
        log.info("Password reset request rate-limited")
        return
    au.record_auth_attempt(email, "reset")
    try:
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                "SELECT id FROM users WHERE email = %s",
                (email,),
            ).fetchone()
        if row is None:
            return
        expires_hours = int(os.getenv("PASSWORD_RESET_TOKEN_EXPIRY_HOURS", "24"))
        token = au.create_password_reset_token(email, expires_hours)
        if not token:
            log.error("Password reset token was not created")
            return
        # https ngrok hosts become http so Safari can open the reset link.
        # https://*.ftrees.app stays https; Cloudflare presents a normal certificate.
        base_url = password_reset_base_url()
        reset_link = f"{base_url}/?token={token}"
        app_name = os.getenv("APP_NAME", "FamilyTrees")
        subject = "Password Reset Request"
        text = f"""
        Hello,

        You have requested to reset your password. Please click the link below to reset your password:

        {reset_link}

        This link will expire in {expires_hours} hours.

        If you did not request this, please ignore this email.

        Regards,
        {app_name} Team
        """
        html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <h2>Password Reset Request</h2>
            <p>Hello,</p>
            <p>You have requested to reset your password. Please click the button below to reset your password:</p>
            <p style="text-align: center; margin: 30px 0;">
                <a href="{reset_link}" style="background-color: #4CAF50; color: white; padding: 10px 20px; text-decoration: none; border-radius: 5px; font-weight: bold;">
                    Reset Password
                </a>
            </p>
            <p>Or copy and paste this link into your browser:</p>
            <p><code>{reset_link}</code></p>
            <p>This link will expire in {expires_hours} hours.</p>
            <p>If you did not request this, please ignore this email.</p>
            <p>Regards,<br>{app_name} Team</p>
        </div>
        """
        publisher = eu.configured_publisher()
        if not publisher.publish_email(subject, text, html_body, [email]):
            log.error(
                "Password reset email was not sent (%s)",
                getattr(publisher, "last_error", None) or "smtp-send",
            )
    except Exception:
        log.error("Password reset request failed", exc_info=True)


_RESET_PASSWORD_SUCCESS = (
    "Password has been reset successfully. You can now login with your new password."
)
_RESET_TOKEN_INVALID = (
    "Invalid or expired token. Please request a new password reset."
)
_LOGIN_INTRO = (
    "This web-based service is part of the FamilyTrees Platform. It is designed for registered family members and administrators to manage front-end users and the back-end database. With this service:"
)
_LOGIN_INTRO_MEMBER = (
    "Registered members can view their family data and explore their own family tree."
)
_LOGIN_INTRO_FAMILY_ADMIN = (
    "Family administrators can manage their family members' information."
)
_LOGIN_INTRO_PLATFORM_ADMIN = (
    "Platform administrators can manage all family trees."
)


def _ui_text(key, fallback):
    """One catalog string, or the English sentence when the key is absent."""
    texts = UI_TEXTS if isinstance(UI_TEXTS, dict) else {}
    value = texts.get(key)
    if value:
        return value
    return fallback


# White on Streamlit's #FF4B4B primary is about 3.3:1. This fill keeps white
# labels at 5.6:1. It is scoped to signed-out primary buttons so the dark
# theme's primary-colored text and links stay on #FF4B4B (about 5.7:1 on
# #0E1117). Changing theme.primaryColor to #c62828 would drop that pair to
# about 3.4:1 and would restyle the whole app, including the light-mode
# override in context_utils.py.
_SIGNED_OUT_PRIMARY = "#c62828"
_SIGNED_OUT_PRIMARY_HOVER = "#b71c1c"
_SIGNED_OUT_BUTTON_CSS = f"""
<style>
button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-primaryFormSubmit"],
button[kind="primary"],
button[kind="primaryFormSubmit"] {{
    background-color: {_SIGNED_OUT_PRIMARY} !important;
    border-color: {_SIGNED_OUT_PRIMARY} !important;
    color: #ffffff !important;
}}
button[data-testid="stBaseButton-primary"]:hover,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover,
button[kind="primary"]:hover,
button[kind="primaryFormSubmit"]:hover,
button[data-testid="stBaseButton-primary"]:focus,
button[data-testid="stBaseButton-primaryFormSubmit"]:focus,
button[kind="primary"]:focus,
button[kind="primaryFormSubmit"]:focus,
button[data-testid="stBaseButton-primary"]:active,
button[data-testid="stBaseButton-primaryFormSubmit"]:active,
button[kind="primary"]:active,
button[kind="primaryFormSubmit"]:active {{
    background-color: {_SIGNED_OUT_PRIMARY_HOVER} !important;
    border-color: {_SIGNED_OUT_PRIMARY_HOVER} !important;
    color: #ffffff !important;
}}
</style>
"""


_TEXT_INPUT_PARAMS = None


def _text_input_params():
    """Parameter names of the installed ``st.text_input``.

    Cached from the real Streamlit function so a test double with
    ``**kwargs`` does not hide ``autocomplete`` or ``type="email"``.
    """
    global _TEXT_INPUT_PARAMS
    if _TEXT_INPUT_PARAMS is not None:
        return _TEXT_INPUT_PARAMS
    try:
        params = inspect.signature(st.text_input).parameters
    except (TypeError, ValueError):
        return {}
    if "type" in params:
        _TEXT_INPUT_PARAMS = params
    return params


_text_input_params()


def _streamlit_supports_email_input():
    """True when this Streamlit accepts ``st.text_input(..., type="email")``.

    The pinned runtime is 1.66.1, which does. ``pyproject.toml`` still allows
    1.54, whose ``type`` is only ``default`` or ``password``.
    """
    type_param = _text_input_params().get("type")
    if type_param is None:
        return False
    annotation = type_param.annotation
    if "email" in str(annotation):
        return True
    args = getattr(annotation, "__args__", ())
    return "email" in args


def _login_email_input(label):
    """Login identifier field: email semantics when Streamlit can render them.

    ``users.email`` is an exact TEXT match. ``auth_utils.create_user`` and the
    login lookup do not require an email format, and User Management can store
    a non-email identifier. Streamlit 1.66.1's ``type="email"`` adds a default
    regex that would refuse those values, so validation is turned off.
    """
    kwargs = {"key": "login_email"}
    params = _text_input_params()
    if "autocomplete" in params:
        kwargs["autocomplete"] = "username"
    if _streamlit_supports_email_input():
        kwargs["type"] = "email"
        # Keep today's layout: 1.66.1 would otherwise add a mail icon and a
        # you@example.com placeholder.
        if "icon" in params:
            kwargs["icon"] = ""
        if "placeholder" in params:
            kwargs["placeholder"] = ""
        if "validate" in params:
            kwargs["validate"] = ""
    return st.text_input(label, **kwargs)


def _login_password_input(label):
    """Password field with current-password autofill when Streamlit supports it."""
    kwargs = {"type": "password", "key": "login_password"}
    if "autocomplete" in _text_input_params():
        kwargs["autocomplete"] = "current-password"
    return st.text_input(label, **kwargs)


def _apply_signed_out_auth_chrome():
    """Contrast for signed-out primary buttons.

    Style-only HTML goes to Streamlit's event container, so the login
    layout does not pick up a blank markdown gap.
    """
    html = getattr(st, "html", None)
    if callable(html):
        html(_SIGNED_OUT_BUTTON_CSS)
        return
    st.markdown(_SIGNED_OUT_BUTTON_CSS, unsafe_allow_html=True)


def _login_heading():
    """App name for the login h1. An empty APP_NAME used to paint a blank title."""
    brand = str(os.getenv("APP_NAME", "") or "").strip() or "FamilyTrees"
    release = str(os.getenv("RELEASE", "") or "").strip()
    if release:
        return f"{brand} {release}"
    return brand


def _show_login_intro():
    """Role summary under the signed-out login form. Missing keys stay English."""
    intro = _ui_text("login_intro", _LOGIN_INTRO)
    member = _ui_text("login_intro_member", _LOGIN_INTRO_MEMBER)
    family_admin = _ui_text("login_intro_family_admin", _LOGIN_INTRO_FAMILY_ADMIN)
    platform_admin = _ui_text("login_intro_platform_admin", _LOGIN_INTRO_PLATFORM_ADMIN)
    st.markdown(
        f"{intro}\n\n- {member}\n- {family_admin}\n- {platform_admin}"
    )


def _query_reset_token():
    """Raw reset token from the page URL, if the link still carries one."""
    token_param = st.query_params.get("token")
    if isinstance(token_param, list):
        token_param = token_param[0] if token_param else None
    if token_param is None:
        return None
    token_param = str(token_param).strip()
    return token_param or None


def _clear_reset_query_token():
    """Drop the reset token from the URL so a rerun cannot validate it again."""
    if "token" in st.query_params:
        del st.query_params["token"]


def _abandon_reset_page():
    """Return to login and forget this reset attempt.

    ``show_login_page`` opens the reset screen whenever ``token`` is still
    in the query string. Clearing it is what makes Back to Login leave.
    """
    st.session_state.show_forgot_password = False
    st.session_state.reset_completed = False
    st.session_state.reset_success = None
    st.session_state.reset_error = None
    st.session_state.reset_token = None
    st.session_state.reset_email = None
    _clear_reset_query_token()
    st.rerun()


def show_reset_password_page():
    """Display the password reset page"""
    _apply_signed_out_auth_chrome()
    st.title("Reset Password")
    
    # Initialize reset state if not exists
    if 'reset_token' not in st.session_state:
        st.session_state.reset_token = None
    if 'reset_email' not in st.session_state:
        st.session_state.reset_email = None
    if 'reset_error' not in st.session_state:
        st.session_state.reset_error = None
    if 'reset_success' not in st.session_state:
        st.session_state.reset_success = None
    if 'reset_completed' not in st.session_state:
        st.session_state.reset_completed = False
    
    # A different link is a new attempt. The token we just consumed is not:
    # it is still in the URL on the post-submit rerun, and adopting it again
    # would clear the success state and validate a token that was just deleted.
    token_param = _query_reset_token()
    if token_param and token_param != st.session_state.get('reset_token'):
        st.session_state.reset_token = token_param
        st.session_state.reset_email = None  # Reset email to force reload from token
        st.session_state.reset_error = None
        st.session_state.reset_success = None
        st.session_state.reset_completed = False
        st.rerun()  # Rerun to ensure state is updated
    
    # Center the form
    col1, col2, col3 = st.columns([1, 2, 1])
    
    with col2:
        # Show back to login link
        if st.button(f"← {UI_TEXTS['back_to_login']}"):
            _abandon_reset_page()

        # The reset already deleted the token. Painting this screen must not
        # validate that token again: the check fails and draws the expired-token
        # error under the success message, and it must not show the form.
        if st.session_state.get("reset_completed"):
            _clear_reset_query_token()
            if st.session_state.get("reset_success"):
                st.success(st.session_state.reset_success)
            return
        
        # Display error message if exists
        if st.session_state.reset_error:
            st.error(st.session_state.reset_error)
            
        # Display success message if exists
        if st.session_state.reset_success:
            st.success(st.session_state.reset_success)
        
        # Get token from URL parameters first (if coming from email link)
        token_param = _query_reset_token()
            
        # Use token from URL if available, otherwise use session token
        token = token_param or st.session_state.get('reset_token')
        
        if token:
            # Store token in session state
            st.session_state.reset_token = token
            
            # Get email from session state or database
            email = st.session_state.get('reset_email')
            
            # If email is not in session state, try to get it from the token
            if not email:
                try:
                    valid, found_email = au.validate_password_reset_token(token)
                    if valid:
                        email = found_email
                        st.session_state.reset_email = email
                    else:
                        error_msg = _ui_text("reset_token_invalid", _RESET_TOKEN_INVALID)
                        st.error(error_msg)
                        return
                except Exception as e:
                    fu.show_user_error("Error verifying token", e)
                    return
            
            # Show the reset password form with the email
            st.write(f"Please enter a new password for: **{email}**")
            
            with st.form("reset_password_form"):
                new_password = st.text_input("New Password", 
                                          type="password", 
                                          key="new_password",
                                          help="Enter a strong password with at least 8 characters")
                
                confirm_password = st.text_input("Confirm New Password", 
                                              type="password", 
                                              key="confirm_password",
                                              help="Please re-enter your new password")
                
                reset_button = st.form_submit_button("Reset Password", 
                                                  type="primary",
                                                  width="stretch")
                
                if reset_button:
                    # Validate input
                    if not new_password or not confirm_password:
                        st.session_state.reset_error = "Please enter and confirm your new password"
                        st.rerun()
                    elif new_password != confirm_password:
                        st.session_state.reset_error = "Passwords do not match"
                        st.rerun()
                    elif len(new_password) < 8:
                        st.session_state.reset_error = "Password must be at least 8 characters long"
                        st.rerun()
                    else:
                        try:
                            valid, token_email = au.validate_password_reset_token(token)
                            if valid and token_email == email:
                                with dbm.get_db_connection() as conn:
                                    cursor = conn.cursor()
                                    # Update password (hash includes the current iteration count)
                                    password_hash, salt = au.hash_password(new_password)
                                    cursor.execute("""
                                        UPDATE users 
                                        SET password_hash = %s, salt = %s, updated_at = CURRENT_TIMESTAMP
                                        WHERE email = %s
                                    """, (password_hash, salt, email))
                                    conn.commit()
                                au.delete_password_reset_token(token)

                                st.session_state.pop('new_password', None)
                                st.session_state.pop('confirm_password', None)
                                st.session_state.reset_success = _ui_text(
                                    "reset_password_success", _RESET_PASSWORD_SUCCESS)
                                st.session_state.reset_error = None
                                # Keep reset_token. The link is still in the URL on
                                # the rerun; clearing it here makes that same token
                                # look like a new attempt.
                                st.session_state.reset_completed = True
                                st.session_state.reset_email = None
                                _clear_reset_query_token()
                                st.rerun()
                            else:
                                st.session_state.reset_error = _ui_text(
                                    "reset_token_invalid", _RESET_TOKEN_INVALID)
                                st.session_state.reset_token = None
                                st.session_state.reset_email = None
                                st.rerun()
                        except Exception as e:
                            st.session_state.reset_error = "Error resetting password"
                            logging.getLogger('ftpe').error("Error resetting password", exc_info=e)
                            st.rerun()
        # If no token, show email input form
        else:
            with st.form("request_reset_form"):
                email = st.text_input("Email Address", key="reset_email")
                request_button = st.form_submit_button("Send Reset Link")
                
                if request_button:
                    st.session_state.reset_error = None

                    if not email or not str(email).strip():
                        st.session_state.reset_error = "Please enter your email address"
                    else:
                        _send_reset_if_registered(str(email).strip())
                        st.session_state.reset_success = UI_TEXTS.get(
                            "reset_request_message", au.RESET_REQUEST_MESSAGE)
                        st.session_state.reset_error = None
                        st.rerun()
    
def reset_password_page():
    """
    Display the reset password page on which users can reset 
    their password.
    """
    global UI_TEXTS
    
    # Initialize form state if not exists
    if 'reset_form_submitted' not in st.session_state:
        st.session_state.reset_form_submitted = False
    
    with st.form("reset_password_form"):
        st.subheader(f"{UI_TEXTS['reset']} {UI_TEXTS['password']} {UI_TEXTS['page']}")
        email = st.session_state.user_email
        st.markdown(f"{UI_TEXTS['email']}: {email}")
        new_password = st.text_input(
            f"{UI_TEXTS['password']}", 
            type="password", 
            key="reset_new_password",
            help=f"{UI_TEXTS['enter']} {UI_TEXTS['password']}")
        
        confirm_password = st.text_input(
            f"{UI_TEXTS['confirm']} {UI_TEXTS['password']}", 
            type="password", 
            key="confirm_new_password",
            help=f"{UI_TEXTS['confirm']} {UI_TEXTS['password']}")
        
        submit_button = st.form_submit_button(f"{UI_TEXTS['submit']}", type="primary")
        
        if submit_button:
            st.session_state.reset_form_submitted = True
    
    # Handle form submission outside the form context
    if st.session_state.reset_form_submitted:
        error_messages = []
        
        # Validate inputs
        if not new_password:
            error_messages.append(f"❌ {fu.get_function_name()}: {UI_TEXTS['password']} {UI_TEXTS['field']} {UI_TEXTS['required']}")
        if len(new_password) < 8:
            error_messages.append(f"❌ {fu.get_function_name()}: {UI_TEXTS['password']} {UI_TEXTS['field']} {UI_TEXTS['at_least_eight_characters']}")
        if new_password != confirm_password:
            error_messages.append(f"❌ {fu.get_function_name()}: {UI_TEXTS['password_error']}")
        
        # If no validation errors, try to reset password
        if not error_messages:
            try:
                # Use reset_password function instead of create_user
                success = au.reset_password(email, new_password)
                if success:
                    st.success(f"✅ {UI_TEXTS['password']} {UI_TEXTS['reset']} {UI_TEXTS['successfully']}")
                    st.info(f"ℹ️ {UI_TEXTS['login_with_new_password']}")
                    
                    # Reset form state
                    st.session_state.reset_form_submitted = False
                    
                    # Show back to login button 
                    # Todo: not working
                    # if st.button(f"← {UI_TEXTS['back_to_login']}"):
                    #     # Clear all session states
                    #     cu.clear_all_session_states()
                    #     show_login_page()
                    # Show refresh button as an alternative
                    if st.button(f"{UI_TEXTS['refresh']}"):
                        st.rerun()
                    
                    # Prevent form from showing again
                    st.stop()
                else:
                    error_messages.append(f"❌ {fu.get_function_name()}: {UI_TEXTS['password_reset_failed']}")
            except Exception as e:
                error_messages.append(f"❌ {fu.get_function_name()}: {UI_TEXTS['password_reset_failed']}")
                logging.getLogger("ftpe").error("Password reset failed", exc_info=e)
        
        # Display all error messages if any
        for error in error_messages:
            st.error(error)

def show_login_page():
    """Display the login page"""
    global UI_TEXTS

    # The file list under pages/ is not a public menu.
    nav.hide_default_navigation()

    # Clear any existing content
    st.empty()
    
    # Initialize forgot password message in session state if not exists
    if 'show_forgot_password' not in st.session_state:
        st.session_state.show_forgot_password = False
    
    # Check for password reset token in URL
    token = st.query_params.get("token")
    if token and not st.session_state.show_forgot_password:
        if isinstance(token, list):
            token = token[0] if token else None
        if token:
            st.session_state.show_forgot_password = True
            st.session_state.reset_token = token
            st.rerun()

    # The article editor links here. Same reset form as Forgot password.
    if (
        not _query_reset_token()
        and forgot_password_requested(st.query_params.get("forgot"))
        and not st.session_state.show_forgot_password
    ):
        st.session_state.show_forgot_password = True
        st.rerun()
    
    # Forgot Password page
    if st.session_state.show_forgot_password:
        show_reset_password_page()
        return  # Important: Don't show login form if showing reset password
    
    # One h1 on the signed-out login screen. Layout stays the app name, then
    # the centered Admin Login block.
    _apply_signed_out_auth_chrome()
    st.title(_login_heading())
    
    # Center the login form
    col1, col2, col3 = st.columns([1, 2, 1])
    
    with col2:
        with st.container():
            st.markdown(f"<h2 style='text-align: center;'>{UI_TEXTS['admin']} {UI_TEXTS['login']}</h2>", unsafe_allow_html=True)

            # Email, password, Login, and Forgot Password share one form so
            # Enter submits Login, the first submit button. Forgot Password
            # still works with empty fields. Data-editing forms keep
            # enter_to_submit=False; this login form does not.
            with st.form("login_form", border=False, enter_to_submit=True):
                email = _login_email_input(f"{UI_TEXTS['email']}")
                password = _login_password_input(f"{UI_TEXTS['password']}")
                col1, col2 = st.columns([2, 1])
                with col1:
                    # First submit button: Enter logs in and does not open reset.
                    login_clicked = st.form_submit_button(
                        f"{UI_TEXTS['login']}", type="primary"
                    )
                with col2:
                    forgot_clicked = st.form_submit_button(
                        f"{UI_TEXTS['forgot']} {UI_TEXTS['password']}?",
                        type="secondary",
                        icon="🔑",
                    )

            # Forgot Password does not need filled fields. Check it before login.
            if forgot_clicked:
                st.session_state.show_forgot_password = True
                st.rerun()
            
            # Handle login. One submit is one attempt, after all three roles fail.
            if login_clicked:
                if not email or not password:
                    st.error(f"{fu.get_function_name()} {UI_TEXTS['field']} {UI_TEXTS['required']}")
                elif not au.login_allowed(email):
                    st.error(UI_TEXTS.get("too_many_attempts", "Too many attempts. Try again later."))
                elif au.verify_padmin(email, password):
                    au.clear_auth_attempts(email, "login")
                    st.session_state.authenticated = True
                    st.session_state.user_email = email
                    st.session_state.user_state = dbm.User_State['p_admin']
                    st.session_state.login_error = None
                    fu.log_activity(email, 'login', portal_url())
                    st.rerun()
                elif au.verify_fadmin(email, password):
                    au.clear_auth_attempts(email, "login")
                    st.session_state.authenticated = True
                    st.session_state.user_email = email
                    st.session_state.user_state = dbm.User_State['f_admin']
                    st.session_state.login_error = None
                    fu.log_activity(email, 'login', portal_url())
                    st.rerun()
                elif au.verify_fmember(email, password):
                    au.clear_auth_attempts(email, "login")
                    st.session_state.authenticated = True
                    st.session_state.user_email = email
                    st.session_state.user_state = dbm.User_State['f_member']
                    st.session_state.login_error = None
                    fu.log_activity(email, 'login', portal_url())
                    st.rerun()
                else:
                    au.record_auth_attempt(email, "login")
                    st.error(f"{fu.get_function_name()} {UI_TEXTS['email']} or {UI_TEXTS['password']} {UI_TEXTS['not_found']}")

            # Below the form and any login error, still in the form column.
            _show_login_intro()

def show_fmember_sidebar():
    """Display the family member sidebar with personal navigation options."""
    nav.render_sidebar()

def show_fadmin_sidebar():
    """Display the family admin sidebar with limited family admin navigation options."""
    global UI_TEXTS
    nav.render_sidebar()
    with st.sidebar:
        # Display current family admin users
        st.sidebar.subheader(f"{UI_TEXTS['current']} {UI_TEXTS['family']} {UI_TEXTS['admin']} {UI_TEXTS['user']}")
        try:
            admins = dbm.get_users(role=dbm.User_State['f_admin'])
            if admins:
                admin_list = [
                        {
                            "Email": admin['email'],
                            "Created": fu.format_timestamp(admin['created_at']),
                            "Last Updated": fu.format_timestamp(admin['updated_at'])
                        }
                        for admin in admins
                ]
                # Convert to DataFrame to handle index properly
                df = pd.DataFrame(admin_list)
                st.dataframe(
                    df,
                    width="content",
                    hide_index=True  # Explicitly hide the index
                )  
            else:
                st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['admin']} {UI_TEXTS['user']} {UI_TEXTS['not_found']}")
            
        except DatabaseError as e:
            fu.show_user_error(f"❌ {fu.get_function_name()}: {UI_TEXTS['db_error']}", e)
        st.divider()

        # Display current family subscribers
        st.sidebar.subheader(f"{UI_TEXTS['current']} {UI_TEXTS['family']} {UI_TEXTS['subscriber']}")
        try:
            subscribers = dbm.get_subscribers()
            if subscribers:
                sub_list = [
                        {
                            "Email": sub['email'],
                            "Created": fu.format_timestamp(sub['created_at']),
                            "Last Updated": fu.format_timestamp(sub['updated_at'])
                        }
                        for sub in subscribers
                ]
                 # Convert to DataFrame to handle index properly
                df = pd.DataFrame(sub_list)
                st.dataframe(
                    df,
                    width="content",
                    hide_index=True  # Explicitly hide the index
                )
            else:
                st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['subscriber']} {UI_TEXTS['not_found']}")
                
        except DatabaseError as e:
            fu.show_user_error(f"❌ {fu.get_function_name()}: {UI_TEXTS['db_error']}", e)
       
def show_padmin_sidebar():
    """Display the platform admin sidebar"""
    global UI_TEXTS
    nav.render_sidebar()
    with st.sidebar:
        # Display current platform admin info
        st.sidebar.subheader(f"{UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']} {UI_TEXTS['management']}")
        with st.expander(f"{UI_TEXTS['create']} {UI_TEXTS['or']} {UI_TEXTS['update']} {UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']}", expanded=False):
            with st.form("admin_user_form"):
                st.subheader(f"{UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']}")
                email = st.text_input("Email", key="padmin_email", 
                                   help="Enter the email address for the admin user")
                new_password = st.text_input("Password", type="password", key="new_password",
                                          help="Enter a password (at least 8 characters)")
                confirm_password = st.text_input("Confirm Password", type="password", 
                                               key="confirm_password")
                
                if st.form_submit_button(f"{UI_TEXTS['save']} {UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']}"):
                    if not email or not eu.validate_email(email):
                        st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['email']} {UI_TEXTS['not_found']}: {email}")
                    elif not new_password:
                        st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['password']} {UI_TEXTS['not_found']}")
                    elif new_password != confirm_password:
                        st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['password_error']}")
                    elif len(new_password) < 8:
                        st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['password']} {UI_TEXTS['at_least_eight_characters']}")
                    else:
                        user_id = au.create_user(
                            email, new_password, 
                            role=dbm.User_State['p_admin'])
                        if user_id:
                            st.success(f"✅ {UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']} {UI_TEXTS['created']} {UI_TEXTS['successfully']}")
                        else:
                            st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']} {UI_TEXTS['created']} {UI_TEXTS['failed']}")

        # Display current platform admin users
        st.sidebar.subheader(f"{UI_TEXTS['current']} {UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['user']}")
        try:
            admins = dbm.get_users(role=dbm.User_State['p_admin'])
                
            if admins:
                admin_data = [
                    {
                        "Email": admin['email'],
                        "Created": fu.format_timestamp(admin['created_at']),
                        "Last Updated": fu.format_timestamp(admin['updated_at'])
                    }
                    for admin in admins
                ]
                
                # Convert to DataFrame to handle index properly
                df = pd.DataFrame(admin_data)
                st.dataframe(
                    df,
                    width="content",
                    hide_index=True  # Explicitly hide the index
                )
            else:
                st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['admin']} {UI_TEXTS['user']} {UI_TEXTS['not_found']}")
            
        except DatabaseError as e:
            fu.show_user_error(f"❌ {fu.get_function_name()}: {UI_TEXTS['db_error']}", e)

def show_fmember_content():
    """Display the family member content area"""
    global UI_TEXTS
    family_id = st.session_state.app_context.get('family_id')
    st.header(f"{UI_TEXTS['family']} ({UI_TEXTS['id']}: {family_id}) {UI_TEXTS['member']} {UI_TEXTS['home']}")
    
    show_front_end()
    
    # Search Family Members
    search_members_page()
    
    # Reset Password Management
    reset_password_page()

def search_members_page() -> None:
    """
    Display the member search page with filters and results.
    """
    global UI_TEXTS
    
    # Initialize session state and UI_TEXTS
    if 'app_context' not in st.session_state:
        cu.init_session_state()
    
    UI_TEXTS = fu.session_texts()

    if 'search_filters' not in st.session_state:
        st.session_state.search_filters = None
    if 'search_page' not in st.session_state:
        st.session_state.search_page = 0

    # Family picker sits outside the form so the heading can follow the choice.
    heading_family = None
    if st.session_state.user_state == dbm.User_State['p_admin']:
        picked = family_picker.render_family_select(
            f"{UI_TEXTS['family']}",
            key="search_member_family_id",
            texts=UI_TEXTS,
            role=st.session_state.user_state,
            own_family_id=(st.session_state.get("app_context") or {}).get("family_id"),
            include_all=True,
            default_id=0,
        )
        family_id = 0 if picked is None else picked
    else:
        family_id = int(st.session_state.app_context.get('family_id') or 0)
    if family_id and family_id > 0:
        heading_family = dbm.get_family(family_id) or {"id": family_id, "name": ""}

    st.subheader(family_picker.member_search_heading(UI_TEXTS, heading_family))

    # Search form. Results render outside the form so paging survives the next rerun.
    with st.form("search_form"):

        alive = st.radio(
            f"{UI_TEXTS['search']} {UI_TEXTS['members']}",
            [UI_TEXTS['all'], UI_TEXTS['alive']],
            index=0,
            key="alive",
            horizontal=True,
            help=f"{UI_TEXTS['search']} {UI_TEXTS['members']}"
        )
        row1_col1, row1_col2, row1_col3 = st.columns(3)
        row2_col1, row2_col2, row2_col3 = st.columns(3)
        row3_col1, row3_col2, row3_col3 = st.columns(3)

        with row2_col1:
            name = st.text_input(UI_TEXTS['name'], "")
        with row1_col2:
            born = st.text_input(
                UI_TEXTS['born'],
                "",
                placeholder=UI_TEXTS.get("date_placeholder", "in YYYY-MM-DD format")
            )
        with row1_col3:
            gen_order = st.number_input(
                UI_TEXTS['gen_order'],
                min_value=0,
                step=1,
                value=0
            )
        with row3_col1:
            alias = st.text_input(UI_TEXTS['alias'], "")
        with row2_col2:
            died = st.text_input(
                UI_TEXTS['died'],
                "",
                placeholder=UI_TEXTS.get("date_placeholder", "in YYYY-MM-DD format")
            )
        with row2_col3:
            if st.session_state.user_state == dbm.User_State['p_admin']:
                if heading_family:
                    st.write(family_picker.family_label(heading_family, UI_TEXTS))
                else:
                    st.write(family_picker.all_families_label(UI_TEXTS))
            else:
                st.write(f"{UI_TEXTS['family']} {UI_TEXTS['id']}:")
                st.write(family_id)

        with row1_col1:
            member_id = st.number_input(
                f"{UI_TEXTS['member']} {UI_TEXTS['id']}",
                min_value=0,
                step=1,
                value=0
            )
        with row3_col2:
            email = st.text_input(UI_TEXTS['email'], "")
        with row3_col3:
            sex = st.selectbox(
                UI_TEXTS['sex'],
                ["", UI_TEXTS['sex_male'], UI_TEXTS['sex_female'], UI_TEXTS['sex_other']],
                format_func=lambda value: (
                    UI_TEXTS.get("all", "All") if value == "" else value
                ),
                placeholder=UI_TEXTS.get("choose_an_option", "Choose an option"),
            )

        submitted = st.form_submit_button(f"{UI_TEXTS['search']}", type="primary")

    if submitted:
        st.session_state.search_filters = {
            "name": name or "",
            "alias": alias or "",
            "family_id": family_id if family_id and family_id > 0 else 0,
            "gen_order": gen_order if gen_order and gen_order > 0 else 0,
            "born": born or "",
            "died": died or "",
            "id": member_id if member_id and member_id > 0 else 0,
            "email": email or "",
            "sex": {UI_TEXTS['sex_male']: "M", UI_TEXTS['sex_female']: "F", UI_TEXTS['sex_other']: "O"}.get(sex, "") if sex else "",
            "alive": alive == UI_TEXTS['alive'],
        }
        st.session_state.search_page = 0

    filters = st.session_state.search_filters
    if not filters:
        return

    page_size = int(st.session_state.app_context.get("items_per_page") or cu.ITEMS_PER_PAGE)
    page = int(st.session_state.search_page or 0)
    with st.spinner(f"{UI_TEXTS['search']} {UI_TEXTS['in_progress']} ..."):
        results = dbm.search_members(
            limit=page_size,
            offset=page * page_size,
            **filters,
        )

    if results:
        st.subheader(f"{UI_TEXTS['search']} {UI_TEXTS['results']}")
        for row in results:
            row["born"] = dbm.format_stored_date(row.get("born"), row.get("born_date_precision"))
            row["death_date"] = (
                dbm.format_stored_date(row.get("death_date"), row.get("death_date_precision"))
                if row.get("is_deceased")
                else ""
            )
        df = pd.DataFrame(results)
        all_fields = dbm.get_table_columns(dbm.db_tables['members'])
        for field in all_fields:
            if field not in df.columns:
                df[field] = None
        date_columns = ['created_at', 'updated_at']
        for col in date_columns:
            if col in df.columns and not df[col].empty:
                df[col] = df[col].astype(str)
        if "url" in df.columns:
            df["url"] = df["url"].map(display_url)
        display_df = family_picker.member_search_display_frame(df[all_fields], UI_TEXTS)
        column_config = family_picker.display_column_config(all_fields, UI_TEXTS)
        if "url" in column_config:
            column_config["url"] = st.column_config.LinkColumn(
                family_picker.column_display_label("url", UI_TEXTS)
            )
        st.dataframe(
            display_df,
            column_config=column_config,
            hide_index=True,
            width="stretch",
            column_order=all_fields
        )
        st.markdown(
            f"### {UI_TEXTS['page']} {page + 1} — {UI_TEXTS['search']} {UI_TEXTS['count']}: {len(df)}"
        )
        prev_col, next_col = st.columns(2)
        if page > 0 and prev_col.button(UI_TEXTS['back'], key="search_prev"):
            st.session_state.search_page = page - 1
            st.rerun()
        if len(results) == page_size and next_col.button(UI_TEXTS['next'], key="search_next"):
            st.session_state.search_page = page + 1
            st.rerun()
    else:
        st.warning(f"⚠️ {UI_TEXTS['no_results_found_for']} {UI_TEXTS['member']}")
        if page > 0 and st.button(UI_TEXTS['back'], key="search_prev_empty"):
            st.session_state.search_page = page - 1
            st.rerun()

def _account_error_text(reason, email):
    """English messages already shown on the family admin home page."""
    messages = {
        "invalid_email": "Please enter a valid email address",
        "password_required": "Please enter a password",
        "password_mismatch": "Passwords do not match",
        "password_too_short": "Password must be at least 8 characters long",
        "ambiguous": f"Multiple users found with the same email {email}",
    }
    return messages.get(reason)


def _show_account_errors(result, not_member_message):
    """Show each membership or password problem. No password text for subscribe."""
    for reason in result.get("reasons") or []:
        if reason == "not_member":
            st.error(f"❌ {not_member_message}")
            continue
        text = _account_error_text(reason, result.get("email") or "")
        if text:
            st.error(f"❌ {text}")
        elif result.get("message"):
            st.error(f"❌ {result['message']}")
        else:
            st.error(f"❌ {fu.get_function_name()}: {reason}")


def show_fadmin_content() -> None:
    """Display the family admin content area"""
    global UI_TEXTS
    family_id = st.session_state.app_context.get('family_id')
    st.header(f"{UI_TEXTS['family']} ({UI_TEXTS['id']}: {family_id}) {UI_TEXTS['admin']} {UI_TEXTS['home']}")
    
    show_front_end()
    
    # Search Family Members
    search_members_page()
    
    # Family Subscription Management
    with st.container(border=True):
        st.subheader(f"{UI_TEXTS['family']} ({UI_TEXTS['id']}: {family_id}) {UI_TEXTS['subscription']} {UI_TEXTS['management']}")

        col21, col22 = st.columns(2)
        with col21:
            # Shared by subscription and family-admin creation. Password is not.
            email = st.text_input(UI_TEXTS['email'], key="family_admin_email", 
                help="Enter the email address for the family admin/subscriber")
        with col22:
            # Language selection
            lang_list = fu.get_languages()
            if not lang_list:
                lang_list = [
                    "US", "繁中", "简中", "日本語", "한국어",
                    "Danish", "German", "French",
                    "Lithuanian", "Polish", "Spanish",
                ]
            
            current_lang = st.session_state.app_context.get('language')
            lang_index = fu.language_index(lang_list, current_lang)
            
            l10n = st.selectbox(
                f"{UI_TEXTS['select']} {UI_TEXTS['subscription']} {UI_TEXTS['language']}",
                lang_list,
                index=lang_index,
                key="l10n_select"
            )
    
        # Create two separate forms for the buttons
        col1, col2 = st.columns(2)
    
        # Display success message if it exists in session state
        if 'success_message' in st.session_state and st.session_state.success_message:
            st.success(st.session_state.success_message)
            # Clear the message after displaying it
            del st.session_state.success_message
            
        # Form for Family Admin. Password lives only in this form.
        with col2:
            with st.form("admin_form"):
                st.markdown(f"### {UI_TEXTS['create']} {UI_TEXTS['family']} {UI_TEXTS['admin']}")
                new_password = st.text_input(
                    UI_TEXTS['password'],
                    type="password",
                    key="family_admin_password",
                    help=f"{UI_TEXTS['enter']} {UI_TEXTS['password']} ({UI_TEXTS['at_least_eight_characters']})",
                )
                confirm_password = st.text_input(
                    UI_TEXTS['password_confirmed'],
                    type="password",
                    key="family_admin_confirm_password",
                )
                # Create the CSS and HTML with the admin question
                admin_question = UI_TEXTS['only_family_admin?']
                css_html = f"""
                <style>
                @keyframes blink {{
                    0% {{ opacity: 1; }}
                    50% {{ opacity: 0.2; }}
                    100% {{ opacity: 1; }}
                }}
                .blink {{
                    animation: blink 1.5s infinite;
                }}
                </style>
                <h4 class="blink">{admin_question}</h4>
                """
                st.markdown(css_html, unsafe_allow_html=True)
                st.markdown(f"{UI_TEXTS['create_backup_family_admin']}")
                
                # Store form state
                form_submitted = st.form_submit_button(
                    f"{UI_TEXTS['create']} {UI_TEXTS['family']} {UI_TEXTS['admin']}",
                    type="primary")
                
                if form_submitted:
                    result = fa.create_family_admin_account(
                        email, new_password, confirm_password, family_id, lang=l10n)
                    if result["ok"]:
                        st.session_state.success_message = (
                            f"✅ {UI_TEXTS['family']} {UI_TEXTS['admin']} & "
                            f"{UI_TEXTS['subscriber']} {UI_TEXTS['created']} {UI_TEXTS['successfully']}"
                        )
                        st.rerun()
                    elif result["reason"] == "not_member":
                        st.error(
                            f"❌ {fu.get_function_name()}: {UI_TEXTS['first']}, "
                            f"{UI_TEXTS['To become a family admin, you must join this family as member first']}"
                        )
                    elif result["reason"] == "failed":
                        detail = result.get("message") or (
                            f"{UI_TEXTS['family']} {UI_TEXTS['admin']} "
                            f"{UI_TEXTS['created']} {UI_TEXTS['failed']}"
                        )
                        st.error(f"❌ {detail}")
                    else:
                        _show_account_errors(
                            result,
                            f"{fu.get_function_name()}: {UI_TEXTS['first']}, "
                            f"{UI_TEXTS['To become a family admin, you must join this family as member first']}",
                        )
    
        # Form for Family Subscriber. Membership and email only; no password.
        with col1:
            with st.form("subscriber_form"):
                st.markdown(f"### {UI_TEXTS['family']} {UI_TEXTS['member']} {UI_TEXTS['subscription']}")
                action = st.radio(f"{UI_TEXTS['select']}", 
                        [UI_TEXTS['subscribe'], UI_TEXTS['unsubscribe']])
                
                # Store form state
                form_submitted = st.form_submit_button(f"{UI_TEXTS['submit']}", type="primary")
                
                if form_submitted:
                    if action == UI_TEXTS['unsubscribe']:
                        normalized = dbm.normalize_subscriber_email(email)
                        if not normalized or not eu.validate_email(normalized):
                            st.error("❌ Please enter a valid email address")
                        elif dbm.remove_subscriber(email):
                            st.session_state.success_message = f"✅ Family member {email} unsubscribed successfully"
                            st.rerun()
                        else:
                            st.error(f"❌ Failed to unsubscribe {email}")
                    else:
                        result = fa.subscribe_family_member(email, family_id, lang=l10n)
                        if result["ok"]:
                            st.session_state.success_message = f"✅ Family member {email} subscribed successfully"
                            st.rerun()
                        elif result["reason"] == "not_member":
                            st.error(
                                f"❌ {fu.get_function_name()}: {UI_TEXTS['first']}, "
                                f"{UI_TEXTS['join_family_as']} {UI_TEXTS['subscriber']}"
                            )
                        elif result["reason"] == "failed":
                            detail = result.get("message") or (
                                f"{UI_TEXTS['family']} {UI_TEXTS['member']} "
                                f"{UI_TEXTS['created']} {UI_TEXTS['failed']}"
                            )
                            st.error(f"❌ {detail}")
                        else:
                            _show_account_errors(
                                result,
                                f"{fu.get_function_name()}: {UI_TEXTS['first']}, "
                                f"{UI_TEXTS['join_family_as']} {UI_TEXTS['subscriber']}",
                            )
    
    available_tables =  [os.getenv("TBL_MEMBERS", "members"),
                 os.getenv("TBL_RELATIONS", "relations"),
                 os.getenv("TBL_MIRRORS", "mirrors")]
    show_back_end(available_tables)
    
    # Reset Password Management
    reset_password_page()
    
# Helper function to get full file path with extension
def get_file_path():
    """Generate full file path with correct extension 
    based on selected file type.
    
    Returns:
        str: Full file path with extension or None if 
        file name or file type is not configured 
    """
    context = st.session_state.get('app_context', {})
    if not context.get('fss', {}).get('file_name') or not context.get('fss', {}).get('file_type'):
        return None 
        
    extension = context.get('fss', {}).get('file_type', '').lower()
    dir_path = context.get('fss', {}).get('dir_path', '')
    file_name = context.get('fss', {}).get('file_name', '')
    
    return f"{os.path.join(dir_path, file_name)}.{extension}"
    
# Helper function to handle export operations
def handle_export(export_func, file_path, table):
    """Handle export operations with proper error handling and user feedback."""
    try:        
        st.info(f"Exporting '{table}' table to {file_path}")
                
        results = export_func(file_path, table)
        if results.get('success'):
            st.success(f"✅ Successfully exported '{table}' table to {file_path}")
        else:
            st.error(f"❌ Failed to export '{table}' table: {results.get('message')}")
                
    except Exception as e:
        fu.show_user_error("❌ An error occurred", e)
    
# Helper function to handle import operations
def handle_import(import_func, file_path, table):
    """Handle import operations with proper error handling and user feedback."""
    try:
        if not file_path or not os.path.exists(file_path):
            st.warning(f"⚠️ File not found: {file_path or 'No file specified'}")
            return
            
        st.info(f"Importing {file_path} to '{table}' table")       
        result = import_func(file_path, table)
        st.info(f"Import {file_path} to {table} completed. ")
        if result['success']:
            st.success(f"✅ Successfully imported {result['imported']} records to '{table}' table")
        else:
            for error in result.get('errors', []):
                st.error(f"❌ {error}")
            st.info(f"Imported: {result['imported']}, Skipped: {result['skipped']}")
            
    except Exception as e:
        fu.show_user_error("❌ An error occurred during import", e)

def show_front_end():
    global UI_TEXTS
    
    # Create form with a unique key
    with st.form(key="front_end_form"):
        st.subheader(f"{UI_TEXTS['front_end']} {UI_TEXTS['settings']}")
        col1, col2 = st.columns(2)
        
        with col1:
            # Get current settings
            timezone_choices = ["UTC", "America/Los_Angeles", "Asia/Taipei"]
            current_timezone = st.session_state.app_context.get('timezone', cu.DEFAULT_TIMEZONE)
            
            # Timezone selection
            timezone = st.selectbox(
                f"{UI_TEXTS['timezone']}",
                timezone_choices,
                index=timezone_choices.index(current_timezone)
                if current_timezone in timezone_choices else timezone_choices.index(cu.DEFAULT_TIMEZONE),
                key="timezone_select"
            )
            
            # Default email
            default_email = st.text_input(
                f"{UI_TEXTS['family']} {UI_TEXTS['admin']} {UI_TEXTS['email']}", 
                value=st.session_state.app_context.get('email_user', ''),
                key="default_email"
            )
            email_subscription = st.checkbox(
                f"{UI_TEXTS['email']} {UI_TEXTS['subscription']}", 
                value=st.session_state.app_context.get('email_subscription', True),
                key="email_subscription"
            )
            submitted = st.form_submit_button(f"{UI_TEXTS['save']} {UI_TEXTS['settings']}", type="primary")
            
        with col2:
            # Language selection
            lang_list = fu.get_languages()
            if not lang_list:
                lang_list = [
                    "US", "繁中", "简中", "日本語", "한국어",
                    "Danish", "German", "French",
                    "Lithuanian", "Polish", "Spanish",
                ]
                
            current_lang = st.session_state.app_context.get('language')
            lang_index = fu.language_index(lang_list, current_lang)
                
            language = st.selectbox(
                f"{UI_TEXTS['language']}",
                lang_list,
                index=lang_index,
                key="language_select"
            )
            
            admin_email = st.text_input(
                f"{UI_TEXTS['platform']} {UI_TEXTS['admin']} {UI_TEXTS['email']}", 
                value=st.session_state.app_context.get('email_admin', ''),
                key="platform_admin_email"
            )
        
            dark_mode = st.checkbox(
                f"{UI_TEXTS['dark_mode']}", 
                value=st.session_state.app_context.get('dark_mode', True),
                key="dark_mode"
            )
        
            refresh = st.form_submit_button(f"{UI_TEXTS['refresh']}", type="secondary")
        
    # Handle form submission
    if refresh:
        st.rerun()
    if submitted:
        # Update settings in session state
        st.session_state.app_context.update({
            'timezone': timezone,
            'email_user': default_email,
            'language': language,
            'email_admin': admin_email,
            'email_subscription': email_subscription,
            'dark_mode': dark_mode
        })
        
        # Update context
        cu.update_context(st.session_state.app_context)
        UI_TEXTS = fu.texts_for(st.session_state.ui_context, language)
        cu.apply_ui_preferences()

        st.success(f"{UI_TEXTS['settings']} {UI_TEXTS['updated']} {UI_TEXTS['successfully']}")

def show_back_end(available_tables):
    global UI_TEXTS
    
    # Ensure fss settings exist in the context
    if 'fss' not in st.session_state.app_context:
        st.session_state.app_context['fss'] = {}
    
    # Set default values if they don't exist
    if 'dir_path' not in st.session_state.app_context['fss']:
        st.session_state.app_context['fss']['dir_path'] = './data'
    if 'file_name' not in st.session_state.app_context['fss']:
        st.session_state.app_context['fss']['file_name'] = 'backup'
    if 'file_type' not in st.session_state.app_context['fss']:
        st.session_state.app_context['fss']['file_type'] = 'CSV'
    if 'db_tables' not in st.session_state.app_context['fss']:
        st.session_state.app_context['fss']['db_tables'] = available_tables
    if 'db_table' not in st.session_state.app_context['fss']:
        # Default to 'members' table if available, otherwise use the first table in the list
        st.session_state.app_context['fss']['db_table'] = available_tables[0] if available_tables else ''
    
    # File system settings section
    if available_tables:
        with st.form("Back-end Form"):
            st.subheader(f"{UI_TEXTS['back_end']} {UI_TEXTS['DB']} {UI_TEXTS['backup']} {UI_TEXTS['settings']}")

            # Directory path input
            dir_path = st.text_input(
                f"{UI_TEXTS['dir_path']}",
                value=st.session_state.app_context['fss'].get('dir_path', ''),
                help="Enter the directory path where files will be saved/loaded"
            )
   
            col11, col12, col13 = st.columns([2, 1, 1])
            with col11:
                # DB table selection
                current_table = st.session_state.app_context.get('fss', {}).get('db_table', '')
            
                # Find the index of current_table, default to 0 if not found
                try:
                    table_index = available_tables.index(current_table)
                except ValueError:
                    table_index = 0
            
                db_table = st.selectbox(
                    f"{UI_TEXTS['DB']} {UI_TEXTS['table']}",
                    available_tables,
                    index=table_index,
                    help="Select the database table for import/export"
                )
            with col12:
                # File name input
                file_name = st.text_input(
                    f"{UI_TEXTS['file_name']}",
                    value=st.session_state.app_context['fss'].get('file_name', ''),
                    help="Enter the base file name (without extension)"
                )
            with col13:
                # File type selection
                file_type = st.selectbox(
                    f"{UI_TEXTS['file_type']}",
                    ["JSON", "CSV"],
                    index=0 if not st.session_state.app_context.get('fss', {}).get('file_type') else 
                        ["JSON", "CSV"].index(st.session_state.app_context.get('fss', {}).get('file_type', 'JSON')),
                    help="Select the file format for import/export"
                )
            export_label = UI_TEXTS['export']
            import_label = UI_TEXTS['import']
            choice = st.radio(f"{UI_TEXTS['select']}:", [export_label, import_label])
            if st.form_submit_button(f"{UI_TEXTS['submit']}", type="primary"):
                cu.update_context({
                    'fss': {
                        'dir_path': dir_path,
                        'file_name': file_name,
                        'file_type': file_type,
                        'db_tables': available_tables,
                        'db_table': db_table
                    }
                })
                file_path = get_file_path()
                if file_path and choice == export_label:
                    handle_export(dbm.export_to_file, file_path, db_table)
                elif file_path and choice == import_label:
                    handle_import(dbm.import_from_file, file_path, db_table)

    # Whole-database backup stays with these settings, and remains available
    # when the database has no tables so a restore is still possible.
    from db_backup_ui import show_whole_database_backup

    show_whole_database_backup()

def _padmin_count(table_key):
    """Read-only row count for one known table, or None when the read fails."""
    try:
        return dbm.get_total_records(dbm.db_tables[table_key])
    except (DatabaseError, KeyError, TypeError, ValueError):
        return None


def _nav_hint(texts):
    """Short post-login hint. The login screen keeps the sidebar collapsed."""
    language = ""
    context = st.session_state.get("app_context") or {}
    if isinstance(context, dict):
        language = str(context.get("language") or "")
    if language == "繁中":
        return "登入後請開啟側邊欄以使用導覽。"
    if language == "简中":
        return "登录后请打开侧边栏以使用导航。"
    nav_label = texts.get("navigation", "Navigation") if isinstance(texts, dict) else "Navigation"
    return f"{nav_label}: open the sidebar to reach every page."


def show_padmin_content():
    """Display a read-only overview for the platform admin."""
    global UI_TEXTS
    texts = UI_TEXTS if isinstance(UI_TEXTS, dict) else {}
    st.title(
        f"{texts.get('platform_admin', 'Platform Admin')} {texts.get('home', 'Home')}"
    )
    st.caption(_nav_hint(texts))

    metric_cols = st.columns(4)
    metrics = (
        (texts.get("family", "Family"), _padmin_count("families")),
        (texts.get("user", "User"), _padmin_count("users")),
        (texts.get("members", "Members"), _padmin_count("members")),
        (texts.get("article", "Article"), _padmin_count("articles")),
    )
    for column, (label, value) in zip(metric_cols, metrics):
        column.metric(label, "—" if value is None else value)

    st.subheader(texts.get("navigation", "Navigation"))
    link_cols = st.columns(3)
    links = (
        (
            "pages/1_usrMgmt.py",
            f"{texts.get('user', 'User')} {texts.get('management', 'Management')}",
            "👤",
        ),
        (
            "pages/2_famMgmt.py",
            f"{texts.get('family_tree', 'Family Tree')} {texts.get('management', 'Management')}",
            "🌲",
        ),
        (
            "pages/5_artMgmt.py",
            f"{texts.get('article', 'Article')} {texts.get('management', 'Management')}",
            "📰",
        ),
        (
            "pages/10_newsletter.py",
            texts.get("newsletter", "Newsletter"),
            "📰",
        ),
        (
            "pages/11_family_media.py",
            texts.get("family_media", "Family Media"),
            "🎬",
        ),
        (
            "pages/12_dbMgmt.py",
            (
                f"{texts.get('DB', 'Database')} {texts.get('management', 'Management')}"
                f" ({texts.get('danger_zone', 'Danger Zone')})"
            ),
            "⚠️",
        ),
    )
    for index, (page, label, icon) in enumerate(links):
        with link_cols[index % 3]:
            st.page_link(page, label=label, icon=icon)
    st.caption(
        texts.get("danger_zone", "Danger Zone")
        + ": schema changes, backups, and table tools are on Database Management."
    )

    # Reset Password Management
    reset_password_page()
    
# Main application
def main():
    """Main application entry point"""
    global UI_TEXTS

    dbm.init_db()

    # Initialize admin features (adds necessary columns to user table)
    if not init_admin_features():
        st.error(f"❌ {fu.get_function_name()}: {UI_TEXTS['admin_init_error']}")
        st.stop()
    
    # Check authentication
    cu.apply_ui_preferences()

    if 'authenticated' not in st.session_state or not st.session_state.get('authenticated', False):
        show_login_page()
    else:
        if st.session_state.user_state == dbm.User_State['p_admin']:
            show_padmin_sidebar()
            show_padmin_content()
        elif st.session_state.user_state == dbm.User_State['f_admin']:
            show_fadmin_sidebar()
            st.caption(_nav_hint(UI_TEXTS if isinstance(UI_TEXTS, dict) else {}))
            show_fadmin_content()
        elif st.session_state.user_state == dbm.User_State['f_member']:
            show_fmember_sidebar()
            st.caption(_nav_hint(UI_TEXTS if isinstance(UI_TEXTS, dict) else {}))
            show_fmember_content()


# Initialize session state
cu.init_session_state()
UI_TEXTS = fu.session_texts()
    
if __name__ == "__main__":
    main()