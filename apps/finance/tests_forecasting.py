import shutil
import tempfile
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.currencies import EXCHANGE_RATE_CACHE_KEY
from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Category, Transaction
from apps.finance.services.forecasting import (
    MAPE_TARGET_PERCENT,
    TARGET_ERROR_PCT,
    _compute_mae,
    _compute_mape_with_stats,
    _fit_ols,
    build_forecast_report,
)

User = get_user_model()
PW = "pw-Str0ng-123!"
RATES = {"USD": Decimal("1.00"), "INR": Decimal("90.00"), "EUR": Decimal("0.90")}


class ForecastingUnitTests(TestCase):
    def test_ols_exact_slope_and_intercept(self):
        b0, b1 = _fit_ols([0, 1, 2, 3], [100.0, 120.0, 140.0, 160.0])
        self.assertAlmostEqual(b0, 100.0, places=6)
        self.assertAlmostEqual(b1, 20.0, places=6)

    def test_ols_with_missing_month_gap(self):
        b0, b1 = _fit_ols([0, 2, 3], [100.0, 140.0, 160.0])
        self.assertAlmostEqual(b0, 100.0, places=6)
        self.assertAlmostEqual(b1, 20.0, places=6)

    def test_mape_excludes_zeros_and_handles_all_zeros(self):
        mape, evaluated, excluded = _compute_mape_with_stats([100.0, 0.0, 200.0], [104.0, 50.0, 196.0])
        self.assertEqual(evaluated, 2)
        self.assertEqual(excluded, 1)
        self.assertEqual(mape, Decimal("3.00"))  

        mape_zero, eval_zero, excl_zero = _compute_mape_with_stats([0.0, 0.0], [10.0, 20.0])
        self.assertIsNone(mape_zero)
        self.assertEqual(eval_zero, 0)
        self.assertEqual(excl_zero, 2)

    def test_mape_handles_negative_actuals_for_savings(self):
        mape, evaluated, excluded = _compute_mape_with_stats([-100.0, 200.0], [-95.0, 204.0])
        self.assertEqual(evaluated, 2)
        self.assertEqual(excluded, 0)
        self.assertEqual(mape, Decimal("3.50")) 


class ForecastingIntegrationTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cache.clear()
        cache.set(EXCHANGE_RATE_CACHE_KEY, RATES, 3600)
        self.u = User.objects.create_user("fc@example.com", PW, first_name="FC")
        self.fp = get_active_finance_profile(self.u)
        self.exp_cat = Category.objects.filter(user=self.u, kind="expense").first()
        self.inc_cat = Category.objects.filter(user=self.u, kind="income").first()
        self.client.force_login(self.u)

    def _add(self, d: date, kind: str, amount: str, currency: str = "INR"):
        cat = self.exp_cat if kind == "expense" else self.inc_cat
        return Transaction.objects.create(
            user=self.u, finance_profile=self.fp, category=cat,
            kind=kind, amount=Decimal(amount), currency=currency, date=d,
        )

    def _seed_linear_history(self):
        for i in range(6):
            m = 6 + i
            self._add(date(2026, m, 10), "expense", str(1000 + i * 100))
            self._add(date(2026, m, 5), "income", str(2000 + i * 200))

    def test_linear_forecast_expense_income_savings_meets_target(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self._seed_linear_history()
            self._add(date(2026, 12, 5), "expense", "99999")
            self._add(date(2027, 1, 5), "expense", "99999")

            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), horizon_months=3)

            self.assertEqual(report.excluded_incomplete_month, "2026-12")
            self.assertTrue(report.expense.available)
            self.assertTrue(report.income.available)
            self.assertTrue(report.savings.available)

            self.assertEqual([p.value for p in report.expense.predictions], [
                Decimal("1600.00"), Decimal("1700.00"), Decimal("1800.00")
            ])
            self.assertEqual([p.value for p in report.income.predictions], [
                Decimal("3200.00"), Decimal("3400.00"), Decimal("3600.00")
            ])
            self.assertEqual([p.value for p in report.savings.predictions], [
                Decimal("1600.00"), Decimal("1700.00"), Decimal("1800.00")
            ])
            self.assertEqual(report.expense.intercept, Decimal("1000.00"))
            self.assertEqual(report.expense.slope, Decimal("100.00"))
            self.assertEqual(report.expense.trend, "increasing")

            self.assertEqual(report.expense.evaluated_count, 3)
            self.assertEqual(report.expense.mape, Decimal("0.00"))
            self.assertEqual(report.expense.accuracy_status, "meets_target")
            self.assertEqual(report.income.mape, Decimal("0.00"))
            self.assertEqual(report.savings.mape, Decimal("0.00"))
            self.assertFalse(report.has_warning)
            self.assertTrue(report.expense.better_than_baseline)

            self.assertEqual(Transaction.objects.filter(date=date(2026, 6, 10)).first().amount, Decimal("1000.00"))

    def test_mape_above_threshold_triggers_warning_and_top_error(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            for m, amt in [(6, "1000"), (7, "1000"), (8, "1000"), (9, "1600"), (10, "1000")]:
                self._add(date(2026, m, 10), "expense", amt)
            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertIsNotNone(report.expense.mape)
            self.assertGreater(report.expense.mape, MAPE_TARGET_PERCENT)
            self.assertEqual(report.expense.accuracy_status, "warning")
            self.assertTrue(report.has_warning)
            self.assertEqual(report.expense.top_error_months[0].month, "2026-10")
            self.assertEqual(report.expense.top_error_months[0].percentage_error, Decimal("60.00"))

    def test_insufficient_historical_data(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self._add(date(2026, 10, 10), "expense", "500")
            self._add(date(2026, 11, 10), "expense", "600")
            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertFalse(report.expense.available)
            self.assertEqual(report.expense.accuracy_status, "unavailable")
            self.assertIn("at least 3", report.expense.message)

    def test_currency_normalization_and_api_outage_fallback(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self.fp.currency = "USD"
            self.fp.save(update_fields=["currency"])
            self._add(date(2026, 8, 10), "expense", "9000", currency="INR")   # $100
            self._add(date(2026, 9, 10), "expense", "100", currency="USD")    # $100
            self._add(date(2026, 10, 10), "expense", "90", currency="EUR")    # $100
            self._add(date(2026, 11, 10), "expense", "9000", currency="INR")  # $100
            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertEqual(report.currency, "USD")
            self.assertFalse(report.conversion_error)
            self.assertEqual(report.expense.predictions[0].value, Decimal("100.00"))
            self.assertEqual(report.expense.mape, Decimal("0.00"))

            cache.clear()
            with patch("apps.accounts.currencies.urllib.request.urlopen", side_effect=OSError("down")):
                err_report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
                self.assertTrue(err_report.conversion_error)
                self.assertFalse(err_report.expense.available)
                self.assertTrue(err_report.has_warning)

    def test_historical_snapshot_persisted_and_evaluated(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            for m, amt in [(6, "1000"), (7, "1100"), (8, "1200")]:
                self._add(date(2026, m, 10), "expense", amt)
            first = build_forecast_report(self.u, self.fp, as_of=date(2026, 9, 15), horizon_months=3)
            self.assertTrue(first.expense.available)

            self._add(date(2026, 10, 10), "expense", "1400")
            second = build_forecast_report(self.u, self.fp, as_of=date(2026, 11, 15), horizon_months=3)
            oct_snaps = [r for r in second.expense.snapshot_error_rows if r.month == "2026-10"]
            self.assertEqual(len(oct_snaps), 1)
            self.assertEqual(oct_snaps[0].source, "historical_snapshot")
            self.assertEqual(oct_snaps[0].actual, Decimal("1400.00"))
            self.assertEqual(oct_snaps[0].forecasted, Decimal("1400.00"))
            self.assertEqual(oct_snaps[0].absolute_error, Decimal("0.00"))

    def test_forecasting_page_renders_and_requires_login(self):
        url = reverse("finance:forecasting")
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.u)
        with override_settings(ML_MODEL_DIR=self.tmp):
            self._seed_linear_history()
            resp = self.client.get(url + "?horizon=2")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Cache-Control"], "no-store")
            self.assertContains(resp, "Linear Regression Forecasting")
            self.assertContains(resp, "4.5%")
            self.assertContains(resp, "forecast-chart")
            self.assertContains(resp, "Finsight analyses your past income and expenses")
            self.assertContains(resp, "Choose how many upcoming months you want to forecast.")
            self.assertContains(resp, "Estimated spending based on your previous expenses.")
            self.assertContains(resp, "Estimated earnings based on your previous income.")
            self.assertContains(resp, "Expected income remaining after expenses.")
            self.assertContains(resp, "Measures how closely previous predictions matched actual results.")
            self.assertContains(resp, "Solid lines show past actual values. Dashed lines show future predictions.")

    def test_horizon_options_return_exact_period_counts(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self._seed_linear_history()
            for h in (1, 2, 3):
                report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), horizon_months=h)
                self.assertEqual(len(report.expense.predictions), h)
                self.assertEqual(len(report.income.predictions), h)
                self.assertEqual(len(report.savings.predictions), h)
                self.assertEqual(report.chart_payload["expense"]["predictions"][0]["value"], float(report.expense.predictions[0].value))
                self.assertEqual(report.chart_payload["income"]["predictions"][0]["value"], float(report.income.predictions[0].value))
                self.assertEqual(report.chart_payload["savings"]["predictions"][0]["value"], float(report.savings.predictions[0].value))

    def test_negative_projected_savings_and_missing_income_isolation(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            for m, exp_amt in [(8, "4000"), (9, "4000"), (10, "4000"), (11, "4000")]:
                self._add(date(2026, m, 10), "expense", exp_amt)
            only_exp = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertTrue(only_exp.expense.available)
            self.assertEqual([p.value for p in only_exp.income.history], [Decimal("0.00")] * 4)
            self.assertEqual(only_exp.income.predictions[0].value, Decimal("0.00"))
            self.assertEqual(only_exp.savings.predictions[0].value, Decimal("-4000.00"))

            for m in (8, 9, 10, 11):
                self._add(date(2026, m, 5), "income", "500")
            neg_sav = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertEqual(neg_sav.savings.predictions[0].value, Decimal("-3500.00"))
            resp = self.client.get(reverse("finance:forecasting") + "?horizon=1")
            self.assertContains(resp, "-₹3,500.00")

    def test_shared_timeline_alignment_and_low_history_warning(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self._add(date(2026, 1, 5), "income", "2000")
            self._add(date(2026, 2, 5), "income", "2000")
            self._add(date(2026, 2, 10), "expense", "1000")
            self._add(date(2026, 3, 5), "income", "2000")
            self._add(date(2026, 3, 10), "expense", "1000")
            self._add(date(2026, 4, 5), "income", "2000")
            self._add(date(2026, 4, 10), "expense", "1000")
            self._add(date(2026, 5, 5), "income", "2000")
            self._add(date(2026, 5, 10), "expense", "1000")

            self._add(date(2026, 6, 5), "income", "9999")
            r5 = build_forecast_report(self.u, self.fp, as_of=date(2026, 6, 15))
            self.assertEqual(r5.complete_historical_months, 5)
            self.assertTrue(r5.low_history_warning)
            self.assertEqual(len(r5.expense.history), 5)
            self.assertEqual(len(r5.income.history), 5)
            self.assertEqual(len(r5.savings.history), 5)
            self.assertEqual(r5.expense.history[0].month, "2026-01")
            self.assertEqual(r5.expense.history[0].value, Decimal("0.00"))
            self.assertEqual(r5.savings.history[0].value, Decimal("2000.00"))

            self._add(date(2026, 6, 10), "expense", "1000")
            r6 = build_forecast_report(self.u, self.fp, as_of=date(2026, 7, 15))
            self.assertEqual(r6.complete_historical_months, 6)
            self.assertFalse(r6.low_history_warning)

    def test_negative_income_clamped_before_savings(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            for m, inc_amt in [(7, "1500"), (8, "1000"), (9, "500"), (10, "100")]:
                self._add(date(2026, m, 5), "income", inc_amt)
                self._add(date(2026, m, 10), "expense", "3000")
            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 11, 15), horizon_months=2)
            self.assertEqual(report.income.predictions[1].value, Decimal("0.00"))
            self.assertEqual(report.expense.predictions[1].value, Decimal("3000.00"))
            self.assertEqual(report.savings.predictions[1].value, Decimal("-3000.00"))

    def test_low_income_mape_and_mae_transparent_reporting(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self.assertEqual(TARGET_ERROR_PCT, 4.5)
            for m, amt in [(8, "500"), (9, "500"), (10, "500"), (11, "100")]:
                self._add(date(2026, m, 5), "income", amt)
            report = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19))
            self.assertEqual(report.income.mape, Decimal("400.00"))
            self.assertEqual(report.income.mae, Decimal("400.00"))
            self.assertEqual(report.income.accuracy_status, "warning")

            mae_with_zero = _compute_mae([100.0, 0.0], [120.0, 50.0], "INR")
            self.assertEqual(mae_with_zero, Decimal("35.00"))

            resp = self.client.get(reverse("finance:forecasting"))
            self.assertContains(resp, "FORECAST ACCURACY (MAPE)")
            self.assertContains(resp, "Target: ≤ 4.5% · Avg miss:")
            self.assertContains(resp, "Limited historical data: Fewer than 6 complete months")
            self.assertNotContains(resp, "WAPE")

    def test_accuracy_threshold_3_vs_6_percent(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            for m, amt in [(6, "1000"), (7, "1000"), (8, "1000"), (9, "1031")]:
                self._add(date(2026, m, 10), "expense", amt)
            r_ok = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertLessEqual(r_ok.expense.mape, MAPE_TARGET_PERCENT)
            self.assertEqual(r_ok.expense.accuracy_status, "meets_target")
            resp_ok = self.client.get(reverse("finance:forecasting"))
            self.assertContains(resp_ok, "Forecast MAPE is within the target of 4.5%.")

            Transaction.objects.filter(date=date(2026, 9, 10)).update(amount=Decimal("1064.00"))
            r_warn = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertGreater(r_warn.expense.mape, MAPE_TARGET_PERCENT)
            self.assertEqual(r_warn.expense.accuracy_status, "warning")
            resp_warn = self.client.get(reverse("finance:forecasting"))
            self.assertContains(resp_warn, "Forecast MAPE is above the target of 4.5%.")

    def test_transaction_add_edit_delete_updates_forecast(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            txs = [self._add(date(2026, m, 10), "expense", "1000") for m in (8, 9, 10, 11)]
            base = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertEqual(base.expense.predictions[0].value, Decimal("1000.00"))

            added = self._add(date(2026, 11, 20), "expense", "1000")
            after_add = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertGreater(after_add.expense.predictions[0].value, base.expense.predictions[0].value)

            added.amount = Decimal("2000.00")
            added.save(update_fields=["amount"])
            after_edit = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertGreater(after_edit.expense.predictions[0].value, after_add.expense.predictions[0].value)

            added.delete()
            after_del = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertEqual(after_del.expense.predictions[0].value, Decimal("1000.00"))

            txs[0].delete()
            txs[1].delete()
            too_few = build_forecast_report(self.u, self.fp, as_of=date(2026, 12, 19), persist_snapshots=False)
            self.assertFalse(too_few.expense.available)

    def test_view_handles_model_error_gracefully(self):
        with patch("apps.finance.forecast_views.build_forecast_report", side_effect=RuntimeError("boom")):
            resp = self.client.get(reverse("finance:forecasting"))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Unable to generate forecasts right now.")
