#!/usr/bin/env python3
"""金标准算例断言——发版闸（设计稿 5.6）。全绿才可发版。

算例口径：金额均为人民币元；含税输入按精确值算税后两位四舍五入。
法规参数以 rates.json（verified_at 2026-09-14）为准。
"""
import json
import unittest
from pathlib import Path

sys_path = str(Path(__file__).parent)
import sys

if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

import tax_calc as tc

PD = "2026-09-30"  # 有效期内测试所属期


class TestVatOutput(unittest.TestCase):
    def test_g1_goods_13_included(self):
        r = tc.cmd_vat_output({"amount": 1130000, "tax_included": True, "category": "goods"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["net_sales"], 1000000.00)
        self.assertEqual(r["result"]["output_tax"], 130000.00)

    def test_g2_reduced_9_included(self):
        r = tc.cmd_vat_output({"amount": 1090000, "tax_included": True, "category": "reduced"})
        self.assertEqual(r["result"]["output_tax"], 90000.00)

    def test_g3_services_6_included(self):
        r = tc.cmd_vat_output({"amount": 1060000, "tax_included": True, "category": "services"})
        self.assertEqual(r["result"]["output_tax"], 60000.00)

    def test_g3b_excluded_input(self):
        r = tc.cmd_vat_output({"amount": 1000000, "tax_included": False, "category": "goods"})
        self.assertEqual(r["result"]["output_tax"], 130000.00)

    def test_g3c_bad_category_rejected(self):
        r = tc.cmd_vat_output({"amount": 100, "category": "guess"})
        self.assertFalse(r["ok"])


# ===== 2026-09-15 P1+P1.5+P2 新增命令金标准 =====

class TestIitClassifiedPrepayExtended(unittest.TestCase):
    """个税分类所得四类扩域（v0.7）"""
    def test_g80_property_rent_non_housing(self):
        # 5000元租金非住房：(5000-0-0)×80%=4000 应税，×20%=800
        r = tc.cmd_iit_classified_prepay({"income": 5000, "income_type": "property_rent", "housing": False})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["withholding_tax"], 800.00)

    def test_g81_property_rent_housing(self):
        # 同上住房减按 10%：4000×10%=400
        r = tc.cmd_iit_classified_prepay({"income": 5000, "income_type": "property_rent", "housing": True})
        self.assertEqual(r["result"]["withholding_tax"], 400.00)

    def test_g82_property_rent_below_4000(self):
        # 3000-200(税费)-600(修缮≤800) = 2200, ≤4000: 2200-800=1400, ×20%=280
        r = tc.cmd_iit_classified_prepay({"income": 3000, "income_type": "property_rent", "taxes_paid": 200, "repair_fee": 600})
        self.assertEqual(r["result"]["withholding_tax"], 280.00)

    def test_g83_property_transfer(self):
        # 200000-150000-3000=47000, ×20%=9400
        r = tc.cmd_iit_classified_prepay({"income": 200000, "income_type": "property_transfer",
                                          "original_value": 150000, "reasonable_fees": 3000})
        self.assertEqual(r["result"]["withholding_tax"], 9400.00)

    def test_g84_dividend_interest(self):
        # 10000×20%=2000
        r = tc.cmd_iit_classified_prepay({"income": 10000, "income_type": "dividend_interest"})
        self.assertEqual(r["result"]["withholding_tax"], 2000.00)

    def test_g85_incidental(self):
        r = tc.cmd_iit_classified_prepay({"income": 10000, "income_type": "incidental"})
        self.assertEqual(r["result"]["withholding_tax"], 2000.00)


class TestIitAnnualRecon(unittest.TestCase):
    """综合所得年度汇算（v0.7）"""
    def test_g86_basic_withdrawal(self):
        # salary=300k, labor=20k×80%=16k, royalty=10k×80%×70%=5.6k, chartright=5k×80%=4k
        # 收入额=300000+16000+5600+4000=325600; −60000−24000−12000=229600 应税; 20%档−16920 = 29000
        r = tc.cmd_iit_annual_recon({
            "salary": 300000, "labor": 20000, "royalty": 10000, "chartright": 5000,
            "cum_special_deduction": 24000, "cum_special_additional_deduction": 12000,
            "already_paid": 28000, "period_date": "2026-12-31"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["annual_taxable_income"], 229600.00)
        self.assertEqual(r["result"]["annual_tax"], 29000.00)
        self.assertEqual(r["result"]["settlement_balance"], 1000.00)
        self.assertEqual(r["result"]["verdict"], "payable")

    def test_g87_refund_case(self):
        # 高额收入低税额→退税；工资 1M 无其他收入 − 6万基础 + 专项15万 = 790k 应税
        # 35%档（660k<790k≤960k）：790000×0.35−85920=276500−85920=190580; 已预扣 200000 → 退税 9420
        r = tc.cmd_iit_annual_recon({
            "salary": 1000000, "labor": 0, "royalty": 0, "chartright": 0,
            "cum_special_deduction": 150000, "already_paid": 200000, "period_date": "2026-12-31"})
        self.assertEqual(r["result"]["settlement_balance"], -9420.00)
        self.assertEqual(r["result"]["verdict"], "refund_due")


class TestCitAnnual(unittest.TestCase):
    """企税汇算清缴年度口径（v0.7）"""
    def test_g88_small_micro_payable(self):
        # 1M-300k=700k ≤300万, 员工50≤300, 资产4M≤5000万, 非限制 → 小微5% → 35000; 已预缴20k→应补15k
        r = tc.cmd_cit_annual({
            "income_total": 1000000, "deductions": 300000,
            "employees_avg": 50, "assets_avg": 4000000,
            "already_prepaid": 20000, "period_date": "2026-12-31"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["small_micro_qualified"], True)
        self.assertEqual(r["result"]["annual_tax"], 35000.00)
        self.assertEqual(r["result"]["settlement_balance"], 15000.00)
        self.assertEqual(r["result"]["verdict"], "payable")

    def test_g89_standard_over_3m(self):
        # taxable 4M → 25% → 1M; 不满足小微
        r = tc.cmd_cit_annual({
            "income_total": 5000000, "deductions": 1000000,
            "employees_avg": 200, "assets_avg": 30000000})
        self.assertEqual(r["result"]["small_micro_qualified"], False)
        self.assertEqual(r["result"]["scheme"], "standard_25pct")
        self.assertEqual(r["result"]["annual_tax"], 1000000.00)

    def test_g90_high_tech_only(self):
        # taxable 2M, 资产 80M 超小微→高新 15%→300k
        r = tc.cmd_cit_annual({
            "income_total": 3000000, "deductions": 1000000,
            "employees_avg": 200, "assets_avg": 80000000, "high_tech": True})
        self.assertEqual(r["result"]["scheme"], "high_tech_15pct")
        self.assertEqual(r["result"]["annual_tax"], 300000.00)


class TestVatExportRebate(unittest.TestCase):
    """出口免抵退（2026-11号公告·第五条）"""
    def test_g91_export_full_credit(self):
        # 内销销项50k, 进项80k, 出口FOB 1M, 征13% 退10%:
        # 不得免征 = 1M×3% - 0(无免税购进) = 30k; 应纳 = 50k-(80k-30k)=0; 留抵=0
        # 免抵退额=1M×10%=100k; 应退=0, 免抵=100k
        r = tc.cmd_vat_export_rebate({
            "domestic_output_tax": 50000, "input_vat": 80000,
            "export_fob_cny": 1000000, "levy_rate": 0.13, "rebate_rate": 0.10,
            "period_date": "2026-09-30"})
        self.assertEqual(r["result"]["non_deductible_input_vat"], 30000.00)
        self.assertEqual(r["result"]["retained_credit"], 0.0)
        self.assertEqual(r["result"]["rebate_quota"], 100000.00)
        self.assertEqual(r["result"]["refund_due"], 0.0)
        self.assertEqual(r["result"]["rebate_credit"], 100000.00)

    def test_g92_export_partial_refund(self):
        # 内销销项0, 进项50k, 出口FOB 1M, 13/10 → 不得免征30k; 应纳 = 0-(50k-30k)=-20k 留抵
        # 免抵退100k → 期末留抵20k ≤ 100k → 应退20k, 免抵80k
        r = tc.cmd_vat_export_rebate({
            "domestic_output_tax": 0, "input_vat": 50000,
            "export_fob_cny": 1000000, "levy_rate": 0.13, "rebate_rate": 0.10})
        self.assertEqual(r["result"]["retained_credit"], 20000.00)
        self.assertEqual(r["result"]["refund_due"], 20000.00)
        self.assertEqual(r["result"]["rebate_credit"], 80000.00)


class TestVatRetentionRefund(unittest.TestCase):
    """留抵退税（2025-7号·第七条）"""
    def test_g93_full_refund(self):
        # 1500000×0.85×100%=1275000
        r = tc.cmd_vat_retention_refund({
            "retained_credit": 1500000, "input_composition_ratio": 0.85, "policy_tier": "full"})
        self.assertEqual(r["result"]["allowed_refund"], 1275000.00)

    def test_g94_incremental_60(self):
        # 增量 = 2000000-1000000=1000000; ×0.9×60% = 540000
        r = tc.cmd_vat_retention_refund({
            "retained_credit": 2000000, "input_composition_ratio": 0.9,
            "policy_tier": "incremental_60", "incremental_base": 1000000})
        self.assertEqual(r["result"]["allowed_refund"], 540000.00)


class TestLandUseTax(unittest.TestCase):
    """城镇土地使用税（v0.7）"""
    def test_g95_basic(self):
        # 500m² × 8元/m² × 0.5(减半) = 2000
        r = tc.cmd_land_use_tax({
            "area_m2": 500, "annual_unit_amount": 8, "city_tier": "big_city",
            "subject": "small_micro_profit_enterprise", "period_date": "2026-09-30"})
        self.assertEqual(r["result"]["annual_tax"], 2000.00)
        self.assertTrue(r["result"]["reduction_applied"])

    def test_g96_out_of_range_rejected(self):
        # big_city 幅度 1.5-30, 传 50 → 拒绝
        r = tc.cmd_land_use_tax({
            "area_m2": 100, "annual_unit_amount": 50, "city_tier": "big_city",
            "subject": "small_micro_profit_enterprise", "period_date": "2026-09-30"})
        self.assertFalse(r["ok"])


class TestVehiclePurchaseTax(unittest.TestCase):
    """车辆购置税（v0.7）"""
    def test_g97_nev_half_capped(self):
        # 234000含税/(1.13)=207079.65 不含税; ×10%=20707.97; NEV 减半=10353.99(未超1.5万); 税=10353.98
        r = tc.cmd_vehicle_purchase_tax({
            "price": 234000, "tax_included": True, "source": "purchase",
            "nev": True, "period_date": "2026-12-31"})
        self.assertEqual(r["result"]["scheme"], "nev_half_capped")
        self.assertEqual(r["result"]["relief_applied"], 10353.99)
        self.assertEqual(r["result"]["tax"], 10353.98)

    def test_g98_nev_half_capped_at_cap(self):
        # 价更高→减半超过1.5万时按1.5万封顶
        # 500000/(1.13)=442478 不含税; ×10%=44248; 减半=22124 > 15000 cap; relief=15000
        r = tc.cmd_vehicle_purchase_tax({
            "price": 500000, "tax_included": True, "source": "purchase",
            "nev": True, "period_date": "2026-12-31"})
        self.assertEqual(r["result"]["scheme"], "nev_half_capped")
        self.assertEqual(r["result"]["relief_applied"], 15000.00)

    def test_g99_nev_expired_2028(self):
        # 2028 后 → NEV 减免过期→full
        r = tc.cmd_vehicle_purchase_tax({
            "price": 234000, "tax_included": True, "source": "purchase",
            "nev": True, "period_date": "2028-06-30"})
        self.assertEqual(r["result"]["scheme"], "full_10pct_nev_expired")


class TestVehicleVesselTax(unittest.TestCase):
    """车船税（v0.7）"""
    def test_g100_passenger_in_range(self):
        r = tc.cmd_vehicle_vessel_tax({
            "kind": "passenger", "unit_amount": 420, "displacement_l": 1.8,
            "quantity": 1, "subject": "small_micro_profit_enterprise",
            "period_date": "2026-09-30"})
        self.assertEqual(r["result"]["annual_tax"], 420.00)

    def test_g101_passenger_out_of_range_rejected(self):
        r = tc.cmd_vehicle_vessel_tax({
            "kind": "passenger", "unit_amount": 1000, "displacement_l": 1.8,
            "quantity": 1, "subject": "small_micro_profit_enterprise",
            "period_date": "2026-09-30"})
        self.assertFalse(r["ok"])

    def test_g102_trailer_factor(self):
        # 挂车按货车×50%
        r = tc.cmd_vehicle_vessel_tax({
            "kind": "truck", "unit_amount": 60, "quantity": 1, "trailer": True,
            "subject": "small_micro_profit_enterprise", "period_date": "2026-09-30"})
        self.assertEqual(r["result"]["annual_tax"], 30.00)


class TestConsumptionTax(unittest.TestCase):
    """消费税（v0.7）"""
    def test_g103_consigned_compound(self):
        # 受托加工复合: (50000+10000+1000×0.5)/(1-0.20)=(60000+500)/0.8=75625; 75625×0.2+1000×0.5=15125+500=15625
        r = tc.cmd_consumption_tax({
            "mode": "compound", "scenario": "consigned_processing",
            "material_cost": 50000, "processing_fee": 10000, "sales_quantity": 1000,
            "proportional_rate": 0.20, "specific_rate": 0.5})
        self.assertEqual(r["result"]["sales_amount"], 75625.00)
        self.assertEqual(r["result"]["tax"], 15625.00)

    def test_g104_ad_valorem_with_deduction(self):
        # 普通销售 100000 × 0.20 = 20000; 扣除已纳税 5000 → 15000
        r = tc.cmd_consumption_tax({
            "mode": "ad_valorem", "scenario": "sale",
            "sales_amount": 100000, "proportional_rate": 0.20,
            "deductible_prior_tax": 5000})
        self.assertEqual(r["result"]["tax"], 15000.00)


# ===== 2026-09-15 v1.4 新增：跨境零税率13类 + 差额征税 + 5%征收率 =====

class TestVatOutputExtended(unittest.TestCase):
    """vat-output 扩展：跨境零税率校验/差额扣除/5%征收率覆盖（v1.4）"""
    def test_g105_zero_rate_cross_border_valid(self):
        # 跨境软件服务零税率（实施条例第九条第一款第七项）
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "zero",
                              "cross_border_service_type": "broadcast_film_software"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["output_tax"], 0.0)
        self.assertEqual(r["result"]["scheme"], "zero_rate_cross_border")

    def test_g106_zero_rate_invalid_type_rejected(self):
        # 类别不在13类列示范围
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "zero",
                              "cross_border_service_type": "general_trade"})
        self.assertFalse(r["ok"])
        self.assertIn("cross_border_service_type", r.get("error", ""))

    def test_g107_zero_rate_missing_type_rejected(self):
        # category=zero 但未传类型
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "zero"})
        self.assertFalse(r["ok"])

    def test_g108_allowance_financial_instruments(self):
        # 金融商品转让：买入价 8万 → 卖出 10万 差 2万 ×6%(services) = 1200
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "services",
                              "allowance": {"category": "financial_instruments_transfer",
                                             "amount": 80000, "voucher": "买入结算单 X001"}})
        self.assertTrue(r["ok"])
        # 净额 20000 / 1.06 ≈ 18867.92 ×6% ≈ 1132.08
        self.assertEqual(r["result"]["net_sales"], 18867.92)
        self.assertEqual(r["result"]["output_tax"], 1132.08)
        self.assertEqual(r["result"]["scheme"], "allowance_after_deduction")

    def test_g109_allowance_construction_subcontract(self):
        # 建筑服务差额：合同价 100万（含税）分包 60万（含税）→ 净 40万
        r = tc.cmd_vat_output({"amount": 1000000, "tax_included": True, "category": "reduced",
                              "allowance": {"category": "construction_subcontract",
                                             "amount": 600000, "voucher": "分包结算单 B001"}})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["allowance_amount"], 600000.00)

    def test_g110_5pct_levy_rate(self):
        # 不动产销售自行开发按5%
        r = tc.cmd_vat_output({"amount": 1050000, "tax_included": True, "category": "reduced",
                              "apply_5pct_levy_rate": True})
        self.assertTrue(r["ok"])
        # 1050000/(1+0.05)=1000000 ×5%=50000
        self.assertEqual(r["result"]["net_sales"], 1000000.00)
        self.assertEqual(r["result"]["output_tax"], 50000.00)
        self.assertEqual(r["result"]["scheme"], "5pct_levy_rate")

    def test_g111_allowance_exceeds_amount_rejected(self):
        # 差额扣除超 amount → 拒绝
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "services",
                              "allowance": {"category": "financial_instruments_transfer",
                                             "amount": 200000}})
        self.assertFalse(r["ok"])

    def test_g112_allowance_invalid_category_rejected(self):
        r = tc.cmd_vat_output({"amount": 100000, "tax_included": True, "category": "services",
                              "allowance": {"category": "unknown_thing", "amount": 10000}})
        self.assertFalse(r["ok"])


class TestVatOutputAllowance(unittest.TestCase):
    """差额征税（财政部 税务总局公告销售额口径·第一条 各款）"""
    def test_g118_allowance_passenger_station(self):
        # 一般纳税人 客运场站：全含税 100万，付承运方 60万，余额 40万按 9% 销项税
        # (1000000-600000)/(1+0.09)=366972.48 ×9%=33027.52
        r = tc.cmd_vat_output({"amount": 1000000, "tax_included": True, "category": "reduced",
                              "allowance": {"category": "passenger_station", "amount": 600000,
                                             "voucher": "承运方发票 T001"}})
        self.assertEqual(r["result"]["net_sales"], 366972.48)
        self.assertEqual(r["result"]["output_tax"], 33027.52)

    def test_g119_allowance_air_transport(self):
        # 航空运输：全含税 50万 - 代售其他航司票款 20万 = 30万销项基数；6% 服务
        # 300000/(1.06)=283018.87 ×6%=16981.13
        r = tc.cmd_vat_output({"amount": 500000, "tax_included": True, "category": "services",
                              "allowance": {"category": "air_transport", "amount": 200000,
                                             "voucher": "BSP对账单 B001"}})
        self.assertEqual(r["result"]["net_sales"], 283018.87)
        self.assertEqual(r["result"]["output_tax"], 16981.13)

    def test_g120_allowance_visa_agent(self):
        # 签证代理：全含税 10000 - 外交部签证费 8000 = 2000 / 1.06 = 1886.79 ×6%=113.21
        r = tc.cmd_vat_output({"amount": 10000, "tax_included": True, "category": "services",
                              "allowance": {"category": "visa_agent", "amount": 8000,
                                             "voucher": "外交部收费凭证 V001"}})
        self.assertEqual(r["result"]["net_sales"], 1886.79)
        self.assertEqual(r["result"]["output_tax"], 113.21)

    def test_g121_allowance_financial_instruments_warning(self):
        # 金融商品转让：必须触发"不得开专票"警示
        r = tc.cmd_vat_output({"amount": 200000, "tax_included": True, "category": "services",
                              "allowance": {"category": "financial_instruments_transfer",
                                             "amount": 150000, "voucher": "买入结算单 F001"}})
        self.assertEqual(r["result"]["output_tax"], 2830.19)
        self.assertTrue(any("不得开具增值税专用发票" in w for w in r["warnings"]))

    def test_g122_allowance_old_real_estate(self):
        # 老项目转让：差额 100万含税 - 地价 60万 = 40万，按 5% 征收率
        r = tc.cmd_vat_output({"amount": 1000000, "tax_included": True, "category": "reduced",
                              "apply_5pct_levy_rate": True,
                              "allowance": {"category": "old_real_estate_transfer",
                                             "amount": 600000, "voucher": "土地证/原合同 O001"}})
        # 净额 400000 / 1.05 = 380952.38 × 5% = 19047.62
        self.assertEqual(r["result"]["net_sales"], 380952.38)
        self.assertEqual(r["result"]["output_tax"], 19047.62)


class TestVatOutputExempt(unittest.TestCase):
    """vat-output 免税路径（增值税法第二十四条9类）"""
    def test_g113_exempt_agricultural(self):
        r = tc.cmd_vat_output({"amount": 50000, "tax_included": True, "category": "goods",
                              "exempt": True, "exempt_category": "agricultural_self_produced"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["output_tax"], 0.0)
        self.assertEqual(r["result"]["scheme"], "exempt_vat_law_24")
        self.assertEqual(r["result"]["exempt_category"], "agricultural_self_produced")

    def test_g114_exempt_medical(self):
        r = tc.cmd_vat_output({"amount": 10000, "tax_included": True, "category": "services",
                              "exempt": True, "exempt_category": "medical_service"})
        self.assertEqual(r["result"]["output_tax"], 0.0)

    def test_g115_exempt_individual_secondhand_excluded(self):
        # tax_included=False 不含税 5万 ×13% 应有销项税,exempt=True 强制归零
        r = tc.cmd_vat_output({"amount": 50000, "tax_included": False, "category": "goods",
                              "exempt": True, "exempt_category": "individual_secondhand"})
        self.assertEqual(r["result"]["output_tax"], 0.0)
        self.assertEqual(r["result"]["net_sales"], 50000.00)

    def test_g116_exempt_missing_category_rejected(self):
        r = tc.cmd_vat_output({"amount": 1000, "tax_included": True, "category": "goods", "exempt": True})
        self.assertFalse(r["ok"])

    def test_g117_exempt_invalid_category_rejected(self):
        r = tc.cmd_vat_output({"amount": 1000, "tax_included": True, "category": "goods",
                              "exempt": True, "exempt_category": "fictitious"})
        self.assertFalse(r["ok"])


class TestVatGeneralPeriod(unittest.TestCase):
    def test_g4_payable(self):
        r = tc.cmd_vat_general_period({
            "output_amounts": [{"amount": 1130000, "tax_included": True, "category": "goods"}],
            "input_vat": 40000, "period_date": PD})
        self.assertEqual(r["result"]["payable"], 90000.00)
        self.assertEqual(r["result"]["retained_credit"], 0.0)

    def test_g5_retained_credit(self):
        r = tc.cmd_vat_general_period({
            "output_amounts": [{"amount": 1130000, "tax_included": True, "category": "goods"}],
            "input_vat": 150000, "period_date": PD})
        self.assertEqual(r["result"]["payable"], 0.0)
        self.assertEqual(r["result"]["retained_credit"], 20000.00)


class TestVatSmallScale(unittest.TestCase):
    def test_g6a_below_threshold_exempt(self):
        # 含税 99000 → 不含税 98019.80 < 100000 → 未达到起征点，免征
        r = tc.cmd_vat_small_scale({"sales": 99000, "tax_included": True, "period": "month", "period_date": PD})
        self.assertEqual(r["result"]["verdict"], "exempt_below_threshold")
        self.assertEqual(r["result"]["tax"], 0.0)

    def test_g6b_at_threshold_full_tax_1pct(self):
        # 含税 105000 → 不含税 103960.40 ≥ 100000 → 达到，全额按 1%
        r = tc.cmd_vat_small_scale({"sales": 105000, "tax_included": True, "period": "month", "period_date": PD})
        self.assertEqual(r["result"]["verdict"], "full_tax_at_or_above_threshold")
        self.assertEqual(r["result"]["net_sales"], 103960.40)
        self.assertEqual(r["result"]["tax"], 1039.60)

    def test_g6c_quarter_threshold(self):
        # 季含税 300000 → 不含税 297029.70 < 300000 → 免征
        r = tc.cmd_vat_small_scale({"sales": 300000, "tax_included": True, "period": "quarter", "period_date": PD})
        self.assertEqual(r["result"]["verdict"], "exempt_below_threshold")

    def test_g7_waive_relief_levy_3(self):
        # 放弃减按 → 3% 征收率：含税 103000 → 不含税 100000 → 税 3000
        r = tc.cmd_vat_small_scale({"sales": 103000, "tax_included": True, "period": "month",
                                    "waive_relief": True, "period_date": PD})
        self.assertEqual(r["result"]["net_sales"], 100000.00)
        self.assertEqual(r["result"]["tax"], 3000.00)
        self.assertTrue(r["result"]["relief_waived"])

    def test_g10_expired_rule_rejected(self):
        # 优惠/起征点均至 2027-12-31，其后禁止按旧口径（铁律 3）
        r = tc.cmd_vat_small_scale({"sales": 105000, "period": "month", "period_date": "2028-03-01"})
        self.assertFalse(r["ok"])
        self.assertIn("已过有效期", r["error"])

    def test_g11_missing_field(self):
        r = tc.cmd_vat_small_scale({"period": "month"})
        self.assertFalse(r["ok"])
        self.assertIn("sales", r["missing"])


class TestSurtax(unittest.TestCase):
    def test_g8_general_enterprise_no_reduction(self):
        r = tc.cmd_surtax({"paid_vat": 90000, "location": "city", "subject": "other", "period_date": PD})
        self.assertEqual(r["result"]["urban_construction"], 6300.00)
        self.assertEqual(r["result"]["education_surcharge"], 2700.00)
        self.assertEqual(r["result"]["local_education_surcharge"], 1800.00)
        self.assertEqual(r["result"]["total"], 10800.00)

    def test_g9_small_scale_half(self):
        r = tc.cmd_surtax({"paid_vat": 90000, "location": "city", "subject": "small_scale_taxpayer",
                           "period_date": PD})
        self.assertTrue(r["result"]["reduction_applied"])
        self.assertEqual(r["result"]["total"], 5400.00)

    def test_g9b_county_location(self):
        # 县城镇 5%：90000×5%÷2=2250 + 90000×3%÷2=1350 + 90000×2%÷2=900 → 4500
        r = tc.cmd_surtax({"paid_vat": 90000, "location": "county_town", "subject": "small_scale_taxpayer",
                           "period_date": PD})
        self.assertEqual(r["result"]["total"], 4500.00)

    def test_g9c_expired_reduction_rejected(self):
        r = tc.cmd_surtax({"paid_vat": 90000, "location": "city", "subject": "small_scale_taxpayer",
                           "period_date": "2028-03-01"})
        self.assertFalse(r["ok"])


class TestCitPrepay(unittest.TestCase):
    def test_c1_small_micro_qualified(self):
        # 利润 200万、300人、4800万 → 小微 → 200万×25%×20% = 10万
        r = tc.cmd_cit_prepay({"actual_profit_cum": 2000000, "employees_avg": 300,
                               "assets_avg": 48000000, "period_date": PD})
        self.assertTrue(r["result"]["small_micro_qualified"])
        self.assertEqual(r["result"]["tax"], 100000.00)
        self.assertEqual(r["result"]["scheme"], "small_micro_5pct")

    def test_c2_profit_over_cap_loses_status(self):
        # 利润 300.01万 > 300万 → 不满足小微 → 全额 25%
        r = tc.cmd_cit_prepay({"actual_profit_cum": 3000100, "employees_avg": 100,
                               "assets_avg": 10000000, "period_date": PD})
        self.assertFalse(r["result"]["small_micro_qualified"])
        self.assertEqual(r["result"]["tax"], 750025.00)
        self.assertIn("taxable_within_cap", r["result"]["conditions_failed"])

    def test_c3_boundary_300w(self):
        # 恰好 300万 → 小微 → 15万
        r = tc.cmd_cit_prepay({"actual_profit_cum": 3000000, "employees_avg": 100,
                               "assets_avg": 10000000, "period_date": PD})
        self.assertTrue(r["result"]["small_micro_qualified"])
        self.assertEqual(r["result"]["tax"], 150000.00)

    def test_c4_restricted_industry(self):
        r = tc.cmd_cit_prepay({"actual_profit_cum": 1000000, "employees_avg": 50,
                               "assets_avg": 5000000, "restricted_industry": True, "period_date": PD})
        self.assertFalse(r["result"]["small_micro_qualified"])
        self.assertEqual(r["result"]["tax"], 250000.00)

    def test_c5_expired(self):
        r = tc.cmd_cit_prepay({"actual_profit_cum": 1000000, "employees_avg": 50,
                               "assets_avg": 5000000, "period_date": "2028-03-01"})
        self.assertFalse(r["ok"])


class TestIitWithholding(unittest.TestCase):
    def test_i1_first_month_basic(self):
        # 1月：收入10000 - 减除5000 - 社保1000 - 专项附加1000 = 3000 → 3% → 90
        r = tc.cmd_iit_withholding({"cum_income": 10000, "months": 1, "cum_special_deduction": 1000,
                                    "cum_special_additional_deduction": 1000})
        self.assertEqual(r["result"]["cum_taxable"], 3000.00)
        self.assertEqual(r["result"]["current_due"], 90.00)
        self.assertEqual(r["result"]["bracket_rate"], 0.03)

    def test_i2_cumulative_offset(self):
        # 3月累计：收入30000 - 减除15000 - 社保3000 - 附加3000 = 9000 → 累计270，已预扣270 → 本期0
        r = tc.cmd_iit_withholding({"cum_income": 30000, "months": 3, "cum_special_deduction": 3000,
                                    "cum_special_additional_deduction": 3000, "cum_withheld": 270})
        self.assertEqual(r["result"]["cumulative_tax"], 270.00)
        self.assertEqual(r["result"]["current_due"], 0.00)

    def test_i3_bracket_jump(self):
        # 累计收入71000-减除25000-社保3000-附加3000 = 应纳税所得额40000 → 10%档：4000-2520=1480；已预扣900 → 本期580
        r = tc.cmd_iit_withholding({"cum_income": 71000, "months": 5, "cum_special_deduction": 3000,
                                    "cum_special_additional_deduction": 3000, "cum_withheld": 900})
        self.assertEqual(r["result"]["cum_taxable"], 40000.00)
        self.assertEqual(r["result"]["cumulative_tax"], 1480.00)
        self.assertEqual(r["result"]["current_due"], 580.00)
        self.assertEqual(r["result"]["bracket_rate"], 0.10)

    def test_i4_negative_balance_no_refund(self):
        # 累计30，已预扣100 → 本期0，负余额70暂不退税
        r = tc.cmd_iit_withholding({"cum_income": 6000, "months": 1, "cum_withheld": 100})
        self.assertEqual(r["result"]["verdict"], "negative_balance_no_refund")
        self.assertEqual(r["result"]["current_due"], 0.0)
        self.assertEqual(r["result"]["negative_balance"], 70.0)


class TestIitClassifiedPrepay(unittest.TestCase):
    # ---- 劳务报酬（表二累进） ----
    def test_l1_labor_small_income_minus_800(self):
        # CPA讲义综合案例-2：3000−800=2200 ×20% = 440
        r = tc.cmd_iit_classified_prepay({"income": 3000, "income_type": "labor"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["taxable_income"], 2200.00)
        self.assertEqual(r["result"]["withholding_tax"], 440.00)

    def test_l2_labor_80pct_then_tier2(self):
        # CPA讲义综合案例-3/税务师税法二P14：30000×80%=24000 → 30%−2000 = 5200
        r = tc.cmd_iit_classified_prepay({"income": 30000, "income_type": "labor"})
        self.assertEqual(r["result"]["expense_deduction"], 6000.00)
        self.assertEqual(r["result"]["applied_rate"], 0.30)
        self.assertEqual(r["result"]["withholding_tax"], 5200.00)

    def test_l3_labor_boundary_4000_small_income(self):
        # ≤4000 含本数 → 减 800：4000−800=3200 ×20% = 640
        r = tc.cmd_iit_classified_prepay({"income": 4000, "income_type": "labor"})
        self.assertEqual(r["result"]["expense_deduction"], 800.00)
        self.assertEqual(r["result"]["withholding_tax"], 640.00)

    def test_l4_labor_boundary_tier1_at_20000_taxable(self):
        # 应纳税所得额恰 20000 → 表二第一级含本数：25000×80%=20000 ×20% = 4000
        r = tc.cmd_iit_classified_prepay({"income": 25000, "income_type": "labor"})
        self.assertEqual(r["result"]["applied_rate"], 0.20)
        self.assertEqual(r["result"]["withholding_tax"], 4000.00)

    def test_l5_labor_tier2_just_above(self):
        # 25001 → 应纳税所得额 20000.8 → 30% 档：20000.8×30%−2000 = 4000.24
        r = tc.cmd_iit_classified_prepay({"income": 25001, "income_type": "labor"})
        self.assertEqual(r["result"]["applied_rate"], 0.30)
        self.assertEqual(r["result"]["withholding_tax"], 4000.24)

    def test_l6_labor_tier3_high_income(self):
        # 80000×80%=64000 → 40%−7000 = 18600
        r = tc.cmd_iit_classified_prepay({"income": 80000, "income_type": "labor"})
        self.assertEqual(r["result"]["applied_rate"], 0.40)
        self.assertEqual(r["result"]["withholding_tax"], 18600.00)

    # ---- 稿酬（80% 再×70%，20% 比例） ----
    def test_l7_royalty_30000(self):
        # 税务师税法二P13例题：30000×80%×70%=16800 ×20% = 3360
        r = tc.cmd_iit_classified_prepay({"income": 30000, "income_type": "royalty"})
        self.assertEqual(r["result"]["royalty_factor"], 0.7)
        self.assertEqual(r["result"]["taxable_income"], 16800.00)
        self.assertEqual(r["result"]["withholding_tax"], 3360.00)

    def test_l8_royalty_20000(self):
        # 税务师税法二P13例题：20000×80%×70%=11200 ×20% = 2240
        r = tc.cmd_iit_classified_prepay({"income": 20000, "income_type": "royalty"})
        self.assertEqual(r["result"]["withholding_tax"], 2240.00)

    # ---- 特许权使用费（80%，20% 比例） ----
    def test_l9_chartright_30000(self):
        # 30000×80%=24000 ×20% = 4800
        r = tc.cmd_iit_classified_prepay({"income": 30000, "income_type": "chartright"})
        self.assertNotIn("royalty_factor", r["result"])
        self.assertEqual(r["result"]["taxable_income"], 24000.00)
        self.assertEqual(r["result"]["withholding_tax"], 4800.00)

    def test_l10_chartright_boundary_4000(self):
        # 4000 含本数减 800 → 3200×20% = 640（费用减除规则三类一致）
        r = tc.cmd_iit_classified_prepay({"income": 4000, "income_type": "chartright"})
        self.assertEqual(r["result"]["expense_deduction"], 800.00)
        self.assertEqual(r["result"]["withholding_tax"], 640.00)

    # ---- 输入校验与强制提示 ----
    def test_l11_invalid_inputs(self):
        self.assertFalse(tc.cmd_iit_classified_prepay({})["ok"])
        self.assertFalse(tc.cmd_iit_classified_prepay({"income": 0, "income_type": "labor"})["ok"])
        self.assertFalse(tc.cmd_iit_classified_prepay({"income": 100, "income_type": "salary"})["ok"])

    def test_l12_special_case_warnings(self):
        # 特殊情形声明（实习生/保险佣金/平台从业人员累计预扣法）必须随结果输出
        r = tc.cmd_iit_classified_prepay({"income": 30000, "income_type": "labor"})
        self.assertTrue(any("累计预扣法" in w for w in r["warnings"]))
        self.assertTrue(any("汇算清缴" in w for w in r["warnings"]))
        self.assertTrue(any("非居民" in w for w in r["warnings"]))


class TestStampDuty(unittest.TestCase):
    def test_s1_sales_contract(self):
        r = tc.cmd_stamp_duty({"item": "sales_contract", "amount": 1000000, "subject": "other", "period_date": PD})
        self.assertEqual(r["result"]["tax"], 300.00)

    def test_s2_small_micro_half(self):
        r = tc.cmd_stamp_duty({"item": "sales_contract", "amount": 1000000,
                               "subject": "small_scale_taxpayer", "period_date": PD})
        self.assertTrue(r["result"]["reduction_applied"])
        self.assertEqual(r["result"]["tax"], 150.00)

    def test_s3_securities_no_half(self):
        # 六税两费减半不含证券交易印花税（12号公告第二条）
        r = tc.cmd_stamp_duty({"item": "securities_transaction", "amount": 1000000,
                               "subject": "small_scale_taxpayer", "period_date": PD})
        self.assertFalse(r["result"]["reduction_applied"])
        self.assertEqual(r["result"]["tax"], 1000.00)

    def test_s4_loan_contract(self):
        r = tc.cmd_stamp_duty({"item": "loan_contract", "amount": 10000000, "subject": "other", "period_date": PD})
        self.assertEqual(r["result"]["tax"], 5000.00)

    def test_s5_business_books_hint(self):
        r = tc.cmd_stamp_duty({"item": "business_books", "amount": 2000000, "subject": "other", "period_date": PD})
        self.assertEqual(r["result"]["tax"], 500.00)
        self.assertTrue(any("印花税法" in w for w in r["warnings"]))

    def test_s6_bad_item(self):
        r = tc.cmd_stamp_duty({"item": "guess", "amount": 100, "subject": "other"})
        self.assertFalse(r["ok"])


class TestMinorTaxes(unittest.TestCase):
    def test_m1_disability_fund_tier_90(self):
        # 50人，安排0残疾人，年均工资 100000，比例 1.5% → gap=0.75 → 全额 75000 → 90% = 67500
        r = tc.cmd_disability_fund({"headcount_prev_year": 50, "avg_wage_prev_year": 100000,
                                    "disabled_employed": 0, "period_date": PD})
        self.assertEqual(r["result"]["tier"], "tier_90pct")
        self.assertEqual(r["result"]["fund"], 67500.00)

    def test_m2_disability_fund_tier_50(self):
        # 50人安排1人=2%≥1%但未达1.5% → gap=50×0.015−1=−0.25？错：50×0.015=0.75−1=负→比例达标 fund=0
        r = tc.cmd_disability_fund({"headcount_prev_year": 200, "avg_wage_prev_year": 100000,
                                    "disabled_employed": 2, "period_date": PD})
        # 200×1.5%=3, gap=3−2=1 → 全额 100000 → 2/200=1%≥1% → 50% = 50000
        self.assertEqual(r["result"]["tier"], "half_50pct")
        self.assertEqual(r["result"]["fund"], 50000.00)

    def test_m3_disability_fund_exempt_30(self):
        r = tc.cmd_disability_fund({"headcount_prev_year": 30, "avg_wage_prev_year": 100000,
                                    "disabled_employed": 0, "period_date": PD})
        self.assertEqual(r["result"]["verdict"], "exempt_below_30")
        self.assertEqual(r["result"]["fund"], 0.0)

    def test_m4_property_tax_ad_valorem_half(self):
        # 原值 200 万，扣除比例 30% → 余值 140 万 ×1.2% = 16800 → 小微减半 8400
        r = tc.cmd_property_tax({"mode": "ad_valorem", "original_value": 2000000, "deduction_ratio": 0.3,
                                 "subject": "small_micro_profit_enterprise", "period_date": PD})
        self.assertTrue(r["result"]["reduction_applied"])
        self.assertEqual(r["result"]["annual_tax"], 8400.00)

    def test_m5_property_tax_rental(self):
        r = tc.cmd_property_tax({"mode": "rental", "annual_rent": 100000, "subject": "other", "period_date": PD})
        self.assertEqual(r["result"]["annual_tax"], 12000.00)

    def test_m6_property_tax_bad_ratio(self):
        r = tc.cmd_property_tax({"mode": "ad_valorem", "original_value": 100, "deduction_ratio": 0.5,
                                 "subject": "other"})
        self.assertFalse(r["ok"])


class TestLandVat(unittest.TestCase):
    def test_lv1_tier1_under_50(self):
        # 增值额 499000 / 扣除 1000000 = 49.9% → 30% 档：499000×30% = 149700
        r = tc.cmd_land_vat({"revenue": 1499000, "deductions": 1000000})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["tier_rate"], 0.30)
        self.assertEqual(r["result"]["tax"], 149700.00)

    def test_lv2_tier2_boundary_at_100(self):
        # 增值率恰 100% → 「未超过100%」含本数（细则第十条）→ 40% 档速算：1000000×40%−1000000×5% = 350000
        r = tc.cmd_land_vat({"revenue": 2000000, "deductions": 1000000})
        self.assertEqual(r["result"]["tier_rate"], 0.40)
        self.assertEqual(r["result"]["tax"], 350000.00)

    def test_lv3_tier3_boundary_at_200(self):
        # 增值率恰 200% → 50% 档速算：2000000×50%−1000000×15% = 850000
        r = tc.cmd_land_vat({"revenue": 3000000, "deductions": 1000000})
        self.assertEqual(r["result"]["tier_rate"], 0.50)
        self.assertEqual(r["result"]["tax"], 850000.00)

    def test_lv4_tier4_above_200(self):
        # 增值率 300% → 60% 档速算：3000000×60%−1000000×35% = 1450000
        r = tc.cmd_land_vat({"revenue": 4000000, "deductions": 1000000})
        self.assertEqual(r["result"]["tier_rate"], 0.60)
        self.assertEqual(r["result"]["quick_deduction_amount"], 350000.00)
        self.assertEqual(r["result"]["tax"], 1450000.00)

    def test_lv5_quick_deduction_equals_tiered(self):
        # 速算扣除验证：增值率 128.5% → 快算法 1285000×50%−1000000×15% = 492500
        # 分级算法 500000×30%+500000×40%+285000×50% 必须相等
        r = tc.cmd_land_vat({"revenue": 2285000, "deductions": 1000000})
        self.assertEqual(r["result"]["tier_rate"], 0.50)
        self.assertEqual(r["result"]["tax"], 492500.00)
        tiered = 500000 * 0.30 + 500000 * 0.40 + 285000 * 0.50
        self.assertEqual(r["result"]["tax"], tiered)

    def test_lv6_ordinary_residence_exempt_at_20(self):
        # 普通标准住宅，增值率恰 20% → 未超过 20% 含本数 → 免征（条例第八条第一项）
        r = tc.cmd_land_vat({"revenue": 1200000, "deductions": 1000000, "ordinary_residence": True})
        self.assertEqual(r["result"]["verdict"], "exempt_ordinary_residence_20pct")
        self.assertEqual(r["result"]["tax"], 0.0)

    def test_lv7_ordinary_above_20_still_taxed(self):
        # 普通标准住宅但增值率 25% > 20% → 照常计税：250000×30% = 75000
        r = tc.cmd_land_vat({"revenue": 1250000, "deductions": 1000000, "ordinary_residence": True})
        self.assertEqual(r["result"]["verdict"], "taxed")
        self.assertEqual(r["result"]["tax"], 75000.00)

    def test_lv8_no_increment_zero_tax(self):
        # 增值额 ≤ 0 → 不产生土地增值税
        r = tc.cmd_land_vat({"revenue": 900000, "deductions": 1000000})
        self.assertEqual(r["result"]["verdict"], "no_increment")
        self.assertEqual(r["result"]["tax"], 0.0)

    def test_lv9_invalid_inputs(self):
        self.assertFalse(tc.cmd_land_vat({"revenue": 1000000})["ok"])
        self.assertFalse(tc.cmd_land_vat({"revenue": 1000000, "deductions": 0})["ok"])


class TestCliSmoke(unittest.TestCase):
    def test_cli_pipe(self):
        import subprocess
        p = subprocess.run([sys.executable, str(Path(__file__).parent / "tax_calc.py"), "vat-output"],
                           input=json.dumps({"amount": 1130, "category": "goods"}),
                           capture_output=True, text=True)
        out = json.loads(p.stdout)
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["output_tax"], 130.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
