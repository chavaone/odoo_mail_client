{
    "name": "STEG Mail - Automatic Rules",
    "summary": "Prioritized inbox rules with safe IMAP actions, simulation and execution history",
    "version": "18.0.0.6.1",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail_send"],
    "data": ["security/ir.model.access.csv", "views/rule_views.xml", "data/cron.xml"],
    "installable": True,
    "application": False,
}
