"""Populate lightweight outbox subjects without decoding attachment JSON in Python."""


def migrate(cr, version):
    cr.execute("""
        UPDATE steg_mail_outbox
           SET subject = LEFT(COALESCE(data->>'subject', ''), 500)
         WHERE subject IS NULL
    """)
