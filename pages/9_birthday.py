"""
Birthday of the Month Page
"""
import os
import context_utils as cu
import streamlit as st
import db_utils as dbm
from datetime import datetime
import funcUtils as fu
import email_utils as eu
import birthday_helpers
import birthday_news
import logging
from nav import render_sidebar, require_role

log = logging.getLogger("ftpe")


def _publish_state_key(month, year):
    return f"{int(month):02d}-{int(year)}"


def _require_birthday_access():
    """Refuse the owon birthday list to a family admin of another family."""
    role = st.session_state.get("user_state")
    family_id = cu.current_family_id()
    if birthday_news.birthday_access_allowed(role, family_id):
        return
    st.error(UI_TEXTS.get(
        "birthday_family_denied",
        "This birthday list is only available to the owon family administrators.",
    ))
    st.stop()


def birthday_of_the_month_page():
    """Display members born in a specific month."""
    global UI_TEXTS
    st.header(f"🎂 {UI_TEXTS['birthday']} {UI_TEXTS['calendar']}")
    
    # Get current month as default
    current_month = datetime.now().month
    
    # Create two columns for month selection and display
    col1, col2 = st.columns([1, 3])
    
    with col1:
        # Month selection dropdown
        months = [UI_TEXTS[f"month_{number}"] for number in range(1, 13)]
        selected_month = st.selectbox(
            f"{UI_TEXTS['select']} {UI_TEXTS['month']}", 
            options=months, 
            index=current_month-1,
            format_func=lambda x: f"{x}"
        )
        month_number = months.index(selected_month) + 1
    
    with col2:
        st.write("")
    
    if st.button(f"{UI_TEXTS['query']}", type="primary"):
        try:
            st.session_state.birthday_query = {
                "month": month_number,
                "label": selected_month,
                "members": dbm.get_members_when_born_in(
                    month_number, family_id=dbm.birthday_family_id()
                ),
                "page": 0,
            }
        except Exception as e:
            message = f"❌ {fu.get_function_name()} {UI_TEXTS['birthday']} {UI_TEXTS['list']} {UI_TEXTS['download_error']}"
            log.error(message, exc_info=e)
            st.session_state.birthday_message = message
            st.error(message)
            return

    query = st.session_state.get("birthday_query")
    if not query:
        return
    members = query.get("members") or []
    selected_label = query.get("label") or selected_month
    if not members:
        st.warning(f"⚠️ {birthday_helpers.empty_month_message(UI_TEXTS)}")
        return

    df = birthday_helpers.birthday_frame(members, UI_TEXTS)
    headers = birthday_helpers.display_headers(UI_TEXTS)

    page_size = int(st.session_state.app_context.get("items_per_page") or cu.ITEMS_PER_PAGE)
    page = int(query.get("page") or 0)
    start = page * page_size
    view = df.iloc[start:start + page_size]
    st.dataframe(
        view,
        width="stretch",
        hide_index=True,
        column_config={
            'ID': st.column_config.NumberColumn(headers['ID']),
            'Name': st.column_config.TextColumn(headers['Name']),
            'Gender': st.column_config.TextColumn(headers['Gender']),
            'Birthday': st.column_config.TextColumn(headers['Birthday']),
            'Email': st.column_config.TextColumn(headers['Email'])
        }
    )
    st.markdown(f"### {UI_TEXTS['page']} {page + 1} — {UI_TEXTS['count']}: {len(view)}")
    prev_col, next_col = st.columns(2)
    if page > 0 and prev_col.button(UI_TEXTS['back'], key="birthday_prev"):
        query["page"] = page - 1
        st.rerun()
    if start + page_size < len(df) and next_col.button(UI_TEXTS['next'], key="birthday_next"):
        query["page"] = page + 1
        st.rerun()

    if not df.empty:
        st.write("")

        def on_publish():
            stored = st.session_state.get("birthday_query") or {}
            everyone = stored.get("members") or []
            label = stored.get("label") or selected_label
            month = int(stored.get("month") or month_number)
            year = datetime.now().year
            state_key = _publish_state_key(month, year)
            prior = st.session_state.get("birthday_publish_state") or {}
            email_already_sent = (
                prior.get("key") == state_key and prior.get("email_sent") is True
            )

            recipients = [m.get('email') for m in everyone if m.get('email')]
            email_sent_count = 0
            email_skipped = False
            email_failed = False
            email_reason = None

            if email_already_sent:
                email_sent_count = int(prior.get("email_count") or 0)
                st.info(UI_TEXTS.get(
                    "birthday_email_already_sent",
                    "The birthday email was already sent for this list. Retrying the News articles only.",
                ))
            elif not recipients:
                email_skipped = True
                st.info(UI_TEXTS.get(
                    "birthday_email_skipped",
                    "No listed member has an email address. The email was skipped.",
                ))
            else:
                publisher = eu.configured_publisher()
                text_content = """Wishing you a wonderful birthday celebration!
            May this special day bring you joy and happiness!

            Best regards,
            Your Family Team"""
                card_file = eu.birthday_card_path()
                if not os.path.exists(card_file):
                    st.error(f"❌ {fu.get_function_name()} {card_file} {UI_TEXTS['not_found']}")
                    email_failed = True
                    email_reason = "card-missing"
                else:
                    html_content = eu.load_birthday_card()
                    # st.iframe always shows a scrollbar when the card is taller than the frame.
                    st.iframe(html_content, width="stretch", height=500, alt="Birthday card")
                    sent = publisher.publish_email(
                        subject=f"🎉 Happy Birthday Celebrations - {label} {datetime.now().year}",
                        text=text_content,
                        html=html_content,
                        attached_file=card_file,
                        recipients=recipients
                    )
                    if sent:
                        email_sent_count = len(recipients)
                    else:
                        email_failed = True
                        email_reason = getattr(publisher, "last_error", None) or "smtp-send"
                        log.error("Birthday mail was not sent. reason=%s", email_reason)

            article_result = birthday_news.publish_birthday_articles(
                month, year, everyone, family_id=dbm.birthday_family_id()
            )
            articles_ok = int(article_result.get("published") or 0)
            articles_failed = int(article_result.get("failed") or 0)

            st.session_state.birthday_publish_state = {
                "key": state_key,
                "email_sent": email_already_sent or (email_sent_count > 0 and not email_failed),
                "email_count": email_sent_count if not email_already_sent else prior.get("email_count") or email_sent_count,
                "articles_published": articles_ok,
            }

            if email_already_sent:
                st.success(
                    f"✅ {UI_TEXTS.get('birthday_email_result', 'Email')}: "
                    f"{UI_TEXTS['count']}: {email_sent_count}"
                )
            elif email_skipped:
                st.success(
                    f"✅ {UI_TEXTS.get('birthday_email_result', 'Email')}: "
                    f"{UI_TEXTS.get('birthday_email_skipped_short', 'skipped')}"
                )
            elif email_failed:
                reason = email_reason or "smtp-send"
                st.error(
                    f"❌ {UI_TEXTS.get('birthday_email_result', 'Email')} "
                    f"{UI_TEXTS['failed']} ({reason}). "
                    f"{UI_TEXTS['count']}: 0"
                )
            else:
                st.success(
                    f"✅ {UI_TEXTS['birthday']} {UI_TEXTS['list']} {UI_TEXTS['published']}  "
                    f"{UI_TEXTS['count']}: {email_sent_count}"
                )

            if articles_failed:
                st.error(
                    f"❌ {UI_TEXTS.get('birthday_articles_result', 'News articles')}: "
                    f"{UI_TEXTS['published']} {articles_ok}, "
                    f"{UI_TEXTS['failed']} {articles_failed}"
                )
            else:
                st.success(
                    f"✅ {UI_TEXTS.get('birthday_articles_result', 'News articles')}: "
                    f"{articles_ok}"
                )

        def on_download():
            try:
                csv_data = birthday_helpers.csv_text(df)
                st.download_button(
                    label=f"⬇️ {UI_TEXTS['download']} CSV",
                    data=csv_data,
                    file_name=birthday_helpers.csv_filename(selected_label, datetime.now().year),
                    mime="text/csv",
                    key="download_csv"
                )
                st.success(f"✅ {UI_TEXTS['birthday']} {UI_TEXTS['list']} {UI_TEXTS['downloaded']}")
            except Exception as e:
                fu.show_user_error(f"❌ {fu.get_function_name()} {UI_TEXTS['birthday']} {UI_TEXTS['list']} {UI_TEXTS['download_error']}", e)

        confirm_publish = st.checkbox(
            UI_TEXTS.get(
                "birthday_publish_confirm",
                "I confirm sending this birthday list email and publishing the public News articles.",
            ),
            key="birthday_publish_confirm",
        )
        col1, col2 = st.columns(2)
        with col1:
            if st.button(f"📧 {UI_TEXTS['publish']} {UI_TEXTS['birthday']} {UI_TEXTS['list']}",
                       width="stretch",
                       type="primary",
                       disabled=birthday_helpers.publish_disabled(confirm_publish)):
                if birthday_helpers.publish_confirmed(confirm_publish):
                    on_publish()
                else:
                    st.error(UI_TEXTS.get(
                        "birthday_publish_need_confirm",
                        "Check the confirmation box before publishing the birthday list.",
                    ))
        with col2:
            if st.button(f"💾 {UI_TEXTS['download']} {UI_TEXTS['birthday']} {UI_TEXTS['list']}",
                       width="stretch",
                       type="secondary",
                       on_click=on_download):
                pass

def sidebar() -> None:
    """Sidebar application entry point."""
    render_sidebar()
    
def main():
    """Main application entry point."""
    global UI_TEXTS
    
    st.header(f"🎂 {UI_TEXTS['birthday_of_the_month']}")
    
    # Main Page --- frome here
    birthday_of_the_month_page()
        
if 'app_context' not in st.session_state:
    st.session_state.app_context = cu.init_context()
dbm.init_db()
cu.apply_ui_preferences()
    
UI_TEXTS = fu.session_texts()

# Check authentication
if not st.session_state.get('authenticated', False):
    st.switch_page("fTrees.py")
else:
    require_role(dbm.User_State['p_admin'], dbm.User_State['f_admin'])
    _require_birthday_access()
    sidebar()
    main()
