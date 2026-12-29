"""Explicit, opt-in operations. No CLOSE, EXPUNGE, or deletion fallback."""
from odoo.addons.steg_mail.services.imap_readonly import MailError, _check, mailbox_arg


class SelectedMailbox:
    """Reuse a writable selection inside one authenticated, locked operation.

    Each UID is still checked immediately before writing. A folder/generation
    change or failed operation invalidates the cached selection.
    """
    def __init__(self, session):
        self.session = session
        self.selected = None

    @property
    def conn(self):
        return self.session.conn

    def invalidate(self):
        self.selected = None

    def _select(self, key, validity):
        try:
            expected = int(validity)
            if not 0 < expected <= 4294967295:
                raise ValueError
            identity = (key, expected)
            if identity != self.selected:
                self.invalidate()
                _check(self.conn.select(mailbox_arg(key), readonly=False))
                _code, values = self.conn.response("UIDVALIDITY")
                if int(values[-1]) != expected:
                    raise ValueError
                self.selected = identity
            else:
                # A server may send a new UIDVALIDITY response while selected.
                _code, values = self.conn.response("UIDVALIDITY")
                if values and values[-1] is not None and int(values[-1]) != expected:
                    raise ValueError
        except (TypeError, ValueError, IndexError):
            self.invalidate()
            raise MailError("Mailbox generation changed. Synchronize before editing.") from None

    def prepare(self, key, validity, uid):
        self._select(key, validity)
        try:
            number = int(uid)
            if not 0 < number <= 4294967295:
                raise ValueError
        except (TypeError, ValueError):
            raise MailError("Invalid message UID.") from None
        flags = self.session.flags([number]).get(number)
        if not flags or flags.get("is_deleted"):
            raise MailError("Message is no longer available. Synchronize before editing.")
        return str(number), flags

    def supports_move(self):
        return "MOVE" in {str(c.decode() if isinstance(c, bytes) else c).upper() for c in self.conn.capabilities}

    def flag(self, uid, previous, flag, value):
        if not self.selected or flag not in ("Seen", "Flagged") or type(value) is not bool:
            raise MailError("Unsupported flag.")
        field = "is_seen" if flag == "Seen" else "is_flagged"
        if previous.get(field) == value:
            return previous  # Remote state already satisfies this idempotent request.
        try:
            _check(self.conn.uid("STORE", uid, "+FLAGS.SILENT" if value else "-FLAGS.SILENT", "(\\" + flag + ")"))
            flags = self.session.flags([int(uid)]).get(int(uid))
            if not flags or flags.get(field) != value or flags.get("is_deleted"):
                raise MailError("Unable to confirm updated flags. Verify on the server before retrying.")
            return flags
        except Exception:
            self.invalidate()
            raise

    def move(self, uid, destination):
        if not self.selected:
            raise MailError("Select the source folder first.")
        if not self.supports_move():
            raise MailError("Server does not support UID MOVE. No copy/delete fallback is used.")
        try:
            _check(self.conn.uid("MOVE", uid, mailbox_arg(destination)))
        except Exception:
            self.invalidate()
            raise

    def copy(self, uid, destination):
        if not self.selected:
            raise MailError("Select the source folder first.")
        try:
            _check(self.conn.uid("COPY", uid, mailbox_arg(destination)))
        except Exception:
            self.invalidate()
            raise


def set_flag(session, key, validity, uid, flag, value):
    if flag not in ("Seen", "Flagged") or type(value) is not bool:
        raise MailError("Unsupported flag.")
    writer = SelectedMailbox(session)
    uid, previous = writer.prepare(key, validity, uid)
    return writer.flag(uid, previous, flag, value)


def move(session, key, validity, uid, destination):
    writer = SelectedMailbox(session)
    uid, _previous = writer.prepare(key, validity, uid)
    writer.move(uid, destination)


def append_sent(session, key, raw):
    _check(session.conn.append(mailbox_arg(key), "(\\Seen)", None, raw))


def create_folder(session, key):
    _check(session.conn.create(mailbox_arg(key)))


def rename_folder(session, source, destination):
    _check(session.conn.rename(mailbox_arg(source), mailbox_arg(destination)))


def delete_folder(session, key):
    _check(session.conn.delete(mailbox_arg(key)))
