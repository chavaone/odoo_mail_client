"""Explicit, opt-in operations. No CLOSE, EXPUNGE, or deletion fallback."""
from odoo.addons.steg_mail.services.imap_readonly import MailError, _check, mailbox_arg


def select_uid(session, key, validity, uid):
    conn = session.conn
    _check(conn.select(mailbox_arg(key), readonly=False))
    _code, values = conn.response("UIDVALIDITY")
    try:
        if int(values[-1]) != int(validity):
            raise ValueError
        uid = int(uid)
        if not 0 < uid <= 4294967295:
            raise ValueError
    except (TypeError, ValueError, IndexError):
        raise MailError("Mailbox generation changed. Synchronize before editing.") from None
    flags = session.flags([uid]).get(uid)
    if not flags or flags.get("is_deleted"):
        raise MailError("Message is no longer available. Synchronize before editing.")
    return str(uid)


def set_flag(session, key, validity, uid, flag, value):
    if flag not in ("Seen", "Flagged") or type(value) is not bool:
        raise MailError("Unsupported flag.")
    uid = select_uid(session, key, validity, uid)
    _check(session.conn.uid("STORE", uid, "+FLAGS.SILENT" if value else "-FLAGS.SILENT", "(\\" + flag + ")"))
    return session.flags([int(uid)]).get(int(uid))


def move(session, key, validity, uid, destination):
    uid = select_uid(session, key, validity, uid)
    if "MOVE" not in {str(c.decode() if isinstance(c, bytes) else c).upper() for c in session.conn.capabilities}:
        raise MailError("Server does not support UID MOVE. No copy/delete fallback is used.")
    _check(session.conn.uid("MOVE", uid, mailbox_arg(destination)))


def append_sent(session, key, raw):
    # APPEND to an explicitly selected sent folder, not a generic write command.
    _check(session.conn.append(mailbox_arg(key), "(\\Seen)", None, raw))


def create_folder(session, key):
    _check(session.conn.create(mailbox_arg(key)))


def rename_folder(session, source, destination):
    _check(session.conn.rename(mailbox_arg(source), mailbox_arg(destination)))
