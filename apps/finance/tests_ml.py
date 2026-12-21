import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.accounts.services import get_active_finance_profile
from apps.finance.analytics.insights import generate_insights
import numpy as np
from django.urls import reverse
from sklearn.linear_model import LinearRegression

from apps.analytics.services import handoff
from apps.finance.ml.evaluation import (
    backtest_weekly,
    calculate_mape,
    evaluate_anomaly_bundle,
    evaluate_weekly_forecast,
)
from apps.finance.ml.features import transactions_frame
from apps.finance.ml.persistence import load_bundle
from apps.finance.ml.prediction import detect_anomalies, evaluate_expense_forecast, forecast_spending
from apps.finance.ml.training import train_anomaly_model
from apps.finance.models import Category, Transaction

User = get_user_model()
TODAY = date(2026, 10, 9)


class MLBase(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.u = User.objects.create_user("a@example.com", "pw-Str0ng-123!", first_name="A")
        self.fp = get_active_finance_profile(self.u)
        self.shop = Category.objects.get(user=self.u, name="Shopping")
        self.food = Category.objects.get(user=self.u, name="Food / Drinks")

    def add(self, n, amount_fn, cat=None, days_back_fn=lambda i: i):
        out = []
        for i in range(n):
            out.append(Transaction.objects.create(
                user=self.u, finance_profile=self.fp, category=cat or self.shop, kind="expense",
                amount=Decimal(amount_fn(i)), date=TODAY - timedelta(days=days_back_fn(i))))
        return out


class FallbackTests(MLBase):
    def test_rules_used_with_little_data_and_user_is_told(self):
        self.add(12, lambda i: 100 + i)
        big = self.add(1, lambda i: 5000, days_back_fn=lambda i: 1)[0]
        res = detect_anomalies(self.u, self.fp, since=TODAY - timedelta(days=30))
        self.assertEqual(res.method, "rules")
        self.assertIn("30", res.message)
        self.assertIn(big.pk, [a.transaction_id for a in res.anomalies])
        self.assertIsInstance(res.anomalies[0].amount, Decimal)

    def test_no_data(self):
        self.assertIn("No expenses", detect_anomalies(self.u, self.fp).message)

    def test_forecast_needs_data(self):
        self.add(4, lambda i: 100)
        f = forecast_spending(self.u, self.fp, TODAY)
        self.assertFalse(f.available)
        self.assertIn("10", f.message)


class IsolationForestTests(MLBase):
    def test_model_flags_outlier_and_persists(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self.add(45, lambda i: 90 + (i % 7) * 3, days_back_fn=lambda i: 2 + i)
            outlier = self.add(1, lambda i: 6000, days_back_fn=lambda i: 1)[0]
            res = detect_anomalies(self.u, self.fp, since=TODAY - timedelta(days=30))
            self.assertEqual(res.method, "isolation_forest")
            self.assertIn(outlier.pk, [a.transaction_id for a in res.anomalies])
            self.assertIn("×", res.anomalies[0].explanation)
            self.assertIsNotNone(load_bundle(self.u.pk, self.fp.pk))

    def test_evaluation_metrics(self):
        self.add(45, lambda i: 90 + (i % 7) * 3, days_back_fn=lambda i: 2 + i)
        df = transactions_frame(self.u, self.fp)
        bundle = train_anomaly_model(df)
        m = evaluate_anomaly_bundle(df, bundle)
        self.assertLessEqual(m["flagged_fraction"], 0.2)

    def test_regression_forecast_with_enough_history(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self.add(120, lambda i: 100, days_back_fn=lambda i: i)
            f = forecast_spending(self.u, self.fp, TODAY)
            self.assertTrue(f.available)
            self.assertEqual(f.method, "linear_regression")
            self.assertGreater(f.predicted_total, 0)


class InsightTests(MLBase):
    def test_empty_account_asks_for_data(self):
        kinds = [i.kind for i in generate_insights(self.u, self.fp, TODAY)]
        self.assertIn("data_needed", kinds)

    def test_category_increase_detected_from_real_data(self):
        Transaction.objects.create(user=self.u, finance_profile=self.fp, category=self.food, kind="expense",
                                   amount=Decimal("1000"), date=date(2026, 9, 3))
        Transaction.objects.create(user=self.u, finance_profile=self.fp, category=self.food, kind="expense",
                                   amount=Decimal("2000"), date=date(2026, 10, 3))
        items = generate_insights(self.u, self.fp, TODAY)
        up = [i for i in items if i.kind == "category_trend"]
        self.assertEqual(len(up), 1)
        self.assertIn("100% more on Food / Drinks", up[0].message)

    def test_no_comparison_invented_without_history(self):
        Transaction.objects.create(user=self.u, finance_profile=self.fp, category=self.food, kind="expense",
                                   amount=Decimal("2000"), date=date(2026, 10, 3))
        items = generate_insights(self.u, self.fp, TODAY)
        self.assertFalse([i for i in items if i.kind == "category_trend"])
        self.assertTrue([i for i in items if i.kind == "data_needed"])


class WalkForwardEvaluationTests(MLBase):
    def test_calculate_mape_formula_and_zero_handling(self):
        self.assertEqual(calculate_mape([100.0, 200.0], [110.0, 190.0]), 7.5)
        self.assertEqual(calculate_mape([100.0, 0.0, 200.0], [104.0, 50.0, 196.0]), 3.0)
        self.assertIsNone(calculate_mape([0.0, 0.0], [10.0, 20.0]))
        self.assertIsNone(calculate_mape([], []))
        self.assertIsNone(calculate_mape([float("nan"), 100.0], [10.0, float("inf")]))

    def test_linear_regression_walk_forward_matches_manual_calculation(self):
        weekly = np.array([100.0 + 10.0 * i for i in range(14)])
        res = evaluate_weekly_forecast(weekly, horizon_weeks=4, min_train_weeks=8, ma_window=4)
        self.assertEqual(res["status"], "available")
        self.assertEqual(res["n_observations"], 3)
        self.assertEqual(res["n_valid_mape"], 3)
        self.assertEqual(res["excluded_zero_count"], 0)
        self.assertEqual(res["mape"], 0.0)
        self.assertEqual(res["mae"], 0.0)
        self.assertEqual(res["accuracy"], 100.0)

        manual_actuals, manual_lr, manual_ma, manual_exp = [], [], [], []
        for end in range(8, 11):
            tr = weekly[:end]
            act = float(weekly[end:end + 4].sum())
            lr_p = float(LinearRegression().fit(np.arange(end).reshape(-1, 1), tr).predict(
                np.arange(end, end + 4).reshape(-1, 1)
            ).sum())
            ma_p = float(np.mean(tr[-4:]) * 4)
            exp_p = float(np.mean(tr) * 4)
            manual_actuals.append(act)
            manual_lr.append(round(lr_p, 2))
            manual_ma.append(round(ma_p, 2))
            manual_exp.append(round(exp_p, 2))

        self.assertEqual(res["actuals"], manual_actuals)
        self.assertEqual(res["predictions"], manual_lr)
        self.assertEqual(res["benchmarks"]["moving_average"]["predictions"], manual_ma)
        self.assertEqual(res["benchmarks"]["expanding_average"]["predictions"], manual_exp)
        self.assertEqual(res["benchmarks"]["moving_average"]["mape"], calculate_mape(manual_actuals, manual_ma))
        self.assertEqual(res["benchmarks"]["expanding_average"]["mape"], calculate_mape(manual_actuals, manual_exp))
        self.assertLess(res["mape"], res["benchmarks"]["moving_average"]["mape"])
        self.assertLess(res["mape"], res["benchmarks"]["expanding_average"]["mape"])

    def test_zero_actual_window_excluded_from_mape_included_in_mae(self):
        weekly = np.array([100.0] * 8 + [0.0] * 4 + [100.0] * 4)  
        res = evaluate_weekly_forecast(weekly, horizon_weeks=4, min_train_weeks=8)
        self.assertEqual(res["status"], "available")
        self.assertEqual(res["n_observations"], 5)
        self.assertEqual(res["excluded_zero_count"], 1)
        self.assertEqual(res["n_valid_mape"], 4)
        self.assertGreater(res["mae"], 0.0)

        all_zero = np.array([100.0] * 8 + [0.0] * 4)
        res_z = evaluate_weekly_forecast(all_zero, horizon_weeks=4, min_train_weeks=8)
        self.assertEqual(res_z["status"], "no_nonzero_actuals")
        self.assertIsNone(res_z["mape"])
        self.assertEqual(res_z["excluded_zero_count"], 1)
        self.assertEqual(res_z["mae"], 400.0)

    def test_no_future_data_leakage(self):
        base = np.array([100.0 + 5.0 * i for i in range(16)])
        altered = base.copy()
        altered[-1] = 999999.0  
        r1 = evaluate_weekly_forecast(base, horizon_weeks=4, min_train_weeks=8)
        r2 = evaluate_weekly_forecast(altered, horizon_weeks=4, min_train_weeks=8)
        self.assertEqual(r1["predictions"][:-1], r2["predictions"][:-1])
        self.assertEqual(r1["benchmarks"]["moving_average"]["predictions"][:-1],
                         r2["benchmarks"]["moving_average"]["predictions"][:-1])
        self.assertEqual(r1["benchmarks"]["expanding_average"]["predictions"][:-1],
                         r2["benchmarks"]["expanding_average"]["predictions"][:-1])

    def test_insufficient_data_and_invalid_inputs(self):
        short = np.array([100.0] * 10)  
        res = evaluate_weekly_forecast(short, horizon_weeks=4, min_train_weeks=8)
        self.assertEqual(res["status"], "insufficient_data")
        self.assertIsNone(res["mape"])
        self.assertIsNone(res["mae"])

        empty = evaluate_weekly_forecast(np.array([]))
        self.assertEqual(empty["status"], "insufficient_data")
        neg = evaluate_weekly_forecast(np.array([100.0] * 12 + [-50.0]))
        self.assertEqual(neg["status"], "insufficient_data")

    def test_existing_backtest_weekly_preserved(self):
        weekly = np.array([100.0 + 10.0 * i for i in range(10)])
        self.assertAlmostEqual(backtest_weekly(weekly, holdout=2), 0.0, places=6)
        self.assertIsNone(backtest_weekly(np.array([100.0] * 5)))

    def test_forecast_spending_and_analytics_api_share_canonical_evaluation(self):
        with override_settings(ML_MODEL_DIR=self.tmp):
            self.add(120, lambda i: 100, days_back_fn=lambda i: i)
            fc = forecast_spending(self.u, self.fp, TODAY)
            self.assertTrue(fc.available)
            self.assertEqual(fc.method, "linear_regression")
            self.assertIsNotNone(fc.evaluation)
            self.assertEqual(fc.evaluation["status"], "available")
            self.assertEqual(fc.evaluation["horizon_label"], "4-week multi-step total")

            direct = evaluate_expense_forecast(self.u, self.fp, TODAY)
            self.assertEqual(direct["mape"], fc.evaluation["mape"])
            self.assertEqual(direct["mae"], fc.evaluation["mae"])

            from django.utils import timezone
            tok = handoff.make_access_token(self.u, self.fp)
            api = self.client.get(reverse("analytics:data"), HTTP_AUTHORIZATION=f"Bearer {tok}")
            self.assertEqual(api.status_code, 200)
            body = api.json()
            self.assertIn("forecast_evaluation", body)
            api_fe = body["forecast_evaluation"]
            expected_now = evaluate_expense_forecast(self.u, self.fp, timezone.localdate())
            self.assertEqual(api_fe["mape"], expected_now["mape"])
            self.assertEqual(api_fe["mae"], expected_now["mae"])
            self.assertEqual(api_fe["method"], "linear_regression")
            self.assertIn("moving_average", api_fe["benchmarks"])
            self.assertIn("expanding_average", api_fe["benchmarks"])

    def test_streamlit_no_longer_attributes_expanding_mean_to_main_kpi(self):
        from pathlib import Path
        from django.conf import settings

        src = (Path(settings.BASE_DIR) / "streamlit_app" / "app.py").read_text(encoding="utf-8")
        self.assertIn('payload.get("forecast_evaluation")', src)
        self.assertNotIn("mape, accuracy = compute_forecast_mape(df)", src)
        self.assertIn("Forecast Evaluation & Baseline Benchmark (Linear Regression)", src)
