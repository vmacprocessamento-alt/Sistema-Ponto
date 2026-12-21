import asyncio
import io
import itertools
import os
import sys
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

from work_schedule_rules import (
    DEFAULT_INTERN_WORK_SCHEDULE,
    is_start_within_schedule,
    time_on_day,
    validate_work_schedule,
)


def _import_main():
    """Importa o main.py para testar as regras puras dele.

    O fastapi_mail so serve para mandar e-mail e costuma faltar na maquina de
    desenvolvimento; sem ele, entra um stub minimo. Faltando outra dependencia
    (fastapi, pydantic...), os testes que usam o main sao pulados.
    """
    try:
        import main
        return main
    except ImportError as exc:
        if exc.name != "fastapi_mail":
            return None
    stub = types.ModuleType("fastapi_mail")

    class _Any:
        def __init__(self, *args, **kwargs):
            pass

    stub.FastMail = stub.MessageSchema = stub.ConnectionConfig = _Any
    stub.MessageType = types.SimpleNamespace(plain="plain", html="html")
    sys.modules["fastapi_mail"] = stub
    try:
        import main
        return main
    except ImportError:
        return None


main = _import_main()
needs_main = unittest.skipIf(main is None, "dependencias do main.py ausentes")


# GPS de uma batida em Cuiaba (MT).
CUIABA = {"latitude": -15.6, "longitude": -56.1}


def _call(result):
    """Chama o endpoint como o FastAPI: os que so fazem trabalho bloqueante sao
    `def` (rodam fora do event loop); os que esperam HTTP sao `async def`."""
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


class WorkScheduleRulesTest(unittest.TestCase):
    def setUp(self):
        self.schedule = validate_work_schedule(DEFAULT_INTERN_WORK_SCHEDULE)
        self.timezone = ZoneInfo("America/Sao_Paulo")

    def at(self, hour: int, minute: int) -> datetime:
        return datetime(2026, 7, 17, hour, minute, tzinfo=self.timezone)

    def test_start_window_boundaries_are_inclusive(self):
        self.assertTrue(is_start_within_schedule(self.at(13, 25), self.schedule))
        self.assertTrue(is_start_within_schedule(self.at(19, 25), self.schedule))

    def test_start_outside_window_is_blocked(self):
        self.assertFalse(is_start_within_schedule(self.at(13, 24), self.schedule))
        self.assertFalse(is_start_within_schedule(self.at(19, 26), self.schedule))

    def test_weekend_start_always_requires_approval(self):
        saturday = datetime(2026, 7, 18, 13, 30, tzinfo=self.timezone)
        sunday = datetime(2026, 7, 19, 13, 30, tzinfo=self.timezone)
        self.assertFalse(is_start_within_schedule(saturday, self.schedule))
        self.assertFalse(is_start_within_schedule(sunday, self.schedule))

    def test_default_overtime_threshold_is_1935(self):
        threshold = time_on_day(
            self.at(18, 0).date(),
            self.schedule["overtime_prompt_after"],
            self.schedule["timezone"],
        )
        self.assertEqual(threshold, self.at(19, 35))

    def test_invalid_schedule_is_rejected(self):
        with self.assertRaises(Exception):
            validate_work_schedule({"shift_start": "25:00"})

    def test_single_digit_hours_are_zero_padded(self):
        # Como texto "9:30" > "13:30"; sem normalizar, um turno valido da
        # manha era recusado como "inicio depois do fim".
        schedule = validate_work_schedule({
            "shift_start": "9:30",
            "shift_end": "13:30",
            "start_allowed_from": "9:25",
            "start_allowed_until": "13:25",
            "overtime_prompt_after": "13:35",
        })
        self.assertEqual(schedule["shift_start"], "09:30")
        self.assertEqual(schedule["start_allowed_from"], "09:25")
        self.assertEqual(schedule["shift_end"], "13:30")

    def test_padded_comparison_rejects_inverted_shift(self):
        # Como texto "14:00" < "9:00" e o turno invertido passava.
        with self.assertRaisesRegex(ValueError, "inicio do turno"):
            validate_work_schedule({
                "shift_start": "14:00",
                "shift_end": "9:00",
                "overtime_prompt_after": "9:05",
            })


@needs_main
class HolidayKeysTest(unittest.TestCase):
    def data(self, holidays, start=None, end=None, month="10", year="2026"):
        return main.ExportData(
            employee_name="Teste",
            employee_role="intern",
            month=month,
            year=year,
            is_campo=False,
            daily_records=[],
            holidays=holidays,
            period_start=start,
            period_end=end,
        )

    def test_calendar_month_uses_day_of_month(self):
        keys = main.holiday_date_keys(self.data([12]))
        self.assertEqual(keys, {"2026-10-12"})

    def test_custom_period_does_not_mark_position_in_period(self):
        # 29/09..28/10: o 15o dia do periodo e 13/10, que nao e feriado.
        keys = main.holiday_date_keys(
            self.data([12, 15], "2026-09-29T00:00:00", "2026-10-28T23:59:59")
        )
        self.assertEqual(keys, {"2026-10-12", "2026-10-15"})

    def test_custom_period_matches_day_in_first_month(self):
        keys = main.holiday_date_keys(
            self.data([30], "2026-09-29T00:00:00", "2026-10-28T23:59:59")
        )
        self.assertEqual(keys, {"2026-09-30"})

    def test_holiday_keys_reach_intern_payroll(self):
        record = main.ExportRecord(date="2026-10-12", check_in="13:30", check_out="19:30")
        keys = main.holiday_date_keys(self.data([12]))
        payroll = main.classify_estag_payroll(record, date(2026, 10, 12), keys, None)
        self.assertEqual(payroll["100"], 360)

    def test_day_after_period_uses_national_calendar(self):
        # Dezembro: o "1" digitado seria 01/12; 01/01 vem do calendario.
        keys = main.holiday_date_keys(self.data([25], month="12"))
        self.assertEqual(keys, {"2026-12-25", "2027-01-01"})
        record = main.ExportRecord(
            date="2026-12-31", check_in="19:30", check_out="20:00", break_start="21:00", break_end="07:00"
        )
        payroll = main.classify_estag_payroll(record, date(2026, 12, 31), keys, None)
        self.assertEqual(payroll["100"], 540)
        self.assertEqual(payroll["normal"], 90)
        # Abril: 01/05.
        self.assertIn("2026-05-01", main.holiday_date_keys(self.data([], month="04")))
        # 29/02..28/03/2024: o dia seguinte e a Sexta-feira Santa.
        keys = main.holiday_date_keys(
            self.data([], "2024-02-29T00:00:00", "2024-03-28T23:59:59", month="03", year="2024")
        )
        self.assertEqual(keys, {"2024-03-29"})
        # Dia seguinte comum nao entra.
        self.assertEqual(main.holiday_date_keys(self.data([])), set())

    def test_national_holiday_calendar(self):
        self.assertTrue(main.is_national_holiday(date(2026, 4, 3)))  # Pascoa 05/04/2026
        self.assertTrue(main.is_national_holiday(date(2024, 11, 20)))
        self.assertFalse(main.is_national_holiday(date(2023, 11, 20)))
        self.assertFalse(main.is_national_holiday(date(2026, 10, 15)))


@needs_main
class InternSaturdayPayrollTest(unittest.TestCase):
    saturday = date(2026, 10, 17)

    def classify(self, check_in, check_out, **rules):
        record = main.ExportRecord(date=self.saturday.isoformat(), check_in=check_in, check_out=check_out)
        return main.classify_estag_payroll(record, self.saturday, set(), main.EstagRules(**rules))

    def test_saturday_night_goes_to_100_and_rest_to_50(self):
        payroll = self.classify("18:00", "23:30")
        self.assertEqual(payroll["100"], 90)
        self.assertEqual(payroll["50"], 240)
        self.assertEqual(payroll["normal"] + payroll["extras"], 0)

    def test_saturday_without_night_rule_is_all_50(self):
        payroll = self.classify("18:00", "23:30", night_100=False)
        self.assertEqual(payroll["50"], 330)
        self.assertEqual(payroll["100"], 0)

    def test_saturday_daytime_is_all_50(self):
        payroll = self.classify("08:00", "12:00")
        self.assertEqual(payroll["50"], 240)
        self.assertEqual(payroll["100"], 0)

    def test_saturday_without_50_follows_weekday_rule(self):
        payroll = self.classify("18:00", "23:30", saturday_50=False)
        self.assertEqual(payroll["100"], 90)
        self.assertEqual(payroll["normal"], 240)
        self.assertEqual(payroll["50"], 0)


@needs_main
class InternPayrollAcrossMidnightTest(unittest.TestCase):
    def classify(self, day, holidays=(), **columns):
        record = main.ExportRecord(date=day.isoformat(), **columns)
        return main.classify_estag_payroll(record, day, set(holidays), None)

    def test_saturday_night_into_sunday(self):
        # Como o app: domingo 05-07 e 100%, nao 50% pela data da linha.
        payroll = self.classify(
            date(2026, 10, 17), check_in="19:30", check_out="20:00", break_start="21:00", break_end="07:00"
        )
        self.assertEqual(payroll["50"], 90)
        self.assertEqual(payroll["100"], 540)
        self.assertEqual(payroll["normal"] + payroll["extras"], 0)

    def test_friday_night_into_saturday(self):
        payroll = self.classify(
            date(2026, 10, 16), check_in="19:30", check_out="20:00", break_start="21:00", break_end="07:00"
        )
        self.assertEqual(payroll["normal"], 90)
        self.assertEqual(payroll["100"], 420)
        self.assertEqual(payroll["50"], 120)

    def test_night_into_holiday(self):
        payroll = self.classify(
            date(2026, 11, 19),
            holidays={"2026-11-20"},
            check_in="19:30",
            check_out="20:00",
            break_start="21:00",
            break_end="07:00",
        )
        self.assertEqual(payroll["100"], 540)
        self.assertEqual(payroll["normal"], 90)

    def test_pairs_after_midnight_are_next_day(self):
        payroll = self.classify(
            date(2026, 10, 17),
            check_in="19:30",
            check_out="23:00",
            break_start="00:00",
            break_end="03:00",
            entry_3="04:00",
            exit_3="07:00",
        )
        self.assertEqual(payroll["50"], 150)
        self.assertEqual(payroll["100"], 420)

    def test_entry_rounded_to_next_midnight_uses_start_date(self):
        # Entrada sabado 23:50 arredondada para domingo 00:00: o app manda a
        # linha de sabado com start_date de domingo.
        payroll = self.classify(
            date(2026, 10, 17), check_in="00:00", check_out="07:00", start_date="2026-10-18"
        )
        self.assertEqual(payroll["100"], 420)
        self.assertEqual(payroll["50"], 0)
        # Sem start_date (ou fora do dia da linha e do seguinte), a data da linha.
        payroll = self.classify(date(2026, 10, 17), check_in="00:00", check_out="07:00")
        self.assertEqual(payroll["50"], 120)
        payroll = self.classify(
            date(2026, 10, 17), check_in="00:00", check_out="07:00", start_date="2026-10-25"
        )
        self.assertEqual(payroll["50"], 120)

    def test_html_intern_uses_period_holidays(self):
        record = main.ExportRecord(
            date="2026-11-19", check_in="19:30", check_out="20:00", break_start="21:00", break_end="07:00"
        )
        vals = main.classify_html_day(record, True, date(2026, 11, 19), False, None, {"2026-11-20"})
        self.assertEqual(vals["he100"], 540)


@needs_main
class OpenShiftStartTest(unittest.TestCase):
    def test_gestor_batch_night_is_closed(self):
        # Lote do gestor: saida 07:00 e entrada 19:30 na mesma data.
        records = [
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00", "created_by_admin": True},
            {"id": "in", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00", "created_by_admin": True},
        ]
        self.assertIsNone(main._open_shift_start(records))

    def test_app_check_in_after_gestor_exit_stays_open(self):
        records = [
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00", "created_by_admin": True},
            {"id": "in", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00"},
        ]
        self.assertEqual(main._open_shift_start(records)["id"], "in")

    def test_gestor_check_in_without_batch_exit_stays_open(self):
        records = [
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00"},
            {"id": "in", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00", "created_by_admin": True},
        ]
        self.assertEqual(main._open_shift_start(records)["id"], "in")

    def test_batch_night_on_day_with_app_shift_is_closed(self):
        records = [
            {"id": "nout", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00", "created_by_admin": True},
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-15T08:01:00"},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-15T17:02:00"},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00", "created_by_admin": True},
        ]
        self.assertIsNone(main._open_shift_start(records))
        self.assertEqual(main._manual_night_exit_index(records, 3), 0)

    def test_batch_double_night_takes_exit_before_first_entry(self):
        manual = {"created_by_admin": True}
        records = [
            {"id": "nout", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00", **manual},
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-15T08:00:00", **manual},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-15T17:00:00", **manual},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00", **manual},
        ]
        self.assertEqual(main._manual_night_exit_index(records, 3), 0)
        self.assertIsNone(main._manual_night_exit_index(records, 1))
        self.assertIsNone(main._open_shift_start(records))

    def test_batch_night_exit_after_day_shift_start(self):
        # 06:50-16:00 do app e a noite 19:00-07:00 do lote na mesma data: a
        # saida 07:00 cai depois da entrada 06:50 e a 16:00 a substitui.
        manual = {"created_by_admin": True}
        records = [
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-14T06:50:00"},
            {"id": "nout", "record_type": "check_out", "timestamp": "2026-10-14T07:00:00", **manual},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-14T16:00:00"},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-14T19:00:00", **manual},
        ]
        self.assertEqual(main._manual_night_exit_index(records, 3), 1)
        self.assertIsNone(main._open_shift_start(records))
        # Tudo no lote: 06-15 e 19-07.
        batch = [
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-14T06:00:00.000", **manual},
            {"id": "nout", "record_type": "check_out", "timestamp": "2026-10-14T07:00:00.000", **manual},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-14T15:00:00.000", **manual},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-14T19:00:00.000", **manual},
        ]
        self.assertEqual(main._manual_night_exit_index(batch, 3), 1)
        self.assertIsNone(main._open_shift_start(batch))
        # A saida do gestor que nenhuma outra substitui fecha o turno do dia.
        day_exit = [
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-14T06:50:00"},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-14T16:00:00", **manual},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-14T19:00:00", **manual},
        ]
        self.assertIsNone(main._manual_night_exit_index(day_exit, 2))
        self.assertEqual(main._open_shift_start(day_exit)["id"], "nin")

    def test_batch_night_is_at_most_16_hours(self):
        # Entrada 08:00 do gestor no dia da saida 07:00 que corrige o
        # "Esqueci" da vespera: turno do dia aberto, nao noite de 23h.
        manual = {"created_by_admin": True}
        records = [
            {"id": "in15", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00"},
            {"id": "forgot_in15", "record_type": "check_out", "timestamp": "2026-10-15T19:30:01"},
            {"id": "fix", "record_type": "check_out", "timestamp": "2026-10-16T07:00:00", **manual},
            {"id": "in16", "record_type": "check_in", "timestamp": "2026-10-16T08:00:00", **manual},
        ]
        self.assertIsNone(main._manual_night_exit_index(records, 3))
        self.assertEqual(main._open_shift_start(records)["id"], "in16")


@needs_main
class BatchRealDatesTest(unittest.TestCase):
    """Lote novo do gestor: data real e batch_real_dates. Vale como o app; as
    regras da noite do lote ficam so para o lote antigo."""

    legacy = {"created_by_admin": True}
    batch = {"created_by_admin": True, "batch_real_dates": True}

    def test_is_legacy_batch(self):
        self.assertTrue(main._is_legacy_batch({**self.legacy}))
        self.assertTrue(main._is_legacy_batch({**self.legacy, "batch_real_dates": False}))
        self.assertFalse(main._is_legacy_batch({**self.batch}))
        self.assertFalse(main._is_legacy_batch({}))
        self.assertFalse(main._is_legacy_batch({"batch_real_dates": True}))

    def test_new_batch_night_closes_on_next_day(self):
        records = [
            {"id": "in", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00.000", **self.batch},
            {"id": "b1", "record_type": "break_start", "timestamp": "2026-10-16T02:00:00.000", **self.batch},
            {"id": "b2", "record_type": "break_end", "timestamp": "2026-10-16T03:00:00.000", **self.batch},
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-16T07:00:00.000", **self.batch},
        ]
        self.assertIsNone(main._manual_night_exit_index(records, 0))
        self.assertIsNone(main._open_shift_start(records))
        # So a entrada lancada: o turno fica aberto, como no app.
        self.assertEqual(main._open_shift_start(records[:1])["id"], "in")

    def test_flagged_pair_on_same_date_is_not_a_night(self):
        # Parece a noite do lote antigo, mas com a data real: saida solta e
        # entrada aberta.
        records = [
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00.000", **self.batch},
            {"id": "in", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00.000", **self.batch},
        ]
        self.assertIsNone(main._manual_night_exit_index(records, 1))
        self.assertEqual(main._open_shift_start(records)["id"], "in")
        # Mistura de lote antigo e novo tambem nao e noite.
        legacy_entry = [dict(records[0]), {**records[1], "batch_real_dates": None}]
        self.assertIsNone(main._manual_night_exit_index(legacy_entry, 1))
        self.assertEqual(main._open_shift_start(legacy_entry)["id"], "in")
        legacy_exit = [{**records[0], "batch_real_dates": None}, dict(records[1])]
        self.assertIsNone(main._manual_night_exit_index(legacy_exit, 1))
        self.assertEqual(main._open_shift_start(legacy_exit)["id"], "in")

    def test_new_batch_exit_fixes_forgotten_exit(self):
        records = [
            {"id": "in15", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00"},
            {"id": "forgot_in15", "record_type": "check_out", "timestamp": "2026-10-15T19:30:01"},
            {"id": "fix", "record_type": "check_out", "timestamp": "2026-10-16T07:00:00.000", **self.batch},
        ]
        self.assertIsNone(main._open_shift_start(records))

    def test_new_batch_exit_is_not_taken_by_legacy_night(self):
        # Transicao: 15/10 pelo lote novo (saida em 16/10) e 16/10 pelo lote
        # antigo (saida da manha e entrada 19:30 em 16/10).
        for legacy_exit, night_exit in (("06:30", 1), ("07:30", 2)):
            records = sorted([
                {"id": "in15", "record_type": "check_in", "timestamp": "2026-10-15T19:30:00.000", **self.batch},
                {"id": "out15", "record_type": "check_out", "timestamp": "2026-10-16T07:00:00.000", **self.batch},
                {"id": "out16", "record_type": "check_out", "timestamp": f"2026-10-16T{legacy_exit}:00.000", **self.legacy},
                {"id": "in16", "record_type": "check_in", "timestamp": "2026-10-16T19:30:00.000", **self.legacy},
            ], key=lambda item: item["timestamp"])
            self.assertEqual(main._manual_night_exit_index(records, 3), night_exit)
            self.assertIsNone(main._open_shift_start(records))

    def test_day_shift_and_new_batch_night_on_same_date(self):
        records = [
            {"id": "in1", "record_type": "check_in", "timestamp": "2026-10-14T06:50:00"},
            {"id": "out1", "record_type": "check_out", "timestamp": "2026-10-14T16:00:00"},
            {"id": "nin", "record_type": "check_in", "timestamp": "2026-10-14T19:00:00.000", **self.batch},
        ]
        # Sem a saida lancada ainda, a noite fica aberta.
        self.assertEqual(main._open_shift_start(records)["id"], "nin")
        records.append(
            {"id": "nout", "record_type": "check_out", "timestamp": "2026-10-15T07:00:00.000", **self.batch}
        )
        self.assertIsNone(main._open_shift_start(records))


@needs_main
class StartRequestExpiredTest(unittest.TestCase):
    def test_request_just_before_midnight_is_still_valid(self):
        self.assertFalse(main._start_request_expired(datetime(2026, 10, 15, 23, 55), datetime(2026, 10, 16, 0, 3)))

    def test_old_request_expires(self):
        self.assertTrue(main._start_request_expired(datetime(2026, 10, 15, 8, 0), datetime(2026, 10, 15, 21, 0)))
        self.assertFalse(main._start_request_expired(None, datetime(2026, 10, 15, 21, 0)))

    def test_retry_window(self):
        first = datetime(2026, 10, 17, 8, 0)
        self.assertTrue(main._is_start_request_retry(first, first + timedelta(minutes=15)))
        self.assertFalse(main._is_start_request_retry(first, first + timedelta(hours=7)))
        self.assertTrue(main._is_start_request_retry(None, first))


class _FakeSnapshot:
    def __init__(self, store, collection, doc_id):
        self._store = store
        self._collection = collection
        self.id = doc_id
        self.reference = _FakeDocument(store, collection, doc_id)

    @property
    def exists(self):
        return self.id in self._store.setdefault(self._collection, {})

    def to_dict(self):
        data = self._store.setdefault(self._collection, {}).get(self.id)
        return dict(data) if data is not None else None


class _FakeDocument:
    def __init__(self, store, collection, doc_id):
        self._store = store
        self._collection = collection
        self.id = doc_id

    def get(self, transaction=None):
        return _FakeSnapshot(self._store, self._collection, self.id)

    def set(self, data):
        self._store.setdefault(self._collection, {})[self.id] = dict(data)

    def create(self, data):
        if self.id in self._store.setdefault(self._collection, {}):
            raise main.AlreadyExists("documento ja existe")
        self.set(data)

    def update(self, data):
        self._store[self._collection][self.id].update(data)

    def delete(self):
        self._store.setdefault(self._collection, {}).pop(self.id, None)


class _FakeQuery:
    _ids = itertools.count(1)

    def __init__(self, store, collection, filters=()):
        self._store = store
        self._collection = collection
        self._filters = tuple(filters)

    def where(self, field, op, value):
        return _FakeQuery(self._store, self._collection, self._filters + ((field, op, value),))

    @staticmethod
    def _matches(doc_id, data, field, op, value):
        # "__name__" compara o id do documento (o valor e uma referencia).
        if field == "__name__":
            current, value = doc_id, value.id
        else:
            current = data.get(field)
        if op == "==":
            return current == value
        if current is None:
            return False
        return current <= value if op == "<=" else current >= value

    def stream(self):
        for doc_id, data in list(self._store.setdefault(self._collection, {}).items()):
            if all(self._matches(doc_id, data, *item) for item in self._filters):
                yield _FakeSnapshot(self._store, self._collection, doc_id)

    def document(self, doc_id=None):
        return _FakeDocument(self._store, self._collection, doc_id or f"auto{next(self._ids)}")


class _FakeTransaction:
    """Transacao de mentira: aplica na hora (os testes nao disputam escrita).
    Junto com firestore.transactional = lambda f: f no mock."""

    def get(self, ref):
        return ref.get()

    def update(self, ref, data):
        ref.update(data)

    def set(self, ref, data):
        ref.set(data)

    def delete(self, ref):
        ref.delete()


class _FakeDb:
    def __init__(self):
        self.store = {}

    def collection(self, name):
        return _FakeQuery(self.store, name)

    def transaction(self):
        return _FakeTransaction()


@needs_main
class SameTimestampOrderTest(unittest.TestCase):
    """Pontos no mesmo timestamp (o lote grava sem segundos) saem numa ordem
    fixa: fim da pausa, saida, entrada, inicio da pausa. Mesma ordem de
    compareRecords (frontend/lib/utils/shift_records.dart)."""

    batch = {"created_by_admin": True, "batch_real_dates": True}

    def test_sort_key_orders_types_at_same_timestamp(self):
        at = "2026-10-16T07:00:00.000"
        records = [
            {"id": "a", "record_type": "entry_3", "timestamp": at},
            {"id": "b", "record_type": "break_start", "timestamp": at},
            {"id": "c", "record_type": "check_in", "timestamp": at},
            {"id": "d", "record_type": "check_out", "timestamp": at},
            {"id": "e", "record_type": "exit_3", "timestamp": at},
            {"id": "f", "record_type": "break_end", "timestamp": at},
            {"id": "g", "record_type": "check_out", "timestamp": "2026-10-16T06:59:59.999"},
        ]
        expected = ["g", "e", "f", "d", "c", "a", "b"]
        for order in (records, list(reversed(records))):
            self.assertEqual([item["id"] for item in sorted(order, key=main._record_sort_key)], expected)

    def test_exit_and_next_entry_at_same_timestamp(self):
        # Noite 19:00-07:00 e dia a partir das 07:00 lancados no lote: a
        # saida da noite e a entrada do dia tem o mesmo timestamp. Com a
        # entrada primeiro, a saida fechava o dia e o turno aberto sumia.
        records = [
            {"id": "b", "user_id": "u1", "record_type": "check_in", "timestamp": "2026-10-16T07:00:00.000", **self.batch},
            {"id": "a", "user_id": "u1", "record_type": "check_out", "timestamp": "2026-10-16T07:00:00.000", **self.batch},
            {"id": "nin", "user_id": "u1", "record_type": "check_in", "timestamp": "2026-10-15T19:00:00.000", **self.batch},
        ]
        for order in (records, list(reversed(records))):
            db = _FakeDb()
            for record in order:
                db.store.setdefault("time_records", {})[record["id"]] = {
                    key: value for key, value in record.items() if key != "id"
                }
            ordered = main._user_records_sorted(db, "u1", lookback_days=0)
            self.assertEqual([item["id"] for item in ordered], ["nin", "a", "b"])
            self.assertEqual(main._open_shift_start(ordered)["id"], "b")

    def test_same_instant_with_and_without_fraction(self):
        # Saida do FECHAR PONTO gravada por este backend (isoformat sem a
        # fracao) e o fim da pausa do lote no mesmo horario: o tipo decide.
        exit_ = {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T19:30:00"}
        pause_end = {"id": "p2", "record_type": "exit_3", "timestamp": "2026-10-15T19:30:00.000", **self.batch}
        self.assertLess(main._record_sort_key(pause_end), main._record_sort_key(exit_))
        for order in ([exit_, pause_end], [pause_end, exit_]):
            self.assertEqual([item["id"] for item in main._sort_records(list(order))], ["p2", "out"])
        self.assertEqual(main._normalized_timestamp("2026-10-15T19:30"), "2026-10-15T19:30:00.000000")
        self.assertEqual(main._normalized_timestamp("2026-10-15T19:30:00.1234567"), "2026-10-15T19:30:00.123456")
        self.assertEqual(main._normalized_timestamp("invalido"), "invalido")


@needs_main
class BatchMinuteOrderTest(unittest.TestCase):
    """O ponto do lote (minuto cheio) no mesmo minuto de uma batida com
    segundos segue a ordem do tipo. Mesma regra de chronologicalOrder
    (frontend/lib/utils/shift_records.dart)."""

    batch = {"created_by_admin": True, "batch_real_dates": True}

    def punch(self, record_id, record_type, timestamp, user_id="u1", **extra):
        return {"id": record_id, "user_id": user_id, "record_type": record_type, "timestamp": timestamp, **extra}

    def lote(self, record_id, record_type, timestamp, user_id="u1"):
        return self.punch(record_id, record_type, timestamp, user_id, **self.batch)

    def assert_order(self, records, expected):
        for order in (records, list(reversed(records))):
            self.assertEqual([item["id"] for item in main._sort_records(list(order))], expected)

    def test_batch_entry_after_app_exit_in_same_minute(self):
        # Noite do app e dia do lote: a Entrada 07:00 do lote vinha antes da
        # Saida 07:00:14 e o turno do dia nao aparecia aberto.
        records = [
            self.punch("nin", "check_in", "2026-10-15T19:00:12.345000"),
            self.punch("nout", "check_out", "2026-10-16T07:00:14.512000"),
            self.lote("din", "check_in", "2026-10-16T07:00:00.000"),
        ]
        self.assert_order(records, ["nin", "nout", "din"])
        self.assertEqual(main._open_shift_start(main._sort_records(list(records)))["id"], "din")

    def test_batch_exit_before_app_entry_in_same_minute(self):
        records = [
            self.lote("nin", "check_in", "2026-10-15T19:00:00.000"),
            self.lote("nout", "check_out", "2026-10-16T07:00:00.000"),
            self.punch("din", "check_in", "2026-10-16T07:00:20.100000"),
        ]
        self.assert_order(records, ["nin", "nout", "din"])
        self.assertEqual(main._open_shift_start(main._sort_records(list(records)))["id"], "din")

    def test_batch_exit_after_app_pause_end_in_same_minute(self):
        records = [
            self.punch("in", "check_in", "2026-10-15T19:30:12"),
            self.punch("b1", "break_start", "2026-10-16T03:00:05"),
            self.punch("b2", "break_end", "2026-10-16T07:00:20"),
            self.lote("out", "check_out", "2026-10-16T07:00:00.000"),
            self.lote("p2", "exit_3", "2026-10-16T07:00:00.000"),
        ]
        self.assert_order(records, ["in", "b1", "p2", "b2", "out"])

    def test_other_user_in_same_minute_does_not_move_batch(self):
        records = [
            self.punch("other", "check_out", "2026-10-16T07:00:14", user_id="u2"),
            self.lote("din", "check_in", "2026-10-16T07:00:00.000"),
            self.punch("mine", "check_in", "2026-10-16T07:00:30"),
        ]
        self.assert_order(records, ["din", "other", "mine"])

    def test_forgotten_exit_stays_after_its_entry(self):
        records = [
            self.punch("in", "check_in", "2026-10-15T08:00:05"),
            self.punch("forgot_in", "check_out", "2026-10-15T08:00:06"),
            self.lote("p1", "break_start", "2026-10-15T08:00:00.000"),
        ]
        self.assert_order(records, ["in", "forgot_in", "p1"])

    def test_legacy_and_batch_points_follow_type_order(self):
        records = [
            self.lote("b", "check_in", "2026-10-16T07:00:00.000"),
            self.punch("l", "check_out", "2026-10-16T07:00:00.000", created_by_admin=True),
            self.lote("p", "break_end", "2026-10-16T07:00:00.000"),
        ]
        self.assert_order(records, ["p", "l", "b"])

    def test_offline_exit_ignores_batch_entry_later_in_same_minute(self):
        # Saida da noite batida offline as 07:00:14 e a Entrada 07:00 do lote
        # para o turno do dia: no momento da saida, o turno aberto e a noite.
        records = main._sort_records([
            self.punch("nin", "check_in", "2026-10-15T19:00:12.345000"),
            self.lote("din", "check_in", "2026-10-16T07:00:00.000"),
        ])
        before = main._records_before_punch(records, {
            "user_id": "u1", "record_type": "check_out", "timestamp": "2026-10-16T07:00:14.512000",
        })
        self.assertEqual([item["id"] for item in before], ["nin"])
        self.assertEqual(main._open_shift_start(before)["id"], "nin")
        later = main._records_before_punch(records, {
            "user_id": "u1", "record_type": "check_out", "timestamp": "2026-10-16T15:00:00",
        })
        self.assertEqual([item["id"] for item in later], ["nin", "din"])

    def test_offline_punch_keeps_record_of_same_instant_and_type(self):
        records = main._sort_records([
            self.punch("in", "check_in", "2026-10-15T08:00:00.000"),
            self.punch("out", "check_out", "2026-10-15T17:00:00"),
            self.punch("later", "check_in", "2026-10-15T19:00:00.000"),
        ])
        before = main._records_before_punch(records, {
            "user_id": "u1", "record_type": "check_out", "timestamp": "2026-10-15T17:00:00.000",
        })
        self.assertEqual([item["id"] for item in before], ["in", "out"])

    def test_offline_intern_exit_uses_night_shift_for_overtime(self):
        # Estagiario: a saida da noite batida offline as 07:00:14 chega
        # depois da Entrada 07:00 do lote (turno do dia). A hora extra e a do
        # turno da noite; pelo texto do horario, o turno aberto era o do dia
        # e a saida passava sem a liberacao.
        db = _FakeDb()
        user = {"id": "u1", "role": "intern", "name": "Estagiario", "email": "e@x"}
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        night = today - timedelta(days=2)
        morning = today - timedelta(days=1)
        records = [
            self.punch("nin", "check_in", f"{night.isoformat()}T19:00:12.345000"),
            self.lote("din", "check_in", f"{morning.isoformat()}T07:00:00.000"),
        ]
        for record in records:
            db.store.setdefault("time_records", {})[record["id"]] = {
                key: value for key, value in record.items() if key != "id"
            }
        payload = main.SchedulePunchRequest(
            record_type="check_out",
            timestamp=f"{morning.isoformat()}T07:00:14.512000",
            offline=True,
        )
        result = _call(main.schedule_controlled_punch_endpoint(payload, user))
        self.assertEqual(result["status"], "approval_required")
        self.assertEqual(result["request_type"], "overtime")


@needs_main
class StaleStartRequestTest(unittest.TestCase):
    """Pedido de entrada pendente de horas atras nao engole o novo, e liberar o
    antigo nao abre o turno na hora dele."""

    user = {"id": "u1", "role": "intern", "name": "Estagiario", "email": "e@x"}
    admin = {"id": "g1", "role": "manager", "name": "Gestor"}

    def setUp(self):
        self.db = _FakeDb()
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
            mock.patch.object(main, "_is_start_within_schedule", return_value=False),
            mock.patch.object(main, "_send_user_push", lambda *args, **kwargs: None),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None, microsecond=0)
        self.day_key = self.now.date().isoformat()

    def add_request(self, doc_id, attempted, status="pending"):
        self.db.store.setdefault("work_schedule_approval_requests", {})[doc_id] = {
            "user_id": "u1",
            "request_type": "start_exception",
            "status": status,
            "attempted_at": attempted.isoformat(),
            "day_key": self.day_key,
            "created_at": attempted.isoformat(),
            "notes": "antes",
        }

    def ask(self):
        payload = main.ScheduleApprovalCreateRequest(
            request_type="start_exception", attempted_at=self.now.isoformat(), notes="de novo"
        )
        return _call(main.create_schedule_approval_request_endpoint(payload, self.user))

    def approve(self, request_id):
        payload = main.ScheduleApprovalDecisionRequest(reason="ok")
        return _call(main.approve_schedule_request_endpoint(request_id, payload, self.admin))

    def test_old_pending_request_is_superseded_by_new_attempt(self):
        self.add_request("old", self.now - timedelta(hours=7))
        response = self.ask()
        self.assertEqual(response["status"], "created")
        requests = self.db.store["work_schedule_approval_requests"]
        self.assertEqual(requests["old"]["status"], "superseded")
        # O gestor ve a hora do primeiro pedido no novo.
        self.assertEqual(
            response["request"]["previous_attempted_at"],
            (self.now - timedelta(hours=7)).isoformat(),
        )
        with self.assertRaises(main.HTTPException) as ctx:
            self.approve("old")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertNotIn("approval_old", self.db.store.get("time_records", {}))

    def test_retry_of_same_attempt_reuses_pending_request(self):
        self.add_request("recent", self.now - timedelta(minutes=5))
        response = self.ask()
        self.assertEqual(response["status"], "existing")
        self.assertEqual(response["request"]["id"], "recent")

    def test_approve_refuses_request_with_newer_attempt(self):
        # Dois pendentes (modo compativel nao marca o antigo).
        self.add_request("old", self.now - timedelta(hours=7))
        self.add_request("new", self.now)
        with self.assertRaises(main.HTTPException) as ctx:
            self.approve("old")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self.approve("new")["status"], "approved")
        self.assertEqual(
            self.db.store["time_records"]["approval_new"]["timestamp"], self.now.isoformat()
        )


@needs_main
class FirestoreProfileReadTest(unittest.TestCase):
    """Falha do Firestore na leitura do perfil nao e falta de permissao."""

    def read_with_status(self, status):
        class Response:
            status_code = status

            def json(self):
                return {"fields": {}}

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, *args, **kwargs):
                return Response()

        with mock.patch.dict(os.environ, {"FIREBASE_PROJECT_ID": "p"}), \
                mock.patch.object(main, "_http_client", Client):
            return asyncio.run(main.get_firestore_document_with_user_token("users", "u1", "t"))

    def status_of(self, status):
        with self.assertRaises(main.HTTPException) as ctx:
            self.read_with_status(status)
        return ctx.exception.status_code

    def test_server_error_is_503(self):
        self.assertEqual(self.status_of(503), 503)
        self.assertEqual(self.status_of(500), 503)

    def test_permission_error_is_403(self):
        self.assertEqual(self.status_of(403), 403)
        self.assertEqual(self.status_of(401), 403)

    def test_ok_and_not_found(self):
        self.assertEqual(self.read_with_status(200), {})
        self.assertIsNone(self.read_with_status(404))


@needs_main
class ShiftDayTest(unittest.TestCase):
    today = date(2026, 10, 16)

    def test_accepts_recent_day(self):
        self.assertEqual(main._parse_shift_day("2026-10-15", self.today), date(2026, 10, 15))
        self.assertEqual(main._parse_shift_day("2026-10-02", self.today), date(2026, 10, 2))

    def test_rejects_invalid_future_or_old_day(self):
        for value in (None, "", "15/10/2026", "2026-10-17", "2026-10-01", "2026-13-01", "20261015"):
            self.assertIsNone(main._parse_shift_day(value, self.today), value)


@needs_main
class ReusableApprovalCheckInTest(unittest.TestCase):
    request = {"day_key": "2026-10-15", "attempted_at": "2026-10-15T21:00:00"}

    def records(self, *items):
        return [dict(item) for item in items]

    def test_reuses_check_in_of_same_request(self):
        records = self.records(
            {"id": "approval_r1", "record_type": "check_in", "timestamp": "2026-10-15T21:00:00",
             "schedule_approval_request_id": "r1"},
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T22:00:00"},
        )
        found = main._reusable_approval_check_in(records, "r1", self.request, None)
        self.assertEqual(found["id"], "approval_r1")

    def test_reuses_other_request_while_shift_is_open(self):
        records = self.records(
            {"id": "approval_r0", "record_type": "check_in", "timestamp": "2026-10-15T20:58:00",
             "schedule_approval_request_id": "r0"},
        )
        open_shift = main._open_shift_start(records)
        found = main._reusable_approval_check_in(records, "r1", self.request, open_shift)
        self.assertEqual(found["id"], "approval_r0")

    def test_reuses_other_request_when_asked_before_its_check_out(self):
        records = self.records(
            {"id": "approval_r0", "record_type": "check_in", "timestamp": "2026-10-15T20:58:00",
             "schedule_approval_request_id": "r0"},
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T23:00:00"},
        )
        found = main._reusable_approval_check_in(records, "r1", self.request, None)
        self.assertEqual(found["id"], "approval_r0")

    def test_new_entry_after_closed_shift_is_not_reused(self):
        records = self.records(
            {"id": "approval_r0", "record_type": "check_in", "timestamp": "2026-10-15T07:00:00",
             "schedule_approval_request_id": "r0"},
            {"id": "out", "record_type": "check_out", "timestamp": "2026-10-15T12:00:00"},
        )
        self.assertIsNone(main._reusable_approval_check_in(records, "r1", self.request, None))


@needs_main
class ExcelExportTest(unittest.TestCase):
    signature_texts = {
        "M8": "Assinaturas",
        "M21": "Assinatura do Funcionário",
        "M29": "Assinatura do Responsável",
        "M33": "Horas trabalhadas no mês",
    }

    def generate(self, **overrides):
        import openpyxl

        values = {
            "employee_name": "Teste",
            "employee_role": "employee",
            "month": "10",
            "year": "2026",
            "is_campo": True,
            "daily_records": [],
        }
        values.update(overrides)
        try:
            path = main.generate_excel_file(main.ExportData(**values))
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        self.addCleanup(os.unlink, path)
        # Da memoria: no Windows o openpyxl segura o arquivo aberto mesmo depois
        # do close() e o unlink da limpeza falhava (so no teste).
        with open(path, "rb") as handle:
            workbook = openpyxl.load_workbook(io.BytesIO(handle.read()))
        self.addCleanup(workbook.close)
        return workbook.active

    def assert_signature_block(self, ws):
        for coord, text in self.signature_texts.items():
            self.assertEqual(ws[coord].value, text, coord)
        self.assertTrue(str(ws["M10"].value).startswith("Declaro que as informações"))
        self.assertEqual(ws["N34"].value, "=SUM(I9:I39)")
        self.assertEqual(ws["N34"].number_format, "[h]:mm")
        self.assertEqual(ws["I40"].value, "=SUM(I9:I39)")

    def test_campo_calendar_month(self):
        ws = self.generate(daily_records=[
            {"date": "2026-10-01", "check_in": "08:00", "check_out": "12:00"},
        ])
        self.assertEqual((ws["A9"].value, ws["B9"].value), ("01", "Qui"))
        self.assertEqual((ws["A11"].value, ws["B11"].value), ("03", "Sáb"))
        self.assertEqual((ws["A39"].value, ws["B39"].value), ("31", "Sáb"))
        self.assertEqual(ws["C9"].value, "08:00")
        self.assertEqual(ws["C6"].value, "Aux. Geral")
        self.assert_signature_block(ws)
        self.assertEqual(ws.print_area, "'Folha de Ponto'!$A$1:$P$39")
        self.assertLess(ws.column_dimensions["A"].width, main.EXCEL_CUSTOM_DAY_WIDTH)

    def test_intern_custom_period(self):
        ws = self.generate(
            employee_role="intern",
            is_campo=False,
            period_start="2026-09-29T00:00:00",
            period_end="2026-10-28T23:59:59",
            daily_records=[{"date": "2026-10-28", "check_in": "13:30", "check_out": "19:30"}],
        )
        self.assertEqual((ws["A9"].value, ws["B9"].value), ("29/09", "Ter"))
        # "29/09" nao cabe na largura do modelo.
        self.assertGreaterEqual(ws.column_dimensions["A"].width, main.EXCEL_CUSTOM_DAY_WIDTH)
        self.assertEqual((ws["A38"].value, ws["B38"].value), ("28/10", "Qua"))
        self.assertEqual(ws["C38"].value, "13:30")
        # 30 dias: a 31a linha fica vazia, sem formula.
        self.assertIsNone(ws["A39"].value)
        self.assertIsNone(ws["B39"].value)
        self.assertIsNone(ws["I39"].value)
        self.assertEqual(ws["B41"].value, "Normais")
        self.assert_signature_block(ws)
        self.assertEqual(ws.print_area, "'Folha de Ponto'!$A$1:$P$44")

    @staticmethod
    def intern_november(extended=3):
        """Fechamento 29/10 a 28/11/2026 (feriados 02/11 e 20/11: 120h
        esperadas). Faltou em 13/11 e repos ficando ate 21:30 (2h a mais) em
        [extended] dias."""
        start = date(2026, 10, 29)
        workdays = [
            start + timedelta(days=i)
            for i in range(31)
            if (start + timedelta(days=i)).weekday() < 5
            and (start + timedelta(days=i)) not in (date(2026, 11, 2), date(2026, 11, 20), date(2026, 11, 13))
        ]
        return [
            {"date": day.isoformat(), "check_in": "13:30",
             "check_out": "21:30" if index < extended else "19:30"}
            for index, day in enumerate(workdays)
        ]

    def test_intern_month_compensates_before_extras(self):
        # 01/12/2026: a hora a mais repoe a falta do mes antes de virar extra.
        # Pelo limite de 6h por dia eram 114h normais e 6h extras.
        period = {"period_start": "2026-10-29T00:00:00", "period_end": "2026-11-28T23:59:59",
                  "holidays": [2, 20], "employee_role": "intern", "is_campo": False}
        def hours(cell):
            # O openpyxl le o formato [h]:mm como timedelta.
            return cell.value.total_seconds() / 3600

        ws = self.generate(daily_records=self.intern_november(), **period)
        self.assertAlmostEqual(hours(ws["B42"]), 120)
        self.assertAlmostEqual(hours(ws["C42"]), 0)
        # Passou das 120h: so o que passou e extra.
        ws = self.generate(daily_records=self.intern_november(extended=4), **period)
        self.assertAlmostEqual(hours(ws["B42"]), 120)
        self.assertAlmostEqual(hours(ws["C42"]), 2)

    def test_intern_html_compensates_in_day_order(self):
        data = main.ExportData(
            employee_name="Yan", employee_role="intern", month="11", year="2026", is_campo=False,
            period_start="2026-10-29T00:00:00", period_end="2026-11-28T23:59:59",
            holidays=[2, 20], daily_records=self.intern_november(extended=4),
        )
        panel, summary = main.build_employee_html(data, "p1", True)
        self.assertEqual(summary["normal"], 120 * 60)
        self.assertEqual(summary["extra_contract"], 120)
        self.assertIn("depois de fechar as 120:00 do mes", panel)

    def test_exit_at_midnight_is_written_as_received(self):
        # MOD(D-C,1) ja conta a saida 00:00; trocar por 23:59 perdia 1 min.
        ws = self.generate(daily_records=[
            {"date": "2026-10-02", "check_in": "14:00", "check_out": "00:00"},
            {"date": "2026-10-03", "check_in": "19:30", "check_out": "00:00",
             "break_start": "01:00", "break_end": "07:00",
             "entry_3": "08:00", "exit_3": "00:00"},
        ])
        self.assertEqual(ws["D10"].value, "00:00")
        self.assertEqual(ws["D11"].value, "00:00")
        self.assertEqual(ws["H11"].value, "00:00")

    def test_month_without_dedicated_template(self):
        # Fevereiro de 2027 nao tinha modelo proprio: o modelo unico serve.
        ws = self.generate(month="02", year="2027")
        self.assertEqual((ws["A9"].value, ws["B9"].value), ("01", "Seg"))
        self.assertEqual((ws["A36"].value, ws["B36"].value), ("28", "Dom"))
        self.assertIsNone(ws["A37"].value)
        self.assertIsNone(ws["I37"].value)
        self.assert_signature_block(ws)


@needs_main
class DailyEntryTest(unittest.TestCase):
    """Modo diaria: uma diaria por pessoa por dia, pelo relogio do servidor."""

    user = {"id": "u1", "role": "employee", "name": "Diarista", "daily_mode": True}

    def setUp(self):
        self.db = _FakeDb()
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = main._local_now().replace(microsecond=0)

    def add(self, user=None, **payload):
        return _call(main.create_daily_entry_endpoint(
            main.DailyEntryRequest(**payload), user or self.user,
        ))

    def entries(self):
        return self.db.store.get("daily_entries", {})

    def test_only_daily_mode_users(self):
        for user in ({**self.user, "daily_mode": False}, {"id": "u2", "role": "employee"}):
            with self.assertRaises(main.HTTPException) as ctx:
                self.add(user)
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.entries(), {})

    def test_one_entry_per_day(self):
        first = self.add()
        self.assertEqual(first["status"], "created")
        today = self.now.date().isoformat()
        self.assertEqual(first["date"], today)
        self.assertEqual(list(self.entries()), [f"u1_{today}"])
        # A hora mandada pelo app nao vale fora do offline: o dia e o do servidor.
        second = self.add(timestamp="2020-01-01T08:00:00")
        self.assertEqual(second["status"], "existing")
        self.assertEqual(second["registered_at"], first["registered_at"])
        self.assertEqual(len(self.entries()), 1)

    def test_offline_entry_counts_on_the_tap_day(self):
        yesterday = self.now - timedelta(days=1)
        response = self.add(offline=True, timestamp=yesterday.isoformat())
        self.assertEqual(response["status"], "created")
        self.assertEqual(response["date"], yesterday.date().isoformat())
        self.assertTrue(response["synced_from_offline"])
        # Reenvio da fila: a mesma diaria.
        self.assertEqual(self.add(offline=True, timestamp=yesterday.isoformat())["status"], "existing")

    def test_offline_entry_outside_window_is_refused(self):
        for at in (self.now - timedelta(days=8), self.now + timedelta(hours=1), None):
            with self.assertRaises(main.HTTPException) as ctx:
                self.add(offline=True, timestamp=at.isoformat() if at else None)
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.entries(), {})

    def test_list_reads_only_the_period_of_the_user(self):
        store = self.db.store.setdefault("daily_entries", {})
        for user_id, day in (("u1", "2026-09-28"), ("u1", "2026-10-01"), ("u1", "2026-10-15"),
                             ("u1", "2026-10-29"), ("u2", "2026-10-02")):
            store[f"{user_id}_{day}"] = {"user_id": user_id, "date": day}

        def listing(user, **params):
            return _call(main.list_daily_entries_endpoint(user=user, **params))["entries"]

        own = listing(self.user, start="2026-09-29", end="2026-10-28")
        self.assertEqual([entry["date"] for entry in own], ["2026-10-01", "2026-10-15"])
        admin = {"id": "a1", "role": "admin"}
        other = listing(admin, start="2026-09-29", end="2026-10-28", user_id="u2")
        self.assertEqual([entry["id"] for entry in other], ["u2_2026-10-02"])
        for params in ({"user_id": "u2"}, {"start": "2026-10-28", "end": "2026-10-01"},
                       {"start": "2026-10-xx"}):
            with self.assertRaises(main.HTTPException):
                listing(self.user, **{"start": "2026-10-01", "end": "2026-10-28", **params})


@needs_main
class AdminDailyEntryTest(unittest.TestCase):
    """Admin lanca e apaga diarias, com motivo e auditoria."""

    admin = {"id": "a1", "role": "admin", "name": "Admin", "email": "a@x"}

    def setUp(self):
        self.db = _FakeDb()
        self.db.store["users"] = {"u1": {"name": "Diarista", "role": "employee", "daily_mode": True}}
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.today = main._local_now().date()

    def add(self, day, admin=None, user_id="u1", reason="esqueceu de marcar"):
        payload = main.AdminDailyEntryCreateRequest(user_id=user_id, date=day.isoformat(), reason=reason)
        return _call(main.admin_create_daily_entry_endpoint(payload, admin or self.admin))

    def delete(self, entry_id, admin=None, reason="marcou por engano"):
        payload = main.AdminDailyEntryDeleteRequest(reason=reason)
        return _call(main.admin_delete_daily_entry_endpoint(entry_id, payload, admin or self.admin))

    def status_of(self, call, *args, **kwargs):
        with self.assertRaises(main.HTTPException) as ctx:
            call(*args, **kwargs)
        return ctx.exception.status_code

    def audits(self):
        return list(self.db.store.get("system_audits", {}).values())

    def test_admin_adds_past_day_once(self):
        day = self.today - timedelta(days=3)
        response = self.add(day)
        entry_id = f"u1_{day.isoformat()}"
        self.assertEqual(response["id"], entry_id)
        stored = self.db.store["daily_entries"][entry_id]
        self.assertTrue(stored["created_by_admin"])
        self.assertEqual((stored["user_name"], stored["admin_reason"]), ("Diarista", "esqueceu de marcar"))
        self.assertEqual(self.audits()[0]["action"], "admin_add_daily_entry")
        # O mesmo dia de novo: ja existe.
        self.assertEqual(self.status_of(self.add, day), 409)

    def test_add_refuses_future_unknown_user_blank_reason_and_manager(self):
        self.assertEqual(self.status_of(self.add, self.today + timedelta(days=1)), 400)
        self.assertEqual(self.status_of(self.add, self.today, user_id="nao-existe"), 404)
        self.assertEqual(self.status_of(self.add, self.today, reason="  "), 400)
        manager = {"id": "g1", "role": "manager", "name": "Gestor"}
        self.assertEqual(self.status_of(self.add, self.today, admin=manager), 403)
        self.assertNotIn("daily_entries", {k for k, v in self.db.store.items() if v})

    def test_admin_deletes_with_audit(self):
        self.add(self.today)
        entry_id = f"u1_{self.today.isoformat()}"
        self.assertEqual(self.delete(entry_id)["status"], "deleted")
        self.assertNotIn(entry_id, self.db.store["daily_entries"])
        audit = self.audits()[-1]
        self.assertEqual((audit["action"], audit["reason"]), ("admin_delete_daily_entry", "marcou por engano"))
        self.assertEqual(audit["entry"]["id"], entry_id)
        self.assertEqual(self.status_of(self.delete, entry_id), 404)

    def test_delete_needs_admin_and_reason(self):
        self.add(self.today)
        entry_id = f"u1_{self.today.isoformat()}"
        manager = {"id": "g1", "role": "manager", "name": "Gestor"}
        self.assertEqual(self.status_of(self.delete, entry_id, admin=manager), 403)
        self.assertEqual(self.status_of(self.delete, entry_id, reason=""), 400)
        self.assertIn(entry_id, self.db.store["daily_entries"])


@needs_main
class DailyStandardDayTest(unittest.TestCase):
    """Dia padrao da diaria. Os mesmos casos estao em
    frontend/test/daily_entries_test.dart: a Dash e a folha dao o mesmo horario."""

    cases = [
        ("Diarista Teste", date(2026, 10, 1), 8, [("08:00", "12:00"), ("13:00", "17:00")]),
        ("José Ação", date(2026, 10, 17), 8, [("08:00", "12:00"), ("13:15", "17:15")]),
        ("José Ação", date(2026, 10, 18), 7.5, [("08:30", "12:30"), ("13:45", "17:15")]),
        ("Ana", date(2026, 10, 19), 4, [("08:30", "12:30")]),
    ]

    def test_reference_days(self):
        for name, day, hours, expected in self.cases:
            sessions = main.daily_standard_sessions(name, day, hours)
            self.assertEqual(
                [(start.strftime("%H:%M"), end.strftime("%H:%M")) for start, end in sessions],
                expected, (name, day),
            )


@needs_main
class DailyModeExportTest(unittest.TestCase):
    """Exportacao do modo diaria: aba com os dias e a folha padrao."""

    def data(self, **overrides):
        values = {
            "employee_name": "Diarista Teste",
            "employee_role": "employee",
            "month": "10",
            "year": "2026",
            "is_campo": True,
            "daily_records": [],
            "daily_mode": True,
            # 30/09 fica fora do mes; a data repetida conta uma vez.
            "daily_dates": ["2026-10-05", "2026-10-01", "2026-10-05", "2026-09-30", "2026-10-18"],
            "daily_hours": 8.0,
        }
        values.update(overrides)
        return main.ExportData(**values)

    def workbook(self, **overrides):
        import openpyxl

        try:
            path = main.generate_excel_file(self.data(**overrides))
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        self.addCleanup(os.unlink, path)
        # Da memoria: no Windows o openpyxl segura o arquivo aberto mesmo depois
        # do close() e o unlink da limpeza falhava (so no teste).
        with open(path, "rb") as handle:
            workbook = openpyxl.load_workbook(io.BytesIO(handle.read()))
        self.addCleanup(workbook.close)
        return workbook

    def test_standard_day_on_each_daily_entry(self):
        records = main.daily_mode_records(self.data())
        self.assertEqual([record.date for record in records], ["2026-10-01", "2026-10-05", "2026-10-18"])
        for record in records:
            self.assertIn(record.check_in, ("08:00", "08:30"))
            pair = main.ExportRecord(date=record.date, check_in=record.check_in, check_out=record.check_out,
                                     break_start=record.break_start, break_end=record.break_end)
            self.assertEqual(main.session_minutes(pair), 480)
        # Mesmo nome e mesma data: mesmos horarios em toda exportacao.
        again = main.daily_mode_records(self.data())
        self.assertEqual([r.model_dump() for r in records], [r.model_dump() for r in again])

    def test_short_or_invalid_daily_hours(self):
        short = main.daily_mode_records(self.data(daily_hours=4))
        self.assertTrue(all(r.break_start is None and main.session_minutes(r) == 240 for r in short))
        for hours in (None, 0, 30):
            default = main.daily_mode_records(self.data(daily_hours=hours))
            self.assertTrue(all(main.session_minutes(r) == 480 for r in default))

    def test_excel_has_daily_sheet_and_timesheet(self):
        workbook = self.workbook()
        self.assertEqual(workbook.sheetnames, ["Diárias", "Folha de Ponto"])
        daily = workbook["Diárias"]
        timesheet = workbook["Folha de Ponto"]
        self.assertEqual(workbook.active.title, "Diárias")
        self.assertTrue(daily.sheet_view.tabSelected)
        self.assertFalse(timesheet.sheet_view.tabSelected)

        self.assertEqual(daily["A3"].value, "Colaborador: Diarista Teste")
        self.assertEqual(daily["A4"].value, "Função: Aux. Geral")
        self.assertEqual(daily["A5"].value, "Período: Outubro/2026")
        rows = [
            (daily.cell(row=r, column=1).value, daily.cell(row=r, column=2).value.date(),
             daily.cell(row=r, column=3).value)
            for r in range(8, 11)
        ]
        self.assertEqual(rows, [
            (1, date(2026, 10, 1), "Quinta-feira"),
            (2, date(2026, 10, 5), "Segunda-feira"),
            (3, date(2026, 10, 18), "Domingo"),
        ])
        self.assertEqual((daily["A12"].value, daily["C12"].value), ("Total de diárias", 3))
        self.assertEqual(daily.print_area, "'Diárias'!$A$1:$C$12")

        # Folha padrao: horario nos dias com diaria (linha 9 = dia 01) e so neles.
        self.assertIn(timesheet["C9"].value, ("08:00", "08:30"))
        self.assertIsNotNone(timesheet["F9"].value)
        self.assertIn(timesheet["C13"].value, ("08:00", "08:30"))
        self.assertIn(timesheet["C26"].value, ("08:00", "08:30"))
        self.assertIsNone(timesheet["C10"].value)
        self.assertEqual(timesheet["N34"].value, "=SUM(I9:I39)")
        self.assertEqual(timesheet.print_area, "'Folha de Ponto'!$A$1:$P$39")

    def test_excel_without_entries(self):
        workbook = self.workbook(daily_dates=[])
        daily = workbook["Diárias"]
        self.assertEqual((daily["A9"].value, daily["C9"].value), ("Total de diárias", 0))
        self.assertIsNone(workbook["Folha de Ponto"]["C9"].value)

    def test_filename_and_html(self):
        data = self.data()
        self.assertEqual(main.excel_download_filename(data), "Folha_Ponto_Diarista Teste_10_diarias.xlsx")
        path = main.generate_batch_html_file([data])
        self.addCleanup(os.unlink, path)
        with open(path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn('<span class="badge diaria">Diária</span>', content)
        self.assertIn("Modo diaria - 3 diaria(s) no periodo", content)


@needs_main
class AdminDailyModeUpdateTest(unittest.TestCase):
    admin = {"id": "a1", "role": "admin", "name": "Admin", "email": "a@x"}

    def setUp(self):
        self.db = _FakeDb()
        self.db.store["users"] = {"u1": {"name": "Pessoa", "role": "employee", "daily_mode": True}}

        class AuthError(Exception):
            pass

        auth = types.SimpleNamespace(
            update_user=lambda *args, **kwargs: None,
            EmailAlreadyExistsError=AuthError,
            UserNotFoundError=AuthError,
        )
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
            mock.patch.object(main, "firebase_auth", auth),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def save(self, role="employee", **extra):
        payload = main.AdminUserUpdateRequest(
            name="Pessoa", email="p@x.com", role=role, job_title="Aux. Geral",
            daily_hours=8.0, cpf="", **extra,
        )
        _call(main.update_user_admin_endpoint("u1", payload, self.admin))
        return self.db.store["users"]["u1"]

    def test_daily_mode_is_saved(self):
        self.assertFalse(self.save(daily_mode=False)["daily_mode"])
        self.assertTrue(self.save(daily_mode=True)["daily_mode"])

    def test_old_app_without_field_keeps_it(self):
        self.assertTrue(self.save()["daily_mode"])

    def test_intern_never_in_daily_mode(self):
        self.assertFalse(self.save(role="intern", daily_mode=True)["daily_mode"])


# CPF valido de teste (digitos verificadores certos).
VALID_CPF = "52998224725"
# Senha temporaria fixa nos testes de login (a de verdade e aleatoria).
TEMP_PASSWORD = "73914628"


class _FakeAuth:
    """firebase_auth de mentira: contas por uid, com e-mail e senha."""

    class EmailAlreadyExistsError(Exception):
        pass

    class UserNotFoundError(Exception):
        pass

    def __init__(self):
        self.accounts = {}
        self._ids = itertools.count(1)

    def create_user(self, email, password, display_name=None):
        if any(account["email"] == email for account in self.accounts.values()):
            raise self.EmailAlreadyExistsError(email)
        uid = f"new{next(self._ids)}"
        self.accounts[uid] = {"email": email, "password": password, "disabled": False}
        return types.SimpleNamespace(uid=uid)

    def get_user(self, uid):
        if uid not in self.accounts:
            raise self.UserNotFoundError(uid)
        return types.SimpleNamespace(uid=uid, email=self.accounts[uid]["email"])

    def update_user(self, uid, **fields):
        if uid not in self.accounts:
            raise self.UserNotFoundError(uid)
        self.accounts[uid].update(fields)

    def delete_user(self, uid):
        self.accounts.pop(uid, None)


@needs_main
class CpfRulesTest(unittest.TestCase):
    def test_valid_and_invalid_cpf(self):
        self.assertTrue(main.is_valid_cpf(VALID_CPF))
        for value in ("52998224724", "11111111111", "5299822472", "", "abcdefghijk"):
            self.assertFalse(main.is_valid_cpf(value), value)
        self.assertEqual(main.cpf_digits("529.982.247-25"), VALID_CPF)
        self.assertEqual(main.format_cpf(VALID_CPF), "529.982.247-25")

    def test_login_emails(self):
        self.assertEqual(main._login_emails(" Ana@X.com ", VALID_CPF), ("ana@x.com", "ana@x.com"))
        self.assertEqual(
            main._login_emails("", VALID_CPF),
            ("", f"{VALID_CPF}@{main.CPF_LOGIN_EMAIL_DOMAIN}"),
        )
        for email, digits in (("sem-arroba", VALID_CPF), ("", "123")):
            with self.assertRaises(main.HTTPException):
                main._login_emails(email, digits)


@needs_main
class TemporaryPasswordTest(unittest.TestCase):
    """Norma da empresa: a senha do primeiro acesso e a 123456."""

    def test_senha_padrao(self):
        self.assertEqual(main._temporary_password(), "123456")


@needs_main
class DeviceTimeZoneTest(unittest.TestCase):
    """Celular fora do fuso de Brasilia (03/11/2026). Em Mato Grosso (UTC-4) a
    batida das 07:30 chegava como 07:30 de Brasilia, uma hora antes do relogio
    do servidor, e era recusada. Com o fuso do celular, passa e grava a hora
    local de onde foi batida."""

    MT = timezone(timedelta(hours=-4))
    employee = {"id": "u1", "role": "employee", "name": "Guilherme"}
    intern = {"id": "u2", "role": "intern", "name": "Estagiario"}

    def setUp(self):
        self.db = _FakeDb()
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
            mock.patch.object(main, "_create_user_notification", lambda *args, **kwargs: None),
            mock.patch.object(main, "_send_user_push", lambda *args, **kwargs: None),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ids = itertools.count(1)

    def mt_now(self):
        return datetime.now(self.MT).replace(tzinfo=None)

    def sp_now(self):
        return datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None)

    def punch(self, user=None, **fields):
        values = {"record_type": "check_in", "client_record_id": f"punch{next(self.ids):04d}", **CUIABA}
        values.update(fields)
        return _call(main.time_record_punch_endpoint(main.TimeRecordPunchRequest(**values), user or self.employee))

    def stored(self, doc_id):
        return self.db.store["time_records"][doc_id]

    def assert_near(self, value, expected, tolerance=timedelta(minutes=2)):
        moment = datetime.fromisoformat(value)
        self.assertLess(abs(moment - expected), tolerance, f"{value} longe de {expected}")

    def test_mt_online_punch_is_accepted_with_local_time(self):
        result = self.punch(timestamp=self.mt_now().isoformat(), utc_offset_minutes=-240, time_zone="America/Cuiaba")
        record = self.stored(result["id"])
        # Hora de parede de MT (07:30), nao a de Brasilia (08:30).
        self.assert_near(record["timestamp"], self.mt_now())
        self.assertEqual((record["utc_offset_minutes"], record["time_zone"]), (-240, "America/Cuiaba"))
        self.assertNotIn("device_timestamp", record)

    def test_old_app_without_time_zone_is_still_read_as_brasilia(self):
        # App de antes da correcao: sem o fuso, a hora de MT parece uma hora atrasada.
        with self.assertRaises(main.HTTPException) as ctx:
            self.punch(timestamp=self.mt_now().isoformat())
        self.assertEqual(ctx.exception.status_code, 400)
        # Em Brasilia nada muda, e o ponto nao ganha campos de fuso.
        result = self.punch(timestamp=self.sp_now().isoformat())
        record = self.stored(result["id"])
        self.assert_near(record["timestamp"], self.sp_now())
        self.assertNotIn("utc_offset_minutes", record)

    def test_offline_mt_punch_keeps_the_local_time_of_the_tap(self):
        tapped = self.mt_now() - timedelta(hours=2)
        result = self.punch(timestamp=tapped.isoformat(), offline=True, utc_offset_minutes=-240)
        record = self.stored(result["id"])
        self.assertEqual(record["timestamp"], tapped.isoformat())
        self.assertTrue(record["synced_from_offline"])
        self.assertIn(record["offline_delay_minutes"], range(119, 122))

    def test_time_zone_outside_brazil_is_refused(self):
        for offset in (60, -360, 0):
            with self.assertRaises(main.HTTPException) as ctx:
                self.punch(timestamp=self.sp_now().isoformat(), utc_offset_minutes=offset)
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertNotIn("time_records", {k: v for k, v in self.db.store.items() if v})

    def test_intern_entry_from_mt_is_stored_in_the_schedule_time_zone(self):
        with mock.patch.object(main, "_is_start_within_schedule", return_value=True):
            payload = main.SchedulePunchRequest(
                record_type="check_in", timestamp=self.mt_now().isoformat(),
                client_record_id="interno0001", utc_offset_minutes=-240, time_zone="America/Cuiaba",
                **CUIABA,
            )
            result = _call(main.schedule_controlled_punch_endpoint(payload, self.intern))
        self.assertEqual(result["status"], "created")
        record = self.stored("interno0001")
        # As regras de horario do estagiario sao no fuso do horario dele (Brasilia).
        self.assert_near(record["timestamp"], self.sp_now())
        self.assertEqual((record["utc_offset_minutes"], record["time_zone"]), (-180, "America/Sao_Paulo"))

    def add_break(self, doc_id, started, **zone):
        self.db.store.setdefault("time_records", {})[doc_id] = {
            "user_id": "u1", "record_type": "break_start", "timestamp": started.isoformat(), **zone,
        }

    def test_auto_close_measures_the_break_in_its_own_time_zone(self):
        # Pausa de MT aberta ha 2h30: em Brasilia pareceria 3h30 e fecharia cedo.
        self.add_break("pausa1", self.mt_now() - timedelta(hours=2, minutes=30), utc_offset_minutes=-240)
        self.assertTrue(main._run_auto_close_breaks())
        self.assertNotIn("autoclose_pausa1", self.db.store["time_records"])

        # Aberta ha 3h10 no fuso dela: fecha, e o retorno fica no mesmo fuso.
        started = self.mt_now() - timedelta(hours=3, minutes=10)
        self.add_break("pausa1", started, utc_offset_minutes=-240, time_zone="America/Cuiaba")
        self.assertTrue(main._run_auto_close_breaks())
        closed = self.stored("autoclose_pausa1")
        self.assertEqual(closed["timestamp"], (started + timedelta(hours=1)).isoformat())
        self.assertEqual((closed["utc_offset_minutes"], closed["time_zone"]), (-240, "America/Cuiaba"))

    def test_daily_entry_uses_the_local_day_and_time(self):
        user = {"id": "u3", "role": "employee", "name": "Diarista", "daily_mode": True}
        entry = _call(main.create_daily_entry_endpoint(
            main.DailyEntryRequest(utc_offset_minutes=-240, time_zone="America/Cuiaba"), user,
        ))
        self.assert_near(entry["registered_at"], self.mt_now())
        self.assertEqual(entry["date"], self.mt_now().date().isoformat())
        self.assertEqual(entry["utc_offset_minutes"], -240)
        # Offline: vale a hora do toque no fuso do celular.
        tapped = self.mt_now() - timedelta(days=1)
        offline = _call(main.create_daily_entry_endpoint(
            main.DailyEntryRequest(offline=True, timestamp=tapped.isoformat(), utc_offset_minutes=-240), user,
        ))
        self.assertEqual(offline["date"], tapped.date().isoformat())


@needs_main
class AdminTimeRecordTest(unittest.TestCase):
    """Admin corrige (horario, tipo) e apaga batidas erradas, com motivo e
    copia na auditoria (time_record_audits)."""

    admin = {"id": "a1", "role": "admin", "name": "Admin", "email": "a@x"}
    manager = {"id": "g1", "role": "manager", "name": "Gestor"}
    record = {
        "user_id": "u1", "record_type": "break_start",
        "timestamp": "2026-10-28T21:57:23.000000", "notes": "", "location": "App",
    }

    def setUp(self):
        self.db = _FakeDb()
        self.db.store["time_records"] = {"r1": dict(self.record)}
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(
                main, "firestore",
                types.SimpleNamespace(SERVER_TIMESTAMP="ts", transactional=lambda f: f),
            ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def edit(self, record_id="r1", admin=None, **fields):
        values = {"new_timestamp": "2026-10-28T21:57:23", "reason": "botao errado"}
        values.update(fields)
        payload = main.AdminTimeRecordUpdateRequest(**values)
        return _call(main.update_time_record_admin_endpoint(record_id, payload, admin or self.admin))

    def delete(self, record_id="r1", admin=None, reason="toque duplo"):
        payload = main.AdminTimeRecordDeleteRequest(reason=reason)
        return _call(main.delete_time_record_admin_endpoint(record_id, payload, admin or self.admin))

    def status_of(self, call, *args, **kwargs):
        with self.assertRaises(main.HTTPException) as ctx:
            call(*args, **kwargs)
        return ctx.exception.status_code

    def audits(self):
        return list(self.db.store.get("time_record_audits", {}).values())

    def test_edit_changes_type_and_time_with_audit(self):
        self.assertEqual(self.edit(new_record_type="check_out", new_timestamp="2026-10-28T22:10")["status"], "success")
        stored = self.db.store["time_records"]["r1"]
        self.assertEqual((stored["record_type"], stored["timestamp"]), ("check_out", "2026-10-28T22:10:00"))
        self.assertTrue(stored["edited_by_admin"])
        audit = self.audits()[0]
        self.assertEqual(
            (audit["action"], audit["old_record_type"], audit["new_record_type"], audit["old_timestamp"]),
            ("edit", "break_start", "check_out", "2026-10-28T21:57:23.000000"),
        )
        # Sem tipo novo, o tipo fica.
        self.edit(new_timestamp="2026-10-28T22:15")
        self.assertEqual(self.db.store["time_records"]["r1"]["record_type"], "check_out")

    def test_edit_refuses_bad_input(self):
        self.assertEqual(self.status_of(self.edit, new_record_type="almoco"), 400)
        self.assertEqual(self.status_of(self.edit, reason="  "), 400)
        self.assertEqual(self.status_of(self.edit, record_id="nao-existe"), 404)
        self.assertEqual(self.status_of(self.edit, admin=self.manager), 403)
        self.assertEqual(self.db.store["time_records"]["r1"], self.record)
        self.assertEqual(self.audits(), [])

    def test_delete_keeps_copy_in_audit(self):
        self.assertEqual(self.delete(), {"status": "deleted", "id": "r1"})
        self.assertNotIn("r1", self.db.store["time_records"])
        audit = self.audits()[0]
        self.assertEqual((audit["action"], audit["record_id"], audit["record_user_id"], audit["reason"]),
                         ("delete", "r1", "u1", "toque duplo"))
        self.assertEqual(audit["deleted_record"], {"id": "r1", **self.record})
        self.assertEqual((audit["admin_id"], audit["admin_name"]), ("a1", "Admin"))

    def test_delete_refuses_bad_input(self):
        self.assertEqual(self.status_of(self.delete, reason=""), 400)
        self.assertEqual(self.status_of(self.delete, record_id="nao-existe"), 404)
        self.assertEqual(self.status_of(self.delete, admin=self.manager), 403)
        self.assertIn("r1", self.db.store["time_records"])
        self.assertEqual(self.audits(), [])


@needs_main
class PasswordChangeGateTest(unittest.TestCase):
    """Com a troca de senha do primeiro acesso pendente, a API fecha para tudo
    menos a propria troca. Antes so a tela do app forcava a troca: com o CPF
    de um colega e a senha padrao dava para usar a API inteira."""

    def gate(self, dependency, profile):
        async def verify(token):
            return "u1"

        async def read_profile(collection, document_id, token):
            return dict(profile)

        with mock.patch.object(main, "verify_firebase_user_token", verify), \
                mock.patch.object(main, "get_firestore_document_with_user_token", read_profile):
            return asyncio.run(dependency(types.SimpleNamespace(credentials="t")))

    def test_pending_change_blocks_everything_but_the_change_itself(self):
        pending = {"role": "employee", "must_change_password": True}
        with self.assertRaises(main.HTTPException) as ctx:
            self.gate(main.require_authenticated_user, pending)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, main.PASSWORD_CHANGE_REQUIRED_DETAIL)
        self.assertEqual(ctx.exception.headers, {"X-Password-Change-Required": "1"})
        # Admin com troca pendente tambem fica de fora: require_admin_user
        # depende de require_authenticated_user, que e quem barra.
        with self.assertRaises(main.HTTPException):
            self.gate(main.require_authenticated_user, {**pending, "role": "admin"})
        # /me/password continua aberto para quem precisa criar a senha.
        user = self.gate(main.require_user_pending_password_change, pending)
        self.assertEqual((user["id"], user["must_change_password"]), ("u1", True))

    def test_without_pending_change_passes(self):
        for profile in ({"role": "employee"}, {"role": "employee", "must_change_password": False}):
            user = self.gate(main.require_authenticated_user, profile)
            self.assertEqual(user["id"], "u1")
            self.assertEqual(user["_id_token"], "t")

    def test_missing_profile_is_403(self):
        async def verify(token):
            return "u1"

        async def no_profile(collection, document_id, token):
            return None

        with mock.patch.object(main, "verify_firebase_user_token", verify), \
                mock.patch.object(main, "get_firestore_document_with_user_token", no_profile), \
                self.assertRaises(main.HTTPException) as ctx:
            asyncio.run(main.require_authenticated_user(types.SimpleNamespace(credentials="t")))
        self.assertEqual(ctx.exception.status_code, 403)


@needs_main
class CpfAccessTest(unittest.TestCase):
    """Login por CPF, cadastro pelo admin e troca de senha no primeiro acesso."""

    admin = {"id": "a1", "role": "admin", "name": "Admin", "email": "a@x"}

    def setUp(self):
        self.db = _FakeDb()
        self.auth = _FakeAuth()
        self.passwords_ok = {}
        # O SERVER_TIMESTAMP gravado: a hora de agora, como o Admin SDK le.
        self.ts = datetime.now(timezone.utc)
        main._login_failures.clear()
        main._cpf_digits_backfilled.clear()
        patcher = mock.patch.object(main, "_temporary_password", lambda: TEMP_PASSWORD)
        patcher.start()
        self.addCleanup(patcher.stop)

        async def check_password(email, password):
            account = next(a for a in self.auth.accounts.values() if a["email"] == email)
            if account.get("disabled"):
                return "disabled"
            return "ok" if account["password"] == password else "invalid"

        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP=self.ts)),
            mock.patch.object(main, "firebase_auth", self.auth),
            mock.patch.object(main, "_check_firebase_password", check_password),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(main._login_failures.clear)

    def create(self, admin=None, **fields):
        payload = main.AdminUserCreateRequest(**{"name": "Pessoa Nova", "cpf": "529.982.247-25", **fields})
        return _call(main.create_user_admin_endpoint(payload, admin or self.admin))

    def login(self, cpf, password, ip="1.2.3.4"):
        request = types.SimpleNamespace(headers={"x-real-ip": ip}, client=None)
        return _call(main.cpf_login_endpoint(main.CpfLoginRequest(cpf=cpf, password=password), request))

    def status_of(self, call, *args, **kwargs):
        with self.assertRaises(main.HTTPException) as ctx:
            call(*args, **kwargs)
        return ctx.exception.status_code, ctx.exception.detail

    def test_admin_creates_user_with_temporary_password(self):
        response = self.create(daily_mode=True)
        uid = response["id"]
        self.assertEqual((response["cpf"], response["temporary_password"]), ("529.982.247-25", TEMP_PASSWORD))
        self.assertEqual(response["default_password"], TEMP_PASSWORD)  # nome antigo, app antigo
        profile = self.db.store["users"][uid]
        self.assertTrue(profile["must_change_password"])
        self.assertTrue(profile["daily_mode"])
        self.assertEqual((profile["email"], profile["cpf_digits"], profile["job_title"]), ("", VALID_CPF, "Aux. Geral"))
        # Sem e-mail, a conta usa o interno do CPF.
        self.assertEqual(self.auth.accounts[uid]["email"], f"{VALID_CPF}@{main.CPF_LOGIN_EMAIL_DOMAIN}")
        self.assertEqual(self.auth.accounts[uid]["password"], TEMP_PASSWORD)

    def test_create_refuses_duplicate_invalid_cpf_and_manager(self):
        self.create()
        self.assertEqual(self.status_of(self.create, cpf="52998224725")[0], 409)
        self.assertEqual(self.status_of(self.create, cpf="12345678900")[0], 400)
        manager = {"id": "g1", "role": "manager", "name": "Gestor"}
        self.assertEqual(self.status_of(self.create, admin=manager, cpf="11144477735")[0], 403)
        self.assertEqual(len(self.auth.accounts), 1)

    def test_login_by_cpf_in_any_format(self):
        uid = self.create(email="pessoa@x.com")["id"]
        self.assertEqual(self.login("52998224725", TEMP_PASSWORD), {"email": "pessoa@x.com"})
        # Cadastro antigo gravava "529.982.247.25".
        self.db.store["users"][uid]["cpf"] = "529.982.247.25"
        self.assertEqual(self.login("529.982.247-25", TEMP_PASSWORD), {"email": "pessoa@x.com"})

    def test_wrong_password_and_unknown_cpf_look_the_same(self):
        self.create()
        wrong = self.status_of(self.login, VALID_CPF, "errada")
        unknown = self.status_of(self.login, "11144477735", TEMP_PASSWORD)
        self.assertEqual(wrong, unknown)
        self.assertEqual(wrong[0], 401)

    def test_disabled_and_duplicate(self):
        uid = self.create()["id"]
        self.auth.accounts[uid]["disabled"] = True
        self.assertEqual(self.status_of(self.login, VALID_CPF, TEMP_PASSWORD)[0], 403)
        # Todo caminho grava cpf_digits (backend e o plano B do app).
        self.db.store["users"]["outro"] = {"cpf": VALID_CPF, "cpf_digits": main.cpf_digits(VALID_CPF)}
        self.assertEqual(self.status_of(self.login, VALID_CPF, TEMP_PASSWORD)[0], 409)

    def test_duplicate_in_old_record_without_cpf_digits(self):
        # Cadastro antigo, de antes do cpf_digits, ja no banco quando o servidor sobe.
        self.create()
        self.db.store["users"]["antigo"] = {"cpf": VALID_CPF}
        main._cpf_digits_backfilled.clear()
        self.assertEqual(self.status_of(self.login, VALID_CPF, TEMP_PASSWORD)[0], 409)

    def test_too_many_failures_block_for_a_while(self):
        self.create()
        for _ in range(main._LOGIN_MAX_FAILURES):
            self.status_of(self.login, VALID_CPF, "errada")
        # Bloqueado mesmo com a senha certa, e de outro aparelho (por CPF).
        self.assertEqual(self.status_of(self.login, VALID_CPF, TEMP_PASSWORD, ip="9.9.9.9")[0], 429)

    def test_login_outcome_is_noted_on_the_user(self):
        # 19/11/2026: a aba Usuarios mostra a senha errada sem abrir o log.
        uid = self.create()["id"]
        for _ in range(2):
            self.status_of(self.login, VALID_CPF, "errada")
        profile = self.db.store["users"][uid]
        self.assertEqual((profile["login_failed_reason"], profile["login_failed_count"]), ("senha incorreta", 2))
        self.login(VALID_CPF, TEMP_PASSWORD)
        profile = self.db.store["users"][uid]
        self.assertEqual((profile["last_login_at"], profile["login_failed_count"]), (self.ts, 0))
        self.auth.accounts[uid]["disabled"] = True
        self.status_of(self.login, VALID_CPF, TEMP_PASSWORD)
        self.assertEqual(self.db.store["users"][uid]["login_failed_reason"], "conta desativada")

    def help(self, cpf, ip="1.2.3.4"):
        request = types.SimpleNamespace(headers={"x-real-ip": ip}, client=None)
        return main.password_help_endpoint(main.PasswordHelpRequest(cpf=cpf), request)

    def test_password_help_notifies_admins_once_an_hour(self):
        main._password_help_requests.clear()
        self.addCleanup(main._password_help_requests.clear)
        uid = self.create(name="Guilherme")["id"]
        self.db.store["users"]["adm1"] = {"name": "Rodrigo", "role": "admin"}
        self.db.store["users"]["ger1"] = {"name": "Gestor", "role": "manager"}
        pushes = []
        with mock.patch.object(main, "_send_user_push", lambda uid_, *args, **kwargs: pushes.append(uid_)):
            reply = self.help("529.982.247-25")
            self.assertEqual(reply, main._PASSWORD_HELP_REPLY)
            self.assertEqual(self.db.store["users"][uid]["password_help_requested_at"], self.ts)
            [note] = self.db.store["user_notifications"].values()
            self.assertEqual((note["user_id"], note["type"], note["request_id"]), ("adm1", "password_help", uid))
            self.assertIn("Guilherme", note["body"])
            self.assertEqual(pushes, ["adm1"])
            # CPF sem cadastro: mesma resposta, nada gravado.
            self.assertEqual(self.help("11144477735"), main._PASSWORD_HELP_REPLY)
            # Ate 3 pedidos por hora do mesmo CPF.
            for _ in range(3):
                self.help(VALID_CPF, ip="5.5.5.5")
            self.assertEqual(len(self.db.store["user_notifications"]), 3)
        with self.assertRaises(main.HTTPException):
            self.help("123")

    def test_admin_resets_password_with_one_tap(self):
        uid = self.create()["id"]
        self.db.store["users"][uid].update({"must_change_password": False, "password_help_requested_at": "ts"})
        self.auth.accounts[uid]["password"] = "outra123"
        result = main.reset_user_password_endpoint(uid, self.admin)
        self.assertEqual(result["temporary_password"], TEMP_PASSWORD)
        self.assertEqual(self.auth.accounts[uid]["password"], TEMP_PASSWORD)
        profile = self.db.store["users"][uid]
        self.assertTrue(profile["must_change_password"])
        self.assertIsNone(profile["password_help_requested_at"])
        manager = {"id": "g1", "role": "manager", "name": "Gestor"}
        self.assertEqual(self.status_of(main.reset_user_password_endpoint, uid, manager)[0], 403)
        self.assertEqual(self.status_of(main.reset_user_password_endpoint, "naoexiste", self.admin)[0], 404)

    def test_login_context_is_stored(self):
        uid = self.create()["id"]
        user = {"id": uid, **self.db.store["users"][uid]}
        payload = main.LoginContextReport(reason="session_lost", device="Android · Chrome", standalone=True,
                                          storage_persisted=False, app_version="0.12")
        main.report_login_context_endpoint(payload, user)
        profile = self.db.store["users"][uid]
        self.assertEqual((profile["last_login_reason"], profile["last_login_storage_persisted"]), ("session_lost", False))
        [event] = self.db.store["login_events"].values()
        self.assertEqual((event["user_id"], event["app_version"]), (uid, "0.12"))
        bad = main.LoginContextReport(reason="qualquer")
        self.assertEqual(self.status_of(main.report_login_context_endpoint, bad, user)[0], 400)

    def change(self, user, password, current=None):
        payload = main.OwnPasswordChangeRequest(new_password=password, current_password=current)
        return _call(main.change_own_password_endpoint(payload, user))

    def test_first_access_password_change(self):
        uid = self.create()["id"]
        user = {"id": uid, **self.db.store["users"][uid]}
        for bad in ("123456", "12345", VALID_CPF):
            self.assertEqual(self.status_of(self.change, user, bad)[0], 400)
        # Primeiro acesso: a pessoa acabou de entrar com a padrao, nao a repete.
        self.assertEqual(self.change(user, "minhaSenha9")["status"], "success")
        self.assertEqual(self.auth.accounts[uid]["password"], "minhaSenha9")
        self.assertFalse(self.db.store["users"][uid]["must_change_password"])
        self.assertEqual(self.login(VALID_CPF, "minhaSenha9"), {"email": f"{VALID_CPF}@{main.CPF_LOGIN_EMAIL_DOMAIN}"})

    def test_default_password_expires_after_48h(self):
        # 01/12/2026: sem a palavra-chave do site, a 123456 so vale 48h.
        uid = self.create()["id"]
        profile = self.db.store["users"][uid]
        self.assertEqual(profile["temporary_password_at"], self.ts)
        profile["temporary_password_at"] = self.ts - timedelta(hours=47)
        self.assertEqual(self.login(VALID_CPF, TEMP_PASSWORD)["email"], f"{VALID_CPF}@{main.CPF_LOGIN_EMAIL_DOMAIN}")

        profile["temporary_password_at"] = self.ts - timedelta(hours=49)
        self.assertEqual(self.status_of(self.login, VALID_CPF, TEMP_PASSWORD),
                         (403, main.DEFAULT_PASSWORD_EXPIRED_DETAIL))
        self.assertEqual(profile["login_failed_reason"], "senha padrão vencida (48h)")
        # Quem entrou direto no Firebase com a padrao nao cria a senha.
        user = {"id": uid, **profile}
        self.assertEqual(self.status_of(self.change, user, "minhaSenha9"),
                         (403, main.DEFAULT_PASSWORD_EXPIRED_DETAIL))
        self.assertEqual(self.auth.accounts[uid]["password"], TEMP_PASSWORD)
        # Senha errada continua sendo so "CPF ou senha incorretos".
        self.assertEqual(self.status_of(self.login, VALID_CPF, "errada")[0], 401)

        # O admin volta a senha padrao: mais 48h.
        main.reset_user_password_endpoint(uid, self.admin)
        self.assertEqual(profile["temporary_password_at"], self.ts)
        self.login(VALID_CPF, TEMP_PASSWORD)
        self.assertEqual(self.change({"id": uid, **profile}, "minhaSenha9")["status"], "success")
        # Com a senha propria, o prazo nao importa mais.
        profile["temporary_password_at"] = self.ts - timedelta(days=30)
        self.login(VALID_CPF, "minhaSenha9")

    def test_default_password_from_before_the_rule_counts_from_created_at(self):
        now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
        pending = {"must_change_password": True}
        # Texto ISO (Firestore pela REST) ou datetime (Admin SDK).
        self.assertFalse(main.default_password_expired(
            {**pending, "created_at": "2026-12-02T09:00:00.123Z"}, now))
        self.assertTrue(main.default_password_expired(
            {**pending, "created_at": datetime(2026, 11, 20, tzinfo=timezone.utc)}, now))
        self.assertTrue(main.default_password_expired(pending, now))
        self.assertFalse(main.default_password_expired({"must_change_password": False}, now))
        # O admin mudou a senha pela edicao do cadastro: tambem conta 48h.
        uid = self.create()["id"]
        self.change({"id": uid, **self.db.store["users"][uid]}, "minhaSenha9")
        self.db.store["users"][uid]["temporary_password_at"] = None
        self.update(uid, reset_password=True)
        self.assertEqual(self.db.store["users"][uid]["temporary_password_at"], self.ts)

    def test_later_change_requires_current_password(self):
        uid = self.create()["id"]
        self.change({"id": uid, **self.db.store["users"][uid]}, "minhaSenha9")
        user = {"id": uid, **self.db.store["users"][uid]}
        self.assertFalse(user["must_change_password"])
        # Sem a atual, ou com a atual errada, nada muda.
        self.assertEqual(self.status_of(self.change, user, "outraSenha9"), (400, "Informe a senha atual."))
        self.assertEqual(self.status_of(self.change, user, "outraSenha9", "errada"), (400, "Senha atual incorreta."))
        self.assertEqual(self.status_of(self.change, user, "minhaSenha9", "minhaSenha9")[0], 400)
        self.assertEqual(self.auth.accounts[uid]["password"], "minhaSenha9")
        # Com a atual certa, troca.
        self.assertEqual(self.change(user, "outraSenha9", "minhaSenha9")["status"], "success")
        self.assertEqual(self.auth.accounts[uid]["password"], "outraSenha9")
        # Conta desativada nem com a senha certa.
        self.auth.accounts[uid]["disabled"] = True
        self.assertEqual(self.status_of(self.change, user, "maisUma9", "outraSenha9")[0], 403)

    def update(self, uid, **fields):
        values = {
            "name": "Pessoa Nova", "email": "", "role": "employee", "job_title": "Aux. Geral",
            "daily_hours": 8.0, "cpf": "529.982.247-25",
        }
        values.update(fields)
        _call(main.update_user_admin_endpoint(uid, main.AdminUserUpdateRequest(**values), self.admin))
        return self.db.store["users"][uid]

    def test_admin_reset_password_forces_change(self):
        uid = self.create()["id"]
        self.change({"id": uid, **self.db.store["users"][uid]}, "minhaSenha9")
        values = {"name": "Pessoa Nova", "email": "", "role": "employee", "job_title": "Aux. Geral",
                  "daily_hours": 8.0, "cpf": "529.982.247-25", "reset_password": True}
        response = _call(main.update_user_admin_endpoint(uid, main.AdminUserUpdateRequest(**values), self.admin))
        self.assertEqual(response["temporary_password"], TEMP_PASSWORD)
        self.assertTrue(self.db.store["users"][uid]["must_change_password"])
        self.assertEqual(self.auth.accounts[uid]["password"], TEMP_PASSWORD)
        # O admin tambem pode digitar a padrao: volta a valer a troca no proximo acesso.
        self.update(uid, new_password="123456")
        self.assertEqual(self.auth.accounts[uid]["password"], "123456")
        self.assertTrue(self.db.store["users"][uid]["must_change_password"])

    def test_admin_edit_email_and_cpf(self):
        uid = self.create()["id"]
        # E-mail de verdade passa a ser o login da conta; tirando, volta o interno.
        self.update(uid, email="Pessoa@X.com")
        self.assertEqual(self.auth.accounts[uid]["email"], "pessoa@x.com")
        profile = self.update(uid, email="", cpf="111.444.777-35")
        self.assertEqual(self.auth.accounts[uid]["email"], f"11144477735@{main.CPF_LOGIN_EMAIL_DOMAIN}")
        self.assertEqual((profile["cpf"], profile["cpf_digits"], profile["email"]), ("111.444.777-35", "11144477735", ""))
        # Editar sem senha nova nao mexe na troca pendente do primeiro acesso.
        self.assertTrue(profile["must_change_password"])
        # CPF de outro cadastro, ou invalido, nao.
        self.db.store["users"]["outro"] = {"cpf": VALID_CPF}
        self.assertEqual(self.status_of(self.update, uid, cpf=VALID_CPF)[0], 409)
        self.assertEqual(self.status_of(self.update, uid, cpf="12345678900")[0], 400)


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@needs_main
class PunchSecurityTest(unittest.TestCase):
    """Seguranca da batida (03/11/2026): fuso preso ao turno, relogio da batida
    offline conferido pelo ultimo contato com o servidor, janela de 48 horas,
    GPS obrigatorio e a aba Conferencia."""

    MT = timezone(timedelta(hours=-4))
    employee = {"id": "u1", "role": "employee", "name": "Guilherme"}
    intern = {"id": "u2", "role": "intern", "name": "Estagiario"}
    admin = {"id": "a1", "role": "admin", "name": "Admin", "email": "a@x"}
    manager = {"id": "g1", "role": "manager", "name": "Gestor"}

    def setUp(self):
        self.db = _FakeDb()
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
            mock.patch.object(main, "_create_user_notification", lambda *args, **kwargs: None),
            mock.patch.object(main, "_send_user_push", lambda *args, **kwargs: None),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ids = itertools.count(1)

    # --- auxiliares ---

    def utc_now(self):
        return datetime.now(timezone.utc)

    def wall(self, moment: datetime, offset_minutes: int = -180) -> str:
        """Hora de parede do celular (sem fuso), como o app manda."""
        return moment.astimezone(timezone(timedelta(minutes=offset_minutes))).replace(tzinfo=None).isoformat()

    def punch(self, user=None, **fields):
        values = {
            "record_type": "check_in", "client_record_id": f"punch{next(self.ids):04d}",
            "utc_offset_minutes": -180, "time_zone": "America/Sao_Paulo", **CUIABA,
        }
        values.update(fields)
        return _call(main.time_record_punch_endpoint(main.TimeRecordPunchRequest(**values), user or self.employee))

    def offline(self, tapped: datetime, server_anchor=None, device_anchor=None, **fields):
        """Batida offline feita em [tapped] (hora do relogio do celular)."""
        values = {"offline": True, "timestamp": self.wall(tapped)}
        if server_anchor is not None:
            values["server_anchor"] = _utc_iso(server_anchor)
            values["device_anchor"] = _utc_iso(device_anchor or server_anchor)
        values.update(fields)
        return self.punch(**values)

    def refused(self, call, *args, **kwargs):
        with self.assertRaises(main.HTTPException) as ctx:
            call(*args, **kwargs)
        self.assertEqual(ctx.exception.status_code, 400)
        return ctx.exception.detail

    def stored(self, doc_id):
        return self.db.store["time_records"][doc_id]

    def rejections(self):
        return list(self.db.store.get("punch_rejections", {}).values())

    def assert_near(self, value, expected, tolerance=timedelta(minutes=1)):
        moment = datetime.fromisoformat(value)
        self.assertLess(abs(moment - expected), tolerance, f"{value} longe de {expected}")

    # --- GPS ---

    def test_online_punch_without_gps_is_refused(self):
        detail = self.refused(self.punch, latitude=None, longitude=None)
        self.assertIn("localizacao", detail)
        self.assertNotIn("time_records", {k: v for k, v in self.db.store.items() if v})
        # Falta de GPS nao e suspeita: nao entra nas tentativas recusadas.
        self.assertEqual(self.rejections(), [])

    def test_gps_outside_brazil_is_refused_and_logged(self):
        self.refused(self.punch, latitude=38.7, longitude=-9.1)  # Lisboa
        self.refused(self.punch, latitude=0.0, longitude=0.0)
        reasons = {item["reason"] for item in self.rejections()}
        self.assertEqual(reasons, {"location_outside_brazil"})
        self.assertEqual(self.rejections()[0]["user_name"], "Guilherme")

    def test_intern_punch_needs_gps(self):
        payload = main.SchedulePunchRequest(record_type="check_in", client_record_id="interno0001", utc_offset_minutes=-180)
        with mock.patch.object(main, "_is_start_within_schedule", return_value=True):
            detail = self.refused(lambda: _call(main.schedule_controlled_punch_endpoint(payload, self.intern)))
        self.assertIn("localizacao", detail)
        # Fila offline de app antigo (sem a ancora do relogio) nao pede GPS.
        self.assertFalse(main._location_required(main.SchedulePunchRequest(record_type="check_in", offline=True)))
        self.assertTrue(main._location_required(main.SchedulePunchRequest(
            record_type="check_in", offline=True, server_anchor="2026-11-03T10:00:00Z")))

    def test_old_offline_queue_without_anchor_passes_without_gps_but_is_flagged(self):
        # Fila de app antigo (GPS ainda opcional, sem a ancora do relogio).
        tapped = self.utc_now() - timedelta(hours=3)
        result = self.offline(tapped, latitude=None, longitude=None)
        record = self.stored(result["id"])
        self.assertTrue(record["offline_without_anchor"])
        self.assertTrue(record["synced_from_offline"])

    def test_forgotten_exit_needs_no_gps(self):
        entry = self.punch()
        result = self.punch(record_type="check_out", kind="forgotten_exit", ref_record_id=entry["id"],
                            latitude=None, longitude=None)
        self.assertEqual(result["status"], "created")

    # --- fuso preso ao turno ---

    def test_exit_follows_the_time_zone_of_the_entry(self):
        # Entrada em MT (UTC-4); antes da saida o celular vai para UTC-3.
        now = self.utc_now()
        self.punch(timestamp=self.wall(now, -240), utc_offset_minutes=-240, time_zone="America/Cuiaba")
        exit_ = self.punch(record_type="check_out", timestamp=self.wall(now, -180))
        record = self.stored(exit_["id"])
        # Gravada na hora de MT, como a entrada: o turno nao ganha uma hora.
        self.assert_near(record["timestamp"], now.astimezone(self.MT).replace(tzinfo=None))
        self.assertEqual((record["utc_offset_minutes"], record["time_zone"]), (-240, "America/Cuiaba"))
        self.assertEqual(record["device_utc_offset_minutes"], -180)

    def test_break_of_a_brasilia_entry_stays_in_brasilia(self):
        now = self.utc_now()
        self.punch(timestamp=self.wall(now))
        pause = self.punch(record_type="break_start", timestamp=self.wall(now, -240), utc_offset_minutes=-240)
        record = self.stored(pause["id"])
        self.assert_near(record["timestamp"], now.astimezone(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None))
        self.assertEqual(record["utc_offset_minutes"], -180)
        self.assertEqual(record["device_utc_offset_minutes"], -240)

    def test_old_entry_without_zone_locks_to_brasilia(self):
        now = self.utc_now()
        sp_wall = self.wall(now)
        self.db.store.setdefault("time_records", {})["velha"] = {
            "user_id": "u1", "record_type": "check_in", "timestamp": self.wall(now - timedelta(hours=4)),
        }
        exit_ = self.punch(record_type="check_out", timestamp=self.wall(now, -300), utc_offset_minutes=-300)
        self.assert_near(self.stored(exit_["id"])["timestamp"], datetime.fromisoformat(sp_wall))

    # --- relogio da batida offline ---

    def test_offline_punch_with_clock_set_back_after_last_contact_is_refused(self):
        # Ultimo contato ha 1h; o celular foi atrasado e a "entrada" ficou ha 2h.
        now = self.utc_now()
        detail = self.refused(self.offline, now - timedelta(hours=2), server_anchor=now - timedelta(hours=1))
        self.assertIn("hora do celular foi alterada", detail)
        self.assertNotIn("time_records", {k: v for k, v in self.db.store.items() if v})
        [rejection] = self.rejections()
        self.assertEqual((rejection["reason"], rejection["source"], rejection["user_id"]), ("clock_moved_back", "ponto", "u1"))

    def test_offline_punch_is_corrected_by_the_clock_error_seen_at_last_contact(self):
        # Celular 10 min atrasado o tempo todo: a batida vale 10 min depois.
        now = self.utc_now()
        real = now - timedelta(minutes=30)
        anchor = now - timedelta(hours=1)
        result = self.offline(real - timedelta(minutes=10), server_anchor=anchor,
                              device_anchor=anchor - timedelta(minutes=10))
        record = self.stored(result["id"])
        self.assert_near(record["timestamp"], datetime.fromisoformat(self.wall(real)))
        self.assertEqual(record["clock_skew_seconds"], -600)
        self.assert_near(record["device_timestamp"], datetime.fromisoformat(self.wall(real - timedelta(minutes=10))))
        self.assertIn(record["offline_delay_minutes"], range(29, 32))
        self.assertNotIn("offline_without_anchor", record)

    def test_stopwatch_since_last_contact_catches_a_smaller_set_back(self):
        # App aberto desde o contato de 3h atras; a batida foi ha 10 min, mas o
        # celular foi atrasado 1h. So pela ancora passaria (continua depois do
        # contato); o cronometro (2h50 desde o contato) mostra a diferenca.
        now = self.utc_now()
        anchor = now - timedelta(hours=3)
        elapsed = int(timedelta(hours=2, minutes=50).total_seconds() * 1000)
        self.refused(self.offline, now - timedelta(minutes=70), server_anchor=anchor, anchor_elapsed_ms=elapsed)
        # Cronometro que parou com o celular dormindo (conta menos) nao recusa a batida certa.
        lagging = int(timedelta(hours=1).total_seconds() * 1000)
        result = self.offline(now - timedelta(minutes=10), server_anchor=anchor, anchor_elapsed_ms=lagging)
        self.assertEqual(result["status"], "created")

    def test_clock_fixed_by_itself_after_last_contact_is_not_refused(self):
        # No contato o celular estava 10 min adiantado; depois a hora automatica
        # acertou. A batida de 1 min atras chega com a hora certa: corrigida
        # pelo erro antigo ficaria antes do contato, mas a do celular faz sentido.
        now = self.utc_now()
        anchor = now - timedelta(minutes=5)
        result = self.offline(now - timedelta(minutes=1), server_anchor=anchor,
                              device_anchor=anchor + timedelta(minutes=10))
        record = self.stored(result["id"])
        self.assert_near(record["timestamp"], datetime.fromisoformat(self.wall(now - timedelta(minutes=1))))
        self.assertEqual(record["clock_skew_seconds"], 600)
        self.assertEqual(self.rejections(), [])

    def add(self, doc_id, record_type, moment, **extra):
        self.db.store.setdefault("time_records", {})[doc_id] = {
            "user_id": "u1", "record_type": record_type, "timestamp": self.wall(moment), **extra,
        }

    def test_meal_is_stored_only_on_a_break_start(self):
        # 01/12/2026: "Abrir almoco" e "Abrir janta" mandam a refeicao.
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=3))
        result = self.punch(record_type="break_start", meal="janta", timestamp=self.wall(now))
        self.assertEqual(self.stored(result["id"])["meal"], "janta")
        self.assertEqual(self.refused(self.punch, record_type="break_end", meal="almoco"), "Refeicao invalida.")
        self.assertEqual(self.refused(self.punch, record_type="entry_3", meal="cafe"), "Refeicao invalida.")

    def test_meal_closes_by_itself_after_one_hour(self):
        now = self.utc_now()
        self.db.store["users"] = {"u1": dict(self.employee), "u2": dict(self.intern)}
        self.add("entrada1", "check_in", now - timedelta(hours=5))
        self.add("janta001", "break_start", now - timedelta(minutes=50), meal="janta")
        self.assertTrue(main._run_auto_close_breaks())
        self.assertNotIn("autoclose_janta001", self.db.store["time_records"])

        started = now - timedelta(hours=1, minutes=10)
        self.add("janta001", "break_start", started, meal="janta")
        self.assertTrue(main._run_auto_close_breaks())
        closed = self.stored("autoclose_janta001")
        self.assertEqual(closed["timestamp"], self.wall(started + timedelta(hours=1)))
        self.assertEqual(closed["meal"], "janta")
        self.assertIn("janta", closed["notes"])

        # Estagiario: a pausa segue fechando so depois de 3h.
        self.db.store["time_records"] = {}
        self.add("pausa002", "break_start", started, user_id="u2", meal="almoco")
        self.assertTrue(main._run_auto_close_breaks())
        self.assertNotIn("autoclose_pausa002", self.db.store["time_records"])

    def test_old_app_lunch_break_closes_after_one_hour(self):
        # Pausa sem refeicao (app antigo) no horario do almoco: tambem 1h.
        now = self.utc_now()
        self.db.store["users"] = {"u1": dict(self.employee)}
        self.add("entrada1", "check_in", now - timedelta(hours=5))
        self.add("pausa001", "break_start", now - timedelta(hours=1, minutes=10))
        with mock.patch.object(main, "_is_lunch_break_start", lambda start: True):
            self.assertTrue(main._run_auto_close_breaks())
        self.assertEqual(self.stored("autoclose_pausa001")["meal"], "almoco")
        # Fora do horario do almoco, a pausa comum segue com 3h.
        self.db.store["time_records"].pop("autoclose_pausa001")
        with mock.patch.object(main, "_is_lunch_break_start", lambda start: False):
            self.assertTrue(main._run_auto_close_breaks())
        self.assertNotIn("autoclose_pausa001", self.db.store["time_records"])

    def test_app_auto_return_of_a_meal_after_one_hour(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=5))
        started = now - timedelta(hours=1, minutes=5)
        self.add("almoco01", "break_start", started, meal="almoco")
        result = self.punch(record_type="break_end", kind="auto_break_close", ref_record_id="almoco01",
                            latitude=None, longitude=None)
        self.assertEqual((result["status"], result["id"]), ("created", "autoclose_almoco01"))
        record = self.stored("autoclose_almoco01")
        self.assertEqual((record["timestamp"], record["meal"]), (self.wall(started + timedelta(hours=1)), "almoco"))

    def test_real_break_return_from_offline_queue_replaces_the_automatic_one(self):
        # Pausa as 03:58; o retorno das 04:50 ficou na fila offline e chegou
        # depois de o sistema fechar a pausa sozinho (04:58, 1h): vale o real.
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=8))
        self.add("pausa001", "break_start", now - timedelta(hours=4))
        self.add("autoclose_pausa001", "break_end", now - timedelta(hours=3), auto_closed=True)
        result = self.offline(now - timedelta(hours=3, minutes=8), server_anchor=now - timedelta(hours=5),
                              record_type="break_end")
        records = self.db.store["time_records"]
        self.assertIn(result["id"], records)
        self.assertNotIn("autoclose_pausa001", records)
        [audit] = self.db.store["time_record_audits"].values()
        self.assertEqual((audit["action"], audit["record_id"]), ("delete", "autoclose_pausa001"))

    def test_real_break_return_after_the_automatic_one_also_replaces_it(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=8))
        self.add("pausa001", "break_start", now - timedelta(hours=5))
        self.add("autoclose_pausa001", "break_end", now - timedelta(hours=4), auto_closed=True)
        self.offline(now - timedelta(hours=1), server_anchor=now - timedelta(hours=6), record_type="break_end")
        self.assertNotIn("autoclose_pausa001", self.db.store["time_records"])

    def test_offline_return_without_automatic_one_changes_nothing_else(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=3))
        self.add("pausa001", "break_start", now - timedelta(hours=1))
        self.offline(now - timedelta(minutes=10), server_anchor=now - timedelta(hours=2), record_type="break_end")
        self.assertEqual(len(self.db.store["time_records"]), 3)
        self.assertNotIn("time_record_audits", self.db.store)

    def test_punches_are_linked_to_the_open_shift_and_long_exit_is_flagged(self):
        # Jornada sem limite (09/11/2026): deslocamento de 20h.
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=20))
        pause = self.punch(record_type="break_start", timestamp=self.wall(now))
        self.assertEqual(self.stored(pause["id"])["shift_entry_id"], "entrada1")
        self.assertNotIn("long_shift_minutes", self.stored(pause["id"]))
        back = self.punch(record_type="break_end", timestamp=self.wall(now))
        exit_ = self.punch(record_type="check_out", timestamp=self.wall(now))
        record = self.stored(exit_["id"])
        self.assertEqual(record["shift_entry_id"], "entrada1")
        self.assertIn(record["long_shift_minutes"], range(1199, 1202))
        self.assertEqual(self.stored(back["id"])["shift_entry_id"], "entrada1")
        # A entrada nao e ligada a nada.
        entry = self.punch(timestamp=self.wall(now))
        self.assertNotIn("shift_entry_id", self.stored(entry["id"]))

    def test_normal_exit_is_linked_but_not_flagged(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=9))
        exit_ = self.punch(record_type="check_out", timestamp=self.wall(now))
        record = self.stored(exit_["id"])
        self.assertEqual(record["shift_entry_id"], "entrada1")
        self.assertNotIn("long_shift_minutes", record)

    def test_forgotten_exit_and_auto_return_keep_the_link(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=10))
        self.add("pausa001", "break_start", now - timedelta(hours=4), shift_entry_id="entrada1")
        self.assertTrue(main._run_auto_close_breaks())
        self.assertEqual(self.stored("autoclose_pausa001")["shift_entry_id"], "entrada1")
        result = self.punch(record_type="check_out", kind="forgotten_exit", ref_record_id="entrada1",
                            latitude=None, longitude=None)
        self.assertEqual(self.stored(result["id"])["shift_entry_id"], "entrada1")

    def test_queued_auto_return_of_a_closed_pause_does_not_block_the_queue(self):
        # 15/11/2026: o job ja fechou a pausa; o retorno automatico que o app
        # guardou sem internet chega depois e devolve o do job.
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=10))
        self.add("pausa001", "break_start", now - timedelta(hours=5))
        self.add("autoclose_pausa001", "break_end", now - timedelta(hours=4), auto_closed=True)
        result = self.punch(record_type="break_end", kind="auto_break_close", ref_record_id="pausa001",
                            offline=True, timestamp=self.wall(now - timedelta(hours=4)),
                            latitude=None, longitude=None)
        self.assertEqual((result["status"], result["id"]), ("created", "autoclose_pausa001"))
        # Pausa fechada pelo retorno batido (sem automatico): nada a fazer.
        self.db.store["time_records"].pop("autoclose_pausa001")
        self.add("volta001", "break_end", now - timedelta(hours=4, minutes=30))
        result = self.punch(record_type="break_end", kind="auto_break_close", ref_record_id="pausa001",
                            offline=True, timestamp=self.wall(now - timedelta(hours=4)),
                            latitude=None, longitude=None)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(len(self.db.store["time_records"]), 3)

    def test_queued_forgotten_exit_of_a_closed_shift_is_skipped(self):
        now = self.utc_now()
        self.add("entrada1", "check_in", now - timedelta(hours=10))
        self.add("saida001", "check_out", now - timedelta(hours=2))
        result = self.punch(record_type="check_out", kind="forgotten_exit", ref_record_id="entrada1",
                            offline=True, latitude=None, longitude=None)
        self.assertEqual(result["status"], "skipped")
        # Na hora (online) segue o aviso de antes.
        with self.assertRaises(main.HTTPException) as ctx:
            self.punch(record_type="check_out", kind="forgotten_exit", ref_record_id="entrada1",
                       latitude=None, longitude=None)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_offline_punch_in_the_future_is_refused(self):
        now = self.utc_now()
        self.refused(self.offline, now + timedelta(minutes=10), server_anchor=now - timedelta(hours=1))
        self.assertEqual(self.rejections()[0]["reason"], "clock_ahead")

    def test_offline_window_is_48_hours(self):
        now = self.utc_now()
        detail = self.refused(self.offline, now - timedelta(hours=49), server_anchor=now - timedelta(hours=50))
        self.assertIn("48 horas", detail)
        self.assertEqual(self.rejections()[0]["reason"], "too_old")
        result = self.offline(now - timedelta(hours=47), server_anchor=now - timedelta(hours=48))
        self.assertEqual(result["status"], "created")

    def test_anchor_from_the_future_is_refused(self):
        now = self.utc_now()
        self.refused(self.offline, now - timedelta(minutes=5), server_anchor=now + timedelta(hours=1))
        self.assertEqual(self.rejections()[0]["reason"], "invalid_anchor")

    def test_online_punch_far_from_server_clock_is_logged(self):
        self.refused(self.punch, timestamp=self.wall(self.utc_now() - timedelta(hours=1)))
        self.assertEqual(self.rejections()[0]["reason"], "clock_far_online")

    def test_resent_rejection_overwrites_instead_of_duplicating(self):
        now = self.utc_now()
        for _ in range(2):
            self.refused(self.offline, now - timedelta(hours=2), server_anchor=now - timedelta(hours=1),
                         client_record_id="filaoffline1")
        self.assertEqual(list(self.db.store["punch_rejections"]), ["filaoffline1_clock_moved_back"])

    def test_intern_offline_punch_checks_the_clock_too(self):
        now = self.utc_now()
        payload = main.SchedulePunchRequest(
            record_type="check_in", client_record_id="interno0002", offline=True,
            timestamp=self.wall(now - timedelta(hours=2)), utc_offset_minutes=-180,
            server_anchor=_utc_iso(now - timedelta(hours=1)), device_anchor=_utc_iso(now - timedelta(hours=1)),
            **CUIABA,
        )
        with mock.patch.object(main, "_is_start_within_schedule", return_value=True):
            self.refused(lambda: _call(main.schedule_controlled_punch_endpoint(payload, self.intern)))
        self.assertEqual(self.rejections()[0]["source"], "estagiario")

    def test_daily_entry_offline_checks_the_clock_too(self):
        user = {"id": "u3", "role": "employee", "name": "Diarista", "daily_mode": True}
        now = self.utc_now()
        payload = main.DailyEntryRequest(
            offline=True, timestamp=self.wall(now - timedelta(hours=2)), utc_offset_minutes=-180,
            server_anchor=_utc_iso(now - timedelta(hours=1)), device_anchor=_utc_iso(now - timedelta(hours=1)),
        )
        self.refused(lambda: _call(main.create_daily_entry_endpoint(payload, user)))
        self.assertEqual(self.rejections()[0]["source"], "diaria")
        ok = main.DailyEntryRequest(
            offline=True, timestamp=self.wall(now - timedelta(minutes=30)), utc_offset_minutes=-180,
            server_anchor=_utc_iso(now - timedelta(hours=1)), device_anchor=_utc_iso(now - timedelta(hours=1)),
        )
        entry = _call(main.create_daily_entry_endpoint(ok, user))
        self.assertEqual(entry["status"], "created")

    # --- aba Conferencia ---

    def test_review_marks_records_and_writes_audit(self):
        first = self.punch()
        second = self.punch(record_type="check_out")
        payload = main.AdminTimeRecordReviewRequest(record_ids=[first["id"], second["id"], first["id"], "naoexiste1"])
        result = _call(main.review_time_records_endpoint(payload, self.manager))
        self.assertEqual(result["count"], 2)
        self.assertEqual(self.stored(first["id"])["reviewed_by"], "g1")
        [audit] = self.db.store["time_record_audits"].values()
        self.assertEqual((audit["action"], audit["record_ids"]), ("review", [first["id"], second["id"]]))
        self.refused(lambda: _call(main.review_time_records_endpoint(
            main.AdminTimeRecordReviewRequest(record_ids=[" "]), self.admin)))

    def test_rejection_list_is_recent_first(self):
        old = (main._local_now() - timedelta(days=10)).isoformat()
        self.db.store["punch_rejections"] = {
            "a": {"user_id": "u1", "reason": "too_old", "created_at_local": (main._local_now() - timedelta(days=2)).isoformat()},
            "b": {"user_id": "u1", "reason": "clock_moved_back", "created_at_local": main._local_now().isoformat()},
            "c": {"user_id": "u1", "reason": "future", "created_at_local": old},
        }
        items = _call(main.list_punch_rejections_endpoint(7, self.admin))["items"]
        self.assertEqual([item["id"] for item in items], ["b", "a"])


@needs_main
class ServerTimeHeaderTest(unittest.TestCase):
    """Toda resposta leva a hora do servidor (X-Server-Time), que o app guarda."""

    def test_header_is_added(self):
        sent = []

        async def inner(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"ok"})

        async def collect(message):
            sent.append(message)

        asyncio.run(main._ServerTimeHeader(inner)({"type": "http"}, None, collect))
        headers = dict(sent[0]["headers"])
        stamp = datetime.fromisoformat(headers[b"x-server-time"].decode().replace("Z", "+00:00"))
        self.assertLess(abs(stamp - datetime.now(timezone.utc)), timedelta(seconds=5))
        self.assertEqual(sent[1]["body"], b"ok")



@needs_main
class FieldDayTest(unittest.TestCase):
    """Equipe de campo do dia (01/12/2026): projeto, FOLGA ou Outro por pessoa
    e por dia, e o lembrete das 09:00 para o admin."""

    admin = {"id": "a1", "role": "admin", "name": "Rodrigo"}
    manager = {"id": "g1", "role": "manager", "name": "Gestor"}

    def setUp(self):
        self.db = _FakeDb()
        self.pushes, self.notes = [], []
        patches = [
            mock.patch.object(main, "get_firestore_admin", return_value=self.db),
            mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")),
            mock.patch.object(main, "_local_now", lambda: datetime(2026, 12, 2, 10, 0)),
            mock.patch.object(main, "_create_user_notification",
                              lambda db, uid, title, body, kind, ref: self.notes.append((uid, kind, ref))),
            mock.patch.object(main, "_send_user_push",
                              lambda uid, title, body, data=None: self.pushes.append((uid, title, body, data))),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.db.store["users"] = {
            "f1": {"name": "Guilherme Brandao Moreira", "role": "employee"},
            "f2": {"name": "Almir Santos Monteiro", "role": "employee"},
            "d1": {"name": "Vander", "role": "employee", "daily_mode": True},
            "i1": {"name": "Yan", "role": "intern"},
            "a1": {"name": "Rodrigo", "role": "admin"},
            "g1": {"name": "Gestor", "role": "manager"},
            "x1": {"name": "Antigo", "role": "employee", "disabled": True},
        }
        self.add_punch("f1", "check_in", "2026-12-02T06:58:12")
        self.add_punch("x1", "check_out", "2026-12-02T07:00:00")

    def add_punch(self, uid, record_type, timestamp):
        records = self.db.store.setdefault("time_records", {})
        records[f"r{len(records)}"] = {"user_id": uid, "record_type": record_type, "timestamp": timestamp}

    def save(self, items, user=None, day="2026-12-02"):
        payload = main.FieldDaySaveRequest(date=day, items=[main.FieldDayItem(**item) for item in items])
        return main.save_field_days_endpoint(payload, user or self.admin)

    def status_of(self, call, *args, **kwargs):
        with self.assertRaises(main.HTTPException) as ctx:
            call(*args, **kwargs)
        return ctx.exception.status_code, ctx.exception.detail

    def test_sheet_lists_only_the_field_team_by_section(self):
        sheet = main.field_day_sheet_endpoint("2026-12-02", self.admin)
        self.assertEqual([(p["user_id"], p["section"]) for p in sheet["people"]],
                         [("f2", "missing"), ("f1", "punched"), ("d1", "daily")])
        self.assertEqual(sheet["people"][1]["first_punch"], "06:58")
        self.assertTrue(sheet["can_edit"])
        self.assertFalse(main.field_day_sheet_endpoint("2026-12-02", self.manager)["can_edit"])
        self.assertEqual(self.status_of(main.field_day_sheet_endpoint, "2026-12-03", self.admin)[0], 400)

    def test_suggestions_last_project_and_weekend_folga(self):
        self.db.store["users"]["f1"]["field_last_project"] = "Obra Taguatinga"
        people = {p["user_id"]: p for p in main.field_day_sheet_endpoint("2026-12-02", self.admin)["people"]}
        self.assertEqual(people["f1"]["suggestion"], {"status": "project", "project": "Obra Taguatinga"})
        self.assertIsNone(people["f2"]["suggestion"])  # dia util: nada sugerido
        sunday = {p["user_id"]: p for p in main.field_day_sheet_endpoint("2026-11-29", self.admin)["people"]}
        self.assertEqual(sunday["f2"]["suggestion"], {"status": "folga", "project": None})

    def test_save_marks_projects_and_audits(self):
        self.save([{"user_id": "f1", "status": "project", "project": " Obra Taguatinga "},
                   {"user_id": "f2", "status": "folga"},
                   {"user_id": "d1", "status": "other", "note": "Atestado"}])
        mark = self.db.store["field_days"]["f1_2026-12-02"]
        self.assertEqual((mark["status"], mark["project"], mark["set_by_id"]), ("project", "Obra Taguatinga", "a1"))
        self.assertEqual(self.db.store["users"]["f1"]["field_last_project"], "Obra Taguatinga")
        audits = [a for a in self.db.store["system_audits"].values() if a["action"] == "field_day_set"]
        self.assertEqual(len(audits), 3)
        people = {p["user_id"]: p for p in main.field_day_sheet_endpoint("2026-12-02", self.admin)["people"]}
        self.assertEqual(people["d1"]["mark"], {"status": "other", "project": None, "note": "Atestado"})
        # Mesmo projeto com outra grafia: uma sugestao so, com o nome mais recente.
        self.save([{"user_id": "f2", "status": "project", "project": "obra taguatinga"}])
        self.assertEqual(main.field_day_sheet_endpoint("2026-12-02", self.admin)["projects"], ["obra taguatinga"])

    def test_save_refuses_bad_items_without_writing(self):
        for item in ({"user_id": "f1", "status": "project", "project": "   "},
                     {"user_id": "f1", "status": "other"},
                     {"user_id": "f1", "status": "ferias"},
                     {"user_id": "i1", "status": "folga"},
                     {"user_id": "x1", "status": "folga"}):
            self.assertEqual(self.status_of(self.save, [item])[0], 400, item)
        self.assertNotIn("field_days", self.db.store)
        self.assertEqual(self.status_of(self.save, [{"user_id": "f1", "status": "folga"}], user=self.manager)[0], 403)
        self.assertEqual(self.status_of(self.save, [{"user_id": "f1", "status": "folga"}], day="2026-12-03")[0], 400)

    def test_clear_and_read_marks(self):
        self.save([{"user_id": "f1", "status": "folga"}])
        days = main.field_days_endpoint("f1", "2026-11-29", "2026-12-28", {"id": "f1", "role": "employee"})
        self.assertEqual(days["days"]["2026-12-02"]["status"], "folga")
        self.assertEqual(self.status_of(main.field_days_endpoint, "f1", "2026-11-29", "2026-12-28",
                                        {"id": "f2", "role": "employee"})[0], 403)
        listed = main.admin_field_days_endpoint("2026-11-29", "2026-12-28", self.admin)
        self.assertEqual([(d["user_id"], d["date"], d["status"]) for d in listed["days"]],
                         [("f1", "2026-12-02", "folga")])
        main.clear_field_day_endpoint("f1", "2026-12-02", self.admin)
        self.assertNotIn("f1_2026-12-02", self.db.store["field_days"])
        self.assertEqual(self.status_of(main.clear_field_day_endpoint, "f1", "2026-12-02", self.admin)[0], 404)
        self.assertEqual(main.admin_field_days_endpoint("2026-11-29", "2026-12-28", self.admin)["days"], [])
        self.assertEqual(self.status_of(main.clear_field_day_endpoint, "f1", "2026-12-02", self.manager)[0], 403)

    def test_reminder_at_nine_once_a_day(self):
        self.assertFalse(main._send_field_day_reminder(datetime(2026, 12, 2, 8, 59)))
        self.assertTrue(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 0)))
        [(uid, title, body, data)] = self.pushes
        self.assertEqual((uid, title), ("a1", "Equipe de campo hoje (02/12)"))
        self.assertEqual(body, "1 não bateu ponto: Almir. Toque para marcar.")
        self.assertEqual(data, {"type": "field_day", "date": "2026-12-02", "url": "/?tela=equipe&data=2026-12-02"})
        self.assertEqual(self.notes, [("a1", "field_day", "2026-12-02")])
        # Reinicio do servidor as 11:00 do mesmo dia: nao repete.
        self.assertFalse(main._send_field_day_reminder(datetime(2026, 12, 2, 11, 0)))
        self.assertEqual(len(self.pushes), 1)

    def test_reminder_counts_the_night_exit_and_all_punched(self):
        self.add_punch("f2", "check_out", "2026-12-02T07:00:00")
        self.assertTrue(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 5)))
        self.assertEqual(self.pushes[0][2], "Todos bateram ponto. Toque para marcar os projetos.")

    def test_reminder_lists_at_most_six_names(self):
        for n in range(8):
            self.db.store["users"][f"z{n}"] = {"name": f"Pessoa{n} Silva", "role": "employee"}
        main._send_field_day_reminder(datetime(2026, 12, 2, 9, 0))
        self.assertEqual(self.pushes[0][2], "9 não bateram ponto: Almir, Pessoa0, Pessoa1, Pessoa2, "
                                            "Pessoa3, Pessoa4 e mais 3. Toque para marcar.")

    def test_reminder_reads_almost_nothing_after_it_went_out(self):
        # Revisao final: depois das 09:00 cada rodada (a cada 5 min) relia a
        # equipe e os pontos do dia antes de ver que o lembrete ja tinha saido.
        self.assertTrue(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 0)))
        with mock.patch.object(main, "_field_team", side_effect=AssertionError("leu a equipe")), \
                mock.patch.object(main, "_punched_user_ids", side_effect=AssertionError("leu os pontos")):
            self.assertFalse(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 5)))

    def test_project_key_is_a_valid_document_id(self):
        # "/" no nome virava caminho no Firestore e o Salvar dava erro no meio.
        self.assertEqual(main._project_key("Lote 3/4"), "lote-3-4")
        for name in ("..", ".", "__x__", "///"):
            key = main._project_key(name)
            self.assertTrue(key.startswith("p-"), (name, key))
            self.assertNotIn("/", key)
        self.save([{"user_id": "f1", "status": "project", "project": "Lote 3/4"}])
        self.assertIn("lote-3-4", self.db.store["field_projects"])

    def test_last_project_follows_the_latest_day(self):
        # Corrigir um dia antigo nao troca a sugestao do dia seguinte.
        self.save([{"user_id": "f1", "status": "project", "project": "Obra Nova"}], day="2026-12-02")
        self.save([{"user_id": "f1", "status": "project", "project": "Obra Velha"}], day="2026-11-25")
        self.assertEqual(self.db.store["users"]["f1"]["field_last_project"], "Obra Nova")

    def test_clear_recomputes_the_last_project(self):
        self.save([{"user_id": "f1", "status": "project", "project": "Obra A"}], day="2026-11-30")
        self.save([{"user_id": "f1", "status": "project", "project": "Obra Errada"}], day="2026-12-02")
        main.clear_field_day_endpoint("f1", "2026-12-02", self.admin)
        self.assertEqual(self.db.store["users"]["f1"]["field_last_project"], "Obra A")
        main.clear_field_day_endpoint("f1", "2026-11-30", self.admin)
        self.assertFalse(self.db.store["users"]["f1"].get("field_last_project"))


@needs_main
class ExportarGpsTest(unittest.TestCase):
    """deploy/exportar_gps.py (21/12/2026): planilha com o GPS das batidas de
    uma pessoa, so leitura."""

    def test_planilha_com_link_do_mapa_e_sem_gps(self):
        import runpy
        import tempfile
        import openpyxl

        db = _FakeDb()
        db.store["users"] = {"c1": {"name": "Crysnamurt Alves"}, "g1": {"name": "Guilherme"}}
        db.store["time_records"] = {
            "a": {"user_id": "c1", "record_type": "check_in", "timestamp": "2026-11-10T21:24:42",
                  "latitude": -15.79, "longitude": -47.88, "location": "App"},
            "b": {"user_id": "c1", "record_type": "break_start", "timestamp": "2026-11-11T03:58:33",
                  "latitude": -15.8, "longitude": -47.9, "meal": "janta"},
            "c": {"user_id": "c1", "record_type": "break_end", "timestamp": "2026-11-11T04:58:33",
                  "location": "Sistema (Auto)"},
            "d": {"user_id": "g1", "record_type": "check_in", "timestamp": "2026-11-10T07:00:00"},
        }
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "deploy", "exportar_gps.py")
        with tempfile.TemporaryDirectory() as pasta:
            saida = os.path.join(pasta, "gps.xlsx")
            with mock.patch.dict(os.environ, {"NOME": "crys", "SAIDA": saida}), \
                    mock.patch.object(main, "get_firestore_admin", return_value=db), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                runpy.run_path(script, run_name="__main__")
            wb = openpyxl.load_workbook(saida)
            ws = wb.active
            linhas = [list(row) for row in ws.iter_rows(min_row=2, values_only=True)]
            link = ws.cell(row=2, column=6).hyperlink.target
            wb.close()
        self.assertEqual([linha[:5] for linha in linhas], [
            ["10/11/2026", "21:24:42", "Entrada", -15.79, -47.88],
            ["11/11/2026", "03:58:33", "Janta (início)", -15.8, -47.9],
            ["11/11/2026", "04:58:33", "Pausa 1 (fim)", "sem GPS", None],
        ])
        self.assertEqual(link, "https://www.google.com/maps?q=-15.79,-47.88")

    def test_admin_baixa_o_gps_pelo_app(self):
        # 21/12/2026: botao "Baixar GPS das batidas" em Gestao > Usuarios.
        import openpyxl

        db = _FakeDb()
        db.store["users"] = {"c1": {"name": "Crysnamurt Alves"}}
        db.store["time_records"] = {
            "a": {"user_id": "c1", "record_type": "check_in", "timestamp": "2026-11-10T21:24:42",
                  "latitude": -15.79, "longitude": -47.88},
        }
        admin = {"id": "a1", "role": "admin", "name": "Rodrigo"}
        with mock.patch.object(main, "get_firestore_admin", return_value=db), \
                mock.patch.object(main, "firestore", types.SimpleNamespace(SERVER_TIMESTAMP="ts")):
            response = main.admin_user_gps_endpoint("c1", admin)
            with self.assertRaises(main.HTTPException) as gestor:
                main.admin_user_gps_endpoint("c1", {"id": "g1", "role": "manager"})
            with self.assertRaises(main.HTTPException) as ninguem:
                main.admin_user_gps_endpoint("zz", admin)
        self.assertEqual((gestor.exception.status_code, ninguem.exception.status_code), (403, 404))
        self.assertIn("GPS_Crysnamurt_Alves.xlsx", response.headers["content-disposition"])
        ws = openpyxl.load_workbook(io.BytesIO(response.body)).active
        self.assertEqual(ws.cell(row=2, column=3).value, "Entrada")
        self.assertEqual(ws.cell(row=2, column=6).hyperlink.target, "https://www.google.com/maps?q=-15.79,-47.88")
        [audit] = db.store["system_audits"].values()
        self.assertEqual((audit["action"], audit["target_user_id"]), ("export_gps", "c1"))

if __name__ == "__main__":
    unittest.main()
