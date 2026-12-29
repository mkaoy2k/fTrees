"""Text placed in graph pop-ups.

Pyvis renders a node's ``title`` as HTML. Member names are escaped so a
name cannot inject markup. The ``<br>`` separator is written by the
helper, not by the name.
"""
import html


def html_text(value):
    """Escape one value for an HTML pop-up."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _popup_label(texts, key, fallback):
    if not isinstance(texts, dict):
        return fallback
    value = texts.get(key)
    return value if isinstance(value, str) and value else fallback


def member_popup(member_id, name):
    """Pop-up for a person on the three-generation graph."""
    return f"ID: {html_text(member_id)}<br>Name: {html_text(name)}"


def center_popup(name, texts=None):
    """Pop-up for the center person on the relationship graph."""
    label = _popup_label(texts, "graph_center_member", "Center Member")
    return f"{html_text(label)}: {html_text(name)}"


def related_popup(name, relation, texts=None):
    """Pop-up for a related person."""
    member_label = _popup_label(texts, "graph_family_member", "Family Member")
    relation_label = _popup_label(texts, "graph_relation", "Relation")
    return (
        f"{html_text(member_label)}: {html_text(name)}"
        f"<br>{html_text(relation_label)}: {html_text(relation)}"
    )


def relation_popup(relation, texts=None):
    """Pop-up for an edge."""
    label = _popup_label(texts, "graph_relation", "Relation")
    return f"{html_text(label)}: {html_text(relation)}"


def generation_level(member, fallback):
    """Row for one person. A positive stored generation wins; otherwise the relative row."""
    raw = member.get("gen_order") if isinstance(member, dict) else None
    if raw is None or str(raw).strip() == "":
        return fallback
    try:
        level = int(raw)
    except (TypeError, ValueError):
        return fallback
    if level <= 0:
        return fallback
    return level
