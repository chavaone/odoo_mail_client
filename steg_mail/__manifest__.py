{
    "name": "STEG Mail",
    "summary": "Read-only IMAP mail client with conversations, search and attachments",
    "version": "18.0.0.8.0",
    "category": "Productivity",
    "author": "STEG",
    "license": "AGPL-3",
    "depends": ["base", "web", "mail"],
    "external_dependencies": {"python": ["cryptography"]},
    "data": [
        "security/security.xml", "security/ir.model.access.csv",
        "views/mail_views.xml", "data/cron.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "steg_mail/static/src/advanced_search.js",
            "steg_mail/static/src/advanced_search.xml",
            "steg_mail/static/src/collaboration.js",
            "steg_mail/static/src/collaboration.xml",
            "steg_mail/static/src/attachment_preview.js",
            "steg_mail/static/src/attachment_preview.xml",
            "steg_mail/static/src/mail_client.js",
            "steg_mail/static/src/mail_client.xml",
            "steg_mail/static/src/mail_client.scss",
        ],
    },
    "application": True,
    "installable": True,
}
