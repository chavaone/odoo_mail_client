from . import models


def post_init_hook(env):
    # No hard dependency on accounting, expenses or calendar.
    Policy = env["steg.mail.document.policy"].sudo()
    for name in ("account.move", "hr.expense", "calendar.event"):
        if name in env and "message_ids" in env[name]._fields and hasattr(env[name], "message_post"):
            model = env["ir.model"].sudo().search([("model", "=", name)], limit=1)
            if model and not Policy.with_context(active_test=False).search_count([("model_id", "=", model.id)]):
                Policy.create({"model_id": model.id})
