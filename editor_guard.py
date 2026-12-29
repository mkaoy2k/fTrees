"""Save-target labels and overwrite checks for the CSV and JSON editors."""
from pathlib import Path


def target_path(file_path):
    """Path object for a loaded editor target, or None when nothing is loaded."""
    if file_path is None or file_path == "":
        return None
    try:
        return Path(file_path)
    except (TypeError, ValueError):
        return None


def target_label(file_path):
    """Display path for the file Save Changes will write, or None."""
    path = target_path(file_path)
    if path is None:
        return None
    return str(path)


def target_name(file_path):
    """File name for the loaded editor target, or None."""
    path = target_path(file_path)
    if path is None:
        return None
    return path.name


def has_target(file_path):
    """True when a valid file path is loaded for overwrite."""
    return target_path(file_path) is not None


def overwrite_allowed(file_path, confirmed):
    """True only when a target file is loaded and overwrite was confirmed."""
    return has_target(file_path) and confirmed is True


def save_disabled(file_path, confirmed):
    """True when Save Changes must stay disabled in the editor UI."""
    return not overwrite_allowed(file_path, confirmed)
