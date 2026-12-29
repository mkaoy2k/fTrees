"""Multilingual birthday News articles for the owon family journal.

One confirmed publish writes one approved News article per supported
language. Titles include the language's own wording so
``add_or_update_article`` can match by title inside the family without
colliding across languages. Member names are HTML-escaped. Birth year,
age, email, and member id never appear in the article.
"""
from __future__ import annotations

import html
from datetime import date, datetime

import db_utils as dbm
import funcUtils as fu

# Exact catalog keys the journal filters on (L10N.json / ops_svr).
JOURNAL_LANGUAGES = (
    "繁中",
    "简中",
    "日本語",
    "한국어",
    "Danish",
    "German",
    "French",
    "Lithuanian",
    "Polish",
    "Spanish",
    "US",
)

# Stable marker stored in ``source`` so a republish updates these rows
# and leaves unrelated articles alone even if a title were reused.
BIRTHDAY_NEWS_SOURCE = "owon-birthday-news"

_MONTHS = {
    "US": (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
    "繁中": (
        "一月", "二月", "三月", "四月", "五月", "六月",
        "七月", "八月", "九月", "十月", "十一月", "十二月",
    ),
    "简中": (
        "一月", "二月", "三月", "四月", "五月", "六月",
        "七月", "八月", "九月", "十月", "十一月", "十二月",
    ),
    "日本語": (
        "1月", "2月", "3月", "4月", "5月", "6月",
        "7月", "8月", "9月", "10月", "11月", "12月",
    ),
    "한국어": (
        "1월", "2월", "3월", "4월", "5월", "6월",
        "7월", "8월", "9월", "10월", "11월", "12월",
    ),
    "Danish": (
        "januar", "februar", "marts", "april", "maj", "juni",
        "juli", "august", "september", "oktober", "november", "december",
    ),
    "German": (
        "Januar", "Februar", "März", "April", "Mai", "Juni",
        "Juli", "August", "September", "Oktober", "November", "Dezember",
    ),
    "French": (
        "janvier", "février", "mars", "avril", "mai", "juin",
        "juillet", "août", "septembre", "octobre", "novembre", "décembre",
    ),
    "Lithuanian": (
        "sausis", "vasaris", "kovas", "balandis", "gegužė", "birželis",
        "liepa", "rugpjūtis", "rugsėjis", "spalis", "lapkritis", "gruodis",
    ),
    "Polish": (
        "styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec",
        "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień",
    ),
    "Spanish": (
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ),
}

_LT_GENITIVE = (
    "sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio",
    "liepos", "rugpjūčio", "rugsėjo", "spalio", "lapkričio", "gruodžio",
)
_PL_GENITIVE = (
    "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
    "lipca", "sierpnia", "września", "października", "listopada", "grudnia",
)

# Native copy written for this feature. No runtime translation service.
_COPY = {
    "US": {
        "title": "Birthdays in {month} {year}",
        "intro": "Family members celebrating a birthday in {month} {year}:",
        "card_title": "Happy Birthday!",
        "card_line1": "Wishing you a wonderful birthday celebration!",
        "card_line2": "May this special day bring you joy and happiness!",
        "card_close": "Best regards,",
        "card_team": "Your Family Team",
        "author": "Family Team",
    },
    "繁中": {
        "title": "{year}年{month}壽星",
        "intro": "{year}年{month}生日的家族成員：",
        "card_title": "生日快樂！",
        "card_line1": "祝你有個愉快的生日！",
        "card_line2": "願這個特別的日子充滿喜樂與幸福！",
        "card_close": "祝福您",
        "card_team": "家族團隊 敬上",
        "author": "家族團隊",
    },
    "简中": {
        "title": "{year}年{month}寿星",
        "intro": "{year}年{month}生日的家族成员：",
        "card_title": "生日快乐！",
        "card_line1": "祝你有个愉快的生日！",
        "card_line2": "愿这个特别的日子充满喜乐与幸福！",
        "card_close": "祝福您",
        "card_team": "家族团队 敬上",
        "author": "家族团队",
    },
    "日本語": {
        "title": "{year}年{month}の誕生日",
        "intro": "{year}年{month}がお誕生日の家族：",
        "card_title": "お誕生日おめでとう！",
        "card_line1": "楽しいお誕生日をお過ごしください。",
        "card_line2": "この特別な一日が、喜びと幸せに満ちますように。",
        "card_close": "心を込めて",
        "card_team": "家族一同",
        "author": "家族チーム",
    },
    "한국어": {
        "title": "{year}년 {month} 생일",
        "intro": "{year}년 {month}에 생일을 맞는 가족:",
        "card_title": "생일 축하합니다!",
        "card_line1": "즐겁고 행복한 생일 보내세요!",
        "card_line2": "이 특별한 날이 기쁨과 행복으로 가득하기를 바랍니다!",
        "card_close": "마음을 담아",
        "card_team": "가족 일동 드림",
        "author": "가족 팀",
    },
    "Danish": {
        "title": "Fødselsdage i {month} {year}",
        "intro": "Familiemedlemmer, der har fødselsdag i {month} {year}:",
        "card_title": "Tillykke med fødselsdagen!",
        "card_line1": "Vi ønsker dig en dejlig fødselsdag!",
        "card_line2": "Må denne særlige dag bringe dig glæde og lykke!",
        "card_close": "Venlig hilsen",
        "card_team": "Familien",
        "author": "Familiens team",
    },
    "German": {
        "title": "Geburtstage im {month} {year}",
        "intro": "Familienmitglieder, die im {month} {year} Geburtstag haben:",
        "card_title": "Alles Gute zum Geburtstag!",
        "card_line1": "Wir wünschen dir einen wunderbaren Geburtstag!",
        "card_line2": "Möge dieser besondere Tag dir Freude und Glück bringen!",
        "card_close": "Herzliche Grüße",
        "card_team": "Euer Familienteam",
        "author": "Familienteam",
    },
    "French": {
        "title": "Anniversaires de {month} {year}",
        "intro": "Membres de la famille qui fêtent leur anniversaire en {month} {year} :",
        "card_title": "Joyeux anniversaire !",
        "card_line1": "Nous vous souhaitons un très bel anniversaire !",
        "card_line2": "Que cette journée spéciale vous apporte joie et bonheur !",
        "card_close": "Cordialement,",
        "card_team": "L'équipe familiale",
        "author": "L'équipe familiale",
    },
    "Lithuanian": {
        "title": "{year} m. {month} gimtadieniai",
        "intro": "Šeimos nariai, kurių gimtadienis yra {year} m. {month}:",
        "card_title": "Su gimtadieniu!",
        "card_line1": "Linkime nuostabaus gimtadienio!",
        "card_line2": "Tegul ši ypatinga diena atneša jums džiaugsmo ir laimės!",
        "card_close": "Pagarbiai",
        "card_team": "Šeimos komanda",
        "author": "Šeimos komanda",
    },
    "Polish": {
        "title": "Urodziny w miesiącu {month} {year}",
        "intro": "Członkowie rodziny obchodzący urodziny w miesiącu {month} {year}:",
        "card_title": "Wszystkiego najlepszego z okazji urodzin!",
        "card_line1": "Życzymy wspaniałych urodzin!",
        "card_line2": "Niech ten wyjątkowy dzień przyniesie Wam radość i szczęście!",
        "card_close": "Z pozdrowieniami",
        "card_team": "Zespół rodzinny",
        "author": "Zespół rodzinny",
    },
    "Spanish": {
        "title": "Cumpleaños de {month} de {year}",
        "intro": "Familiares que celebran su cumpleaños en {month} de {year}:",
        "card_title": "¡Feliz cumpleaños!",
        "card_line1": "¡Les deseamos un maravilloso cumpleaños!",
        "card_line2": "¡Que este día especial les traiga alegría y felicidad!",
        "card_close": "Saludos cordiales,",
        "card_team": "El equipo familiar",
        "author": "El equipo familiar",
    },
}

_CARD_CSS = """
.owon-bday-card {
    font-family: Arial, sans-serif;
    max-width: 600px;
    margin: 1rem auto;
    padding: 20px;
    background: linear-gradient(135deg, #fff6f6 0%, #f8e8ff 100%);
    border-radius: 15px;
    box-shadow: 0 4px 15px rgba(0,0,0,0.1);
    text-align: center;
}
.owon-bday-card .owon-bday-title {
    font-family: "Dancing Script", "Segoe Script", cursive;
    font-size: 36px;
    color: #e91e63;
    margin: 20px 0;
    animation: owon-bday-bounce 2s infinite;
}
.owon-bday-card .owon-bday-message {
    font-size: 16px;
    color: #333;
    line-height: 1.6;
    margin: 20px 0;
}
.owon-bday-card .owon-bday-balloon {
    display: inline-block;
    width: 40px;
    height: 50px;
    background: #ff4081;
    border-radius: 50%;
    position: relative;
    margin: 0 5px;
    animation: owon-bday-float 3s ease-in-out infinite;
}
.owon-bday-card .owon-bday-balloon:before {
    content: "";
    position: absolute;
    width: 2px;
    height: 50px;
    background: #999;
    top: 50px;
    left: 50%;
    transform: translateX(-50%);
}
.owon-bday-card .owon-bday-balloon:nth-child(2n) {
    background: #3f51b5;
    animation-delay: 0.3s;
}
.owon-bday-card .owon-bday-balloon:nth-child(3n) {
    background: #4caf50;
    animation-delay: 0.6s;
}
.owon-bday-card .owon-bday-balloon:nth-child(4n) {
    background: #ff9800;
    animation-delay: 0.9s;
}
@keyframes owon-bday-float {
    0%, 100% { transform: translateY(0) rotate(-2deg); }
    50% { transform: translateY(-20px) rotate(2deg); }
}
@keyframes owon-bday-bounce {
    0%, 20%, 50%, 80%, 100% { transform: translateY(0); }
    40% { transform: translateY(-20px); }
    60% { transform: translateY(-10px); }
}
.owon-bday-card .owon-bday-signature {
    margin-top: 30px;
    font-style: italic;
    color: #666;
}
.owon-bday-list {
    margin: 0.5rem 0 1rem 1.25rem;
}
""".strip()


def birthday_access_allowed(role, family_id):
    """True when this role may open the owon birthday page.

    A platform admin may open it. A family admin may open it only when
    their login family is the birthday family. Other roles are refused.
    """
    if role == dbm.User_State["p_admin"]:
        return True
    if role == dbm.User_State["f_admin"]:
        return dbm.family_ids_equal(family_id, dbm.birthday_family_id())
    return False


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def month_name(lang, month):
    names = _MONTHS.get(lang) or _MONTHS["US"]
    return names[int(month) - 1]


def format_month_day(lang, born):
    """Month and day in the language's natural form. Never includes the year."""
    parsed = _as_date(born)
    if parsed is None:
        return ""
    day = parsed.day
    month = parsed.month
    name = month_name(lang, month)
    if lang == "US":
        return f"{name} {day}"
    if lang in ("繁中", "简中", "日本語"):
        return f"{month}月{day}日"
    if lang == "한국어":
        return f"{month}월 {day}일"
    if lang == "Danish":
        return f"{day}. {name}"
    if lang == "German":
        return f"{day}. {name}"
    if lang == "French":
        return f"{day} {name}"
    if lang == "Lithuanian":
        return f"{_LT_GENITIVE[month - 1]} {day} d."
    if lang == "Polish":
        return f"{day} {_PL_GENITIVE[month - 1]}"
    if lang == "Spanish":
        return f"{day} de {name}"
    return f"{name} {day}"


def article_title(lang, month, year):
    copy = _COPY[lang]
    return copy["title"].format(month=month_name(lang, month), year=int(year))


def _sorted_people(members):
    rows = []
    for member in members or []:
        if not isinstance(member, dict):
            continue
        parsed = _as_date(member.get("born"))
        if parsed is None:
            continue
        name = "" if member.get("name") is None else str(member.get("name"))
        rows.append((parsed.day, name, parsed, member))
    rows.sort(key=lambda item: (item[0], item[1]))
    return rows


def greeting_card_html(lang):
    """Birthday card fragment: no document wrapper, CSS scoped to the card."""
    copy = _COPY[lang]
    title = html.escape(copy["card_title"])
    line1 = html.escape(copy["card_line1"])
    line2 = html.escape(copy["card_line2"])
    close = html.escape(copy["card_close"])
    team = html.escape(copy["card_team"])
    return (
        f'<div class="owon-bday-card">'
        f'<div class="owon-bday-balloon"></div>'
        f'<div class="owon-bday-balloon"></div>'
        f'<div class="owon-bday-balloon"></div>'
        f'<div class="owon-bday-balloon"></div>'
        f'<p class="owon-bday-title">{title}</p>'
        f'<div class="owon-bday-message"><p>{line1}</p><p>{line2}</p></div>'
        f'<div class="owon-bday-signature"><p>{close}<br>{team}</p></div>'
        f"</div>"
    )


def article_content(lang, month, year, members):
    """Localized article HTML: intro, escaped names with month-day, greeting card."""
    copy = _COPY[lang]
    intro = html.escape(copy["intro"].format(month=month_name(lang, month), year=int(year)))
    items = []
    for _day, name, parsed, _member in _sorted_people(members):
        safe_name = html.escape(name)
        when = html.escape(format_month_day(lang, parsed))
        items.append(f"<li>{safe_name} — {when}</li>")
    listing = "".join(items)
    # Visible text comes first so a meta snippet is the greeting and names,
    # not the scoped CSS. Style has no member fields.
    return (
        f"<p>{intro}</p>"
        f'<ul class="owon-bday-list">{listing}</ul>'
        f"{greeting_card_html(lang)}"
        f"<style>{_CARD_CSS}</style>"
    )


def build_articles(month, year, members):
    """Eleven article payloads, one per journal language."""
    articles = []
    for lang in JOURNAL_LANGUAGES:
        articles.append({
            "title": article_title(lang, month, year),
            "content": article_content(lang, month, year, members),
            "category": dbm.Article_Categories["news"],
            "author": _COPY[lang]["author"],
            "source": BIRTHDAY_NEWS_SOURCE,
            "l10n": lang,
            "is_censored": dbm.Article_State["approved"],
        })
    return articles


def _article_columns():
    try:
        return set(dbm.get_table_columns(dbm.db_tables["articles"]) or [])
    except Exception:
        return set()


def _find_by_title(family_id, title):
    family_sql = "family_id = %s"
    with dbm.get_db_connection() as conn:
        row = conn.execute(
            f"""
            SELECT id, title, category, l10n, source
            FROM {dbm.quote_ident(dbm.db_tables['articles'])}
            WHERE title = %s AND {family_sql}
            """,
            (title, family_id),
        ).fetchone()
    return dict(row) if row else None


def _is_our_article(row, lang):
    if not row:
        return False
    if row.get("source") == BIRTHDAY_NEWS_SOURCE and row.get("l10n") == lang:
        return True
    return (
        row.get("category") == dbm.Article_Categories["news"]
        and row.get("l10n") == lang
        and row.get("source") == BIRTHDAY_NEWS_SOURCE
    )


def _write_article(payload, family_id):
    """Insert or update one birthday article. Never overwrite an unrelated row."""
    existing = _find_by_title(family_id, payload["title"])
    if existing and not _is_our_article(existing, payload["l10n"]):
        return None
    written = dbm.add_or_update_article(payload, update=True, family_id=family_id)
    return written


def _assign_translation_group(family_id, article_ids):
    columns = _article_columns()
    if "translation_group" not in columns:
        return None
    ids = [int(article_id) for article_id in article_ids if article_id]
    if not ids:
        return None
    group_id = min(ids)
    table = dbm.quote_ident(dbm.db_tables["articles"])
    marks = ", ".join(["%s"] * len(ids))
    with dbm.get_db_connection() as conn:
        conn.execute(
            f"""
            UPDATE {table}
            SET translation_group = %s
            WHERE family_id = %s AND id IN ({marks})
            """,
            (group_id, family_id, *ids),
        )
        conn.commit()
    return group_id


def publish_birthday_articles(month, year, members, family_id=None):
    """Create or update the month's 11 News articles.

    Returns ``{"published": n, "failed": n, "ids": [...], "languages": [...]}``.
    A language whose title already belongs to an unrelated article is counted
    as failed and that row is left unchanged.
    """
    if family_id is None:
        family_id = dbm.birthday_family_id()
    family_id = dbm.parse_family_id(family_id)
    published = 0
    failed = 0
    ids = []
    languages = []
    for payload in build_articles(month, year, members):
        article_id = _write_article(payload, family_id)
        if article_id:
            published += 1
            ids.append(article_id)
            languages.append(payload["l10n"])
        else:
            failed += 1
    group_id = _assign_translation_group(family_id, ids)
    return {
        "published": published,
        "failed": failed,
        "ids": ids,
        "languages": languages,
        "translation_group": group_id,
        "family_id": family_id,
    }


def catalog_language_keys():
    """Journal language keys from L10N.json, in file order."""
    try:
        return list(fu.get_languages())
    except Exception:
        return list(JOURNAL_LANGUAGES)
