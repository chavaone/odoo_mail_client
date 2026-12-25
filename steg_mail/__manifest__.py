{
    "name": "STEG Mail",
    "summary": "Read-only IMAP mailbox index and secure message consultation",
    "version": "18.0.0.1.0",
    "category": "Productivity",
    "author": "STEG",
    "license": "AGPL-3",
    "depends": ["base", "web", "mail"],
    "data": [
        "security/security.xml", "security/ir.model.access.csv",
        "views/mail_views.xml", "data/cron.xml",
    ],
    "application": True,
    "installable": True,
}
