{
    "name": "STEG Mail - Send and Synchronize",
    "summary": "SMTP, drafts, replies, IMAP flags and moves, bidirectional sent-message history",
    "version": "18.0.0.5.0",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail_partner", "steg_mail_chatter", "html_editor"],
    "data": ["views/config.xml", "data/cron.xml"],
    "assets": {"web.assets_backend": [
        "steg_mail_send/static/src/rich_editor.js",
        "steg_mail_send/static/src/compose.js",
        "steg_mail_send/static/src/compose.xml",
    ]},
    "installable": True,
    "application": False,
}
