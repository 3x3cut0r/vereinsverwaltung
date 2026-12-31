import json
from datetime import date
from hashlib import sha256
from pathlib import Path

from django import forms
from django.contrib.auth.models import User
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from config.access import roles_for
from config.club.import_mapping import CHOICES, Column, ImportRow, map_table
from config.club.import_records import lock_records, save_records, validate_records
from config.club.import_tables import read_table


class ImportForm(forms.Form):
    source = forms.CharField(label="Quellkennung", max_length=100)
    cutover = forms.DateField(
        label="Umstiegsdatum", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    file = forms.FileField(label="Datei (CSV, XLS oder XLSX)")


@sensitive_variables()
def _review(
    request: HttpRequest,
    source: str,
    cutover: date,
    file_hash: str,
    columns: list[Column],
    rows: list[ImportRow],
    conflicts: list[str],
) -> str:
    conflicts.extend(validate_records(rows, source, cutover))
    if conflicts:
        return ""
    payload = [
        request.user.pk,
        request.session.session_key,
        source,
        cutover.isoformat(),
        file_hash,
        [column.selected for column in columns],
        [(row.fingerprint, row.existing, row.references) for row in rows],
    ]
    return sha256(json.dumps(payload).encode()).hexdigest()


@never_cache
@sensitive_post_parameters()
@sensitive_variables()
@require_http_methods(["GET", "POST"])
def member_import(request: HttpRequest) -> HttpResponse:
    actor = request.user
    if not isinstance(actor, User) or "importer" not in roles_for(actor):
        raise PermissionDenied
    form = ImportForm(request.POST, request.FILES) if request.method == "POST" else ImportForm()
    errors: list[str] = []
    context: dict[str, object] = {
        "form": form,
        "choices": CHOICES.items(),
        "conflicts": errors,
        "token": "",
        "imported": request.session.pop("imported_count", None),
    }
    if form.is_valid():
        data = form.cleaned_data
        file = data["file"]
        source, cutover = data["source"], data["cutover"]
        signer = signing.TimestampSigner(salt="club.member-import.v1")
        try:
            if list(request.FILES) != ["file"] or len(request.FILES.getlist("file")) != 1:
                raise ValidationError("Bitte genau eine Datei auswählen.")
            content = file.read(1024 * 1024 + 1)
            table = read_table(file.name, content)
            columns, rows, mapping_errors = map_table(table, request.POST)
            context.update(columns=columns, rows=rows)
            errors.extend(mapping_errors)
            file_hash = Path(file.name).suffix.lower() + sha256(content).hexdigest()
            action = request.POST.get("action")
            if not errors and action == "preview":
                digest = _review(request, source, cutover, file_hash, columns, rows, errors)
                if digest:
                    context["token"] = signer.sign(digest)
            elif not errors and action == "confirm" and request.POST.get("confirm") == "on":
                expected = signer.unsign(request.POST.get("token", ""), max_age=900)
                if expected != _review(request, source, cutover, file_hash, columns, rows, errors):
                    raise ValidationError("Vorschau stimmt nicht überein. Bitte erneut prüfen.")
                with transaction.atomic():
                    lock_records()
                    digest = _review(request, source, cutover, file_hash, columns, rows, errors)
                    if not digest or digest != expected:
                        raise ValidationError("Daten geändert. Bitte erneut prüfen.")
                    count = save_records(rows, source, cutover, actor)
                request.session["imported_count"] = count
                return redirect("member_import")
            elif not errors:
                errors.append("Bitte die Vorschau prüfen und ausdrücklich bestätigen.")
        except signing.BadSignature:
            errors.append("Vorschau ungültig oder abgelaufen. Bitte erneut prüfen.")
        except ValidationError as error:
            errors.extend(error.messages)
        except IntegrityError, OperationalError:
            errors.append("Import abgebrochen. Bitte den Datenbestand erneut prüfen.")
    return render(request, "imports.html", context)
