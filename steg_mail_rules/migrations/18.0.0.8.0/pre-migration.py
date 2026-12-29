def migrate(cr, version):
    # v0.7 allowed a single arrival job per location. v0.8 keeps exactly one
    # arrival plus one explicitly requested historical run per rule/location.
    cr.execute("ALTER TABLE steg_mail_rule_job DROP CONSTRAINT IF EXISTS steg_mail_rule_job_one_arrival")
