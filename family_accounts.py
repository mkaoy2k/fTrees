"""Family-admin accounts and family-member newsletter subscriptions.

Subscribing a family member checks the email and membership only. It does
not take a password and does not replace one that is already stored.

Creating a family admin uses the same membership check and also requires a
password that matches the existing rules: present, confirmed, and at least
eight characters.
"""
import auth_utils as au
import db_utils as dbm
import email_utils as eu

MIN_PASSWORD_LENGTH = 8
SUBSCRIPTION_TOKEN = "By Family Admin"


def _result(ok, reason, email, reasons=None, message="", user_id=None):
    return {
        "ok": ok,
        "reason": reason,
        "reasons": list(reasons if reasons is not None else ([reason] if reason and not ok else [])),
        "email": email or "",
        "message": message or "",
        "user_id": user_id,
    }


def _password_problem(password, confirm_password):
    """Existing family-admin password rules, in the order the form applied them."""
    if not password:
        return "password_required"
    if password != confirm_password:
        return "password_mismatch"
    if len(password) < MIN_PASSWORD_LENGTH:
        return "password_too_short"
    return None


def _members_of_family(normalized, family_id):
    """Genealogy rows in this family whose email matches exactly.

    Comparison is case-insensitive and ignores surrounding whitespace.
    A shorter address is not treated as a match for a longer one.
    """
    table = dbm.quote_ident(dbm.db_tables["members"])
    with dbm.get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM {table}
            WHERE LOWER(TRIM(email)) = %s
              AND family_id = %s
            ORDER BY id
            """,
            (normalized, family_id),
        ).fetchall()
    return [dict(row) for row in rows]


def _membership(email, family_id):
    """Return (normalized email, problem or None, member rows).

    ``problem`` is ``invalid_email``, ``not_member``, ``ambiguous``, or None
    when exactly one member of this family has the address.
    """
    if not isinstance(email, str):
        return "", "invalid_email", []
    normalized = dbm.normalize_subscriber_email(email) or ""
    if not normalized or not eu.validate_email(normalized):
        return normalized, "invalid_email", []
    try:
        family = dbm.parse_family_id(family_id)
    except ValueError:
        family = None
    if family is None:
        return normalized, "not_member", []
    members = _members_of_family(normalized, family)
    if len(members) > 1:
        return normalized, "ambiguous", members
    if len(members) != 1:
        return normalized, "not_member", members
    return normalized, None, members


def _login_email(normalized):
    """Address already stored for this mailbox, else the normalized form."""
    existing = dbm.get_subscriber(normalized)
    if existing and existing.get("email"):
        return existing["email"], existing
    return normalized, None


def subscribe_family_member(email, family_id, lang=None):
    """Subscribe one member of ``family_id``. No password is read or stored.

    The address must be a valid email and must already belong to exactly one
    genealogy member of this family. A new subscriber row is active, has no
    password, and keeps the family-member role. An existing login keeps its
    password and its admin role; only the subscription fields change.
    """
    normalized, problem, members = _membership(email, family_id)
    if problem:
        return _result(False, problem, normalized)
    member = members[0]
    family = dbm.parse_family_id(family_id)
    language = lang or "US"
    login_email, existing = _login_email(normalized)
    try:
        with dbm.get_db_connection() as conn:
            users = dbm.quote_ident(dbm.db_tables["users"])
            if existing:
                conn.execute(
                    f"""
                    UPDATE {users}
                    SET is_active = %s,
                        token = %s,
                        l10n = %s,
                        family_id = %s,
                        member_id = %s
                    WHERE id = %s
                    """,
                    (
                        dbm.Subscriber_State["active"],
                        SUBSCRIPTION_TOKEN,
                        language,
                        family,
                        int(member["id"]),
                        existing["id"],
                    ),
                )
                user_id = existing["id"]
            else:
                row = conn.execute(
                    f"""
                    INSERT INTO {users} (
                        email, is_active, token, l10n,
                        family_id, member_id, is_admin,
                        password_hash, salt
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, '', '')
                    RETURNING id
                    """,
                    (
                        normalized,
                        dbm.Subscriber_State["active"],
                        SUBSCRIPTION_TOKEN,
                        language,
                        family,
                        int(member["id"]),
                        dbm.User_State["f_member"],
                    ),
                ).fetchone()
                user_id = row["id"] if row else None
    except dbm.DatabaseError:
        return _result(False, "failed", normalized, message="Failed to subscribe family member")
    if not user_id:
        return _result(False, "failed", normalized, message="Failed to subscribe family member")
    return _result(True, "subscribed", login_email if existing else normalized, user_id=user_id)


def create_family_admin_account(email, password, confirm_password, family_id, lang=None):
    """Create a family admin who is already a member of this family.

    Membership is the same check used for subscription. A password is
    required, must match its confirmation, and must be at least eight
    characters. The new admin is also an active subscriber.
    """
    normalized, problem, members = _membership(email, family_id)
    reasons = []
    if problem == "invalid_email":
        reasons.append("invalid_email")
    rule = _password_problem(password, confirm_password)
    if rule:
        reasons.append(rule)
    if reasons:
        return _result(False, reasons[0], normalized, reasons=reasons)
    if problem:
        return _result(False, problem, normalized)
    member = members[0]
    family = dbm.parse_family_id(family_id)
    language = lang or "US"
    login_email, _existing = _login_email(normalized)
    try:
        user_id = au.create_user(
            login_email,
            password,
            role=dbm.User_State["f_admin"],
            l10n=language,
            is_active=dbm.Subscriber_State["active"],
            family_id=family,
            member_id=int(member["id"]),
        )
    except dbm.DatabaseError:
        return _result(False, "failed", normalized, message="Failed to create family admin")
    if not user_id:
        return _result(False, "failed", normalized, message="Failed to create family admin")
    success, message = dbm.add_subscriber(login_email, SUBSCRIPTION_TOKEN, lang=language)
    if not success:
        return _result(
            False,
            "failed",
            login_email,
            message=message or "Failed to subscribe family admin",
            user_id=user_id,
        )
    return _result(True, "created", login_email, user_id=user_id)
