from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0007_demo_provenance")]
    operations = [
        migrations.CreateModel(
            name="ContractPolicy",
            fields=[
                ("id", models.IntegerField(default=1, primary_key=True, serialize=False)),
                ("enabled", models.BooleanField(default=False)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(pk=1), name="club_contractpolicy_singleton"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Contract",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[("family", "Familienvertrag"), ("individual", "Einzelvertrag")],
                        max_length=10,
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        "club.department", on_delete=models.PROTECT, null=True, blank=True
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(kind__in=("family", "individual")),
                        name="club_contract_valid_kind",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ContractMember",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("contract", models.ForeignKey("club.contract", on_delete=models.PROTECT)),
                ("member", models.ForeignKey("club.member", on_delete=models.PROTECT)),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("child", "Kind"),
                            ("partner", "Partner/Partnerin"),
                            ("parent", "Elternteil"),
                            ("unknown", "Unbekannt"),
                            ("individual", "Einzelmitglied"),
                        ],
                        max_length=10,
                    ),
                ),
                ("start", models.DateField()),
                ("end", models.DateField(blank=True, null=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            role__in=("child", "partner", "parent", "unknown", "individual")
                        ),
                        name="club_contractmember_valid_role",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                        name="club_contractmember_valid_dates",
                    ),
                    models.UniqueConstraint(
                        fields=["contract", "member", "start"],
                        name="club_contractmember_unique_start",
                    ),
                    models.UniqueConstraint(
                        fields=["contract", "member"],
                        condition=models.Q(end__isnull=True),
                        name="club_contractmember_one_open",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="PayerAssignment",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("contract", models.ForeignKey("club.contract", on_delete=models.PROTECT)),
                ("person", models.ForeignKey("club.person", on_delete=models.PROTECT)),
                ("start", models.DateField()),
                ("end", models.DateField(blank=True, null=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                        name="club_payerassignment_valid_dates",
                    ),
                    models.UniqueConstraint(
                        fields=["contract", "start"], name="club_payerassignment_unique_start"
                    ),
                    models.UniqueConstraint(
                        fields=["contract"],
                        condition=models.Q(end__isnull=True),
                        name="club_payerassignment_one_open",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Mandate",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("payer", models.ForeignKey("club.payerassignment", on_delete=models.PROTECT)),
                ("reference", models.CharField(max_length=100, unique=True)),
                ("payer_name", models.CharField(max_length=512, editable=False)),
                ("signed", models.DateField()),
                ("start", models.DateField()),
                ("end", models.DateField(blank=True, null=True)),
                ("revoked", models.BooleanField(default=False)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(signed__lte=models.F("start")),
                        name="club_mandate_valid_signature",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                        name="club_mandate_valid_dates",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(revoked=False) | models.Q(end__isnull=False),
                        name="club_mandate_revoked_has_end",
                    ),
                    models.UniqueConstraint(
                        fields=["payer", "start"], name="club_mandate_unique_start"
                    ),
                    models.UniqueConstraint(
                        fields=["payer"],
                        condition=models.Q(end__isnull=True),
                        name="club_mandate_one_open",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION club_check_contractmember_overlap() RETURNS trigger
                LANGUAGE plpgsql AS $$
                DECLARE scope_id bigint;
                BEGIN
                    -- Write row versions so stale snapshots abort rather than miss conflicts.
                    UPDATE club_contract SET department_id = department_id
                    WHERE id = NEW.contract_id RETURNING department_id INTO scope_id;
                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Vertrag fehlt.' USING ERRCODE = 'foreign_key_violation';
                    END IF;

                    UPDATE club_member SET revision = revision WHERE id = NEW.member_id;
                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Mitglied fehlt.' USING ERRCODE = 'foreign_key_violation';
                    END IF;

                    IF EXISTS (
                        SELECT 1 FROM club_contractmember AS assignment
                        JOIN club_contract AS contract ON contract.id = assignment.contract_id
                        WHERE assignment.member_id = NEW.member_id
                          AND assignment.id <> NEW.id
                          AND contract.department_id IS NOT DISTINCT FROM scope_id
                          AND (assignment."end" IS NULL OR NEW.start <= assignment."end")
                          AND (NEW."end" IS NULL OR assignment.start <= NEW."end")
                    ) THEN
                        RAISE EXCEPTION 'Vertragszuordnungen dürfen sich nicht überschneiden.'
                            USING ERRCODE = 'exclusion_violation',
                                  CONSTRAINT = 'club_contractmember_no_overlap';
                    END IF;
                    RETURN NULL;
                END;
                $$;

                CREATE TRIGGER club_contractmember_no_overlap
                AFTER INSERT OR UPDATE OF member_id, contract_id, start, "end"
                ON club_contractmember FOR EACH ROW
                EXECUTE FUNCTION club_check_contractmember_overlap();

                CREATE FUNCTION club_guard_contract_scope() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF TG_OP = 'UPDATE' THEN
                        IF NEW.id = OLD.id
                           AND NEW.department_id IS NOT DISTINCT FROM OLD.department_id THEN
                            RETURN NULL;
                        END IF;
                    END IF;
                    IF EXISTS (SELECT 1 FROM club_contractmember WHERE contract_id = OLD.id) THEN
                        RAISE EXCEPTION 'Der Geltungsbereich eines zugeordneten Vertrags ist fest.'
                            USING ERRCODE = 'check_violation',
                                  CONSTRAINT = 'club_contract_scope_locked';
                    END IF;
                    RETURN NULL;
                END;
                $$;

                CREATE TRIGGER club_contract_scope_locked
                AFTER UPDATE OF id, department_id OR DELETE ON club_contract FOR EACH ROW
                EXECUTE FUNCTION club_guard_contract_scope();
            """,
            reverse_sql="""
                DROP TRIGGER club_contract_scope_locked ON club_contract;
                DROP FUNCTION club_guard_contract_scope();
                DROP TRIGGER club_contractmember_no_overlap ON club_contractmember;
                DROP FUNCTION club_check_contractmember_overlap();
            """,
        ),
    ]
