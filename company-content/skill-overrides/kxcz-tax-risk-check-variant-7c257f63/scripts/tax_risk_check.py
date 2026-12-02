#!/usr/bin/env python3
"""
企业税务风险自查评估脚本
用法: python3 tax_risk_check.py --company "公司名" [--vat-rate 1.5] [--profit-rate 5] ...
"""

import argparse
import sys
from datetime import datetime

# 风险评估引擎
class TaxRiskChecker:
    def __init__(self, company_name):
        self.company_name = company_name
        self.risks = []
        self.total_score = 0
        
    def add_risk(self, name, score, description, suggestion, severity="中"):
        """添加风险点"""
        self.risks.append({
            "name": name,
            "score": score,
            "description": description,
            "suggestion": suggestion,
            "severity": severity
        })
        self.total_score += score
    
    def check_vat_rate(self, rate):
        """增值税税负率检查"""
        if rate is None:
            return
            
        if rate < 1.0:
            self.add_risk("增值税税负率严重偏低", 25, 
                         f"税负率仅{rate}%，明显低于正常水平",
                         "检查进项发票是否充足，是否存在迟开发票情况",
                         severity="高")
        elif rate < 2.0:
            self.add_risk("增值税税负率偏低", 15,
                         f"税负率{rate}%，低于一般水平",
                         "关注进项抵扣合理性，核实收入确认时点",
                         severity="中高")
    
    def check_input_growth(self, growth):
        """进项增长率检查"""
        if growth is None:
            return
            
        if growth > 50:
            self.add_risk("进项税额异常增长", 15,
                         f"进项同比增长{growth}%，增长异常",
                         "核实采购业务真实性，关注是否存在虚抵",
                         severity="中")
    
    def check_revenue_growth(self, growth):
        """收入增长率检查"""
        if growth is None:
            return
            
        if growth > 100:
            self.add_risk("收入大幅增长", 10,
                         f"收入同比增长{growth}%，增幅较大",
                         "核实业务真实性，确认是否正常增长",
                         severity="低")
    
    def check_red_invoice(self, ratio):
        """红字发票检查"""
        if ratio is None:
            return
            
        if ratio > 5:
            self.add_risk("红字发票占比过高", 15,
                         f"红字发票占比{ratio}%，超过正常水平",
                         "核查红字发票原因，是否存在虚构交易",
                         severity="中")
    
    def check_profit_rate(self, rate):
        """利润率检查"""
        if rate is None:
            return
            
        if rate < 0:
            self.add_risk("利润率为负", 20,
                         f"利润率{rate}%，经营亏损",
                         "分析亏损原因，核实成本费用合理性",
                         severity="高")
        elif rate < 2:
            self.add_risk("利润率偏低", 10,
                         f"利润率仅{rate}%，低于正常水平",
                         "检查成本列支是否合理，是否存在虚增成本",
                         severity="中")
    
    def check_entertainment(self, rate):
        """业务招待费检查"""
        if rate is None:
            return
            
        # 业务招待费扣除标准：发生额的60%，最高不超过收入的0.5%（一般）或0.8%（特殊）
        if rate > 0.8:
            self.add_risk("业务招待费超标", 15,
                         f"招待费占收入{rate}%，超过扣除标准",
                         "超标部分不得扣除，建议补税",
                         severity="中")
    
    def check_ad_rate(self, rate):
        """广告费检查"""
        if rate is None:
            return
            
        # 一般行业15%，特殊行业30%
        if rate > 20:
            self.add_risk("广告费可能超标", 10,
                         f"广告费占收入{rate}%，可能超过扣除限额",
                         "超标部分需结转以后年度扣除",
                         severity="低")
    
    def check_related_party(self, balance):
        """关联方往来款检查"""
        if balance is None:
            return
            
        if balance > 5000:
            self.add_risk("关联方往来款过大", 20,
                         f"关联方往来款{balance}万元，金额较大",
                         "核实关联交易定价是否公允，是否存在转移利润",
                         severity="高")
        elif balance > 2000:
            self.add_risk("关联方往来款偏高", 10,
                         f"关联方往来款{balance}万元",
                         "关注关联交易真实性",
                         severity="中")
    
    def check_staff_salary(self, avg_salary, staff_count, social_count):
        """员工薪资与社保检查"""
        if staff_count and social_count:
            diff = staff_count - social_count
            if diff > 5:
                self.add_risk("社保人数与员工数不符", 15,
                             f"员工{staff_count}人，社保仅{social_count}人，差异{diff}人",
                             "核实是否存在挂靠社保或现金工资",
                             severity="中")
        
        if avg_salary and avg_salary > 50000:
            self.add_risk("员工平均薪资偏高", 10,
                         f"平均月薪{avg_salary}元，显著高于当地平均",
                         "核实是否全员申报个税，是否存在阴阳工资",
                         severity="中")
    
    def check_labor_service(self, unpaid):
        """劳务报酬检查"""
        if unpaid and unpaid > 0:
            self.add_risk("存在未申报劳务报酬", 15,
                         f"未申报劳务报酬{unpaid}万元",
                         "核实是否为员工或外包劳务，应扣未扣个税",
                         severity="中")
    
    def get_risk_level(self):
        """获取风险等级"""
        if getattr(self, "input_coverage", 0) < 1:
            return "资料不足，暂不能形成综合评级", "资料不足"
        if self.total_score <= 30:
            return "🟢 低风险", "低"
        elif self.total_score <= 60:
            return "🟡 中等风险", "中"
        elif self.total_score <= 80:
            return "🟠 较高风险", "较高"
        else:
            return "🔴 高风险", "高"
    
    def generate_report(self):
        """生成报告"""
        level_text, level = self.get_risk_level()
        
        report = f"""# 📊 税务风险评估报告

**企业名称**：{self.company_name}  
**评估时间**：{datetime.now().strftime('%Y-%m-%d %H:%M')}  
**综合评分**：{self.total_score}分 【{level_text}】

---

## 一、风险评估结果

| 指标 | 风险等级 |
|------|----------|
| 综合评分 | {self.total_score}分 - {level} |

### 风险点汇总

| 序号 | 风险项 | 风险等级 | 风险分值 |
|------|--------|----------|----------|
"""
        
        # 按风险等级排序
        severity_order = {"高": 0, "中高": 1, "中": 2, "低": 3}
        sorted_risks = sorted(self.risks, key=lambda x: severity_order.get(x["severity"], 3))
        
        for i, risk in enumerate(sorted_risks, 1):
            severity_emoji = "🔴" if risk["severity"] == "高" else ("🟠" if risk["severity"] in ["中高", "较高"] else ("🟡" if risk["severity"] == "中" else "🟢"))
            report += f"| {i} | {risk['name']} | {severity_emoji}{risk['severity']} | {risk['score']} |\n"
        
        if not self.risks:
            report += "| - | 未发现明显风险点 | - | - |\n"
        
        report += """
---

## 二、风险详情

"""
        
        for i, risk in enumerate(sorted_risks, 1):
            report += f"""### {i}. {risk['name']}（{risk['severity']}）

- **问题描述**：{risk['description']}
- **整改建议**：{risk['suggestion']}

"""
        
        report += f"""---

## 三、整体建议

"""
        
        if level == "资料不足":
            report += "资料不足：仅列已提供指标的核查线索与内部分值，未提供的项目不按零风险处理。请补齐资料后再形成综合评级。\n"
        elif level == "高":
            report += """⚠️ **建议立即采取行动**：

1. 聘请专业税务顾问进行全面诊断
2. 评估是否存在补税风险和处罚可能
3. 尽快整理相关凭证，准备情况说明
4. 必要时主动向税务机关说明情况

"""
        elif level == "较高":
            report += """⚡ **建议尽快处理**：

1. 对高风险项目进行自查
2. 补齐缺失凭证，完善税务管理
3. 咨询专业意见，评估整改方案

"""
        elif level == "中":
            report += """💡 **建议关注改进**：

1. 定期监控风险指标变化
2. 完善内部税务管理流程
3. 保留完整业务凭证备查

"""
        else:
            report += """✅ **状况良好**：

1. 继续保持合规申报
2. 定期进行风险自查
3. 关注税收政策变化

"""
        
        report += f"""> **声明**：本报告为自动化初步评估，不构成专业税务意见。如有高风险情形，建议咨询持证税务师或专业机构。

---
*报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*
"""
        
        return report


def main():
    parser = argparse.ArgumentParser(description='企业税务风险自查工具')
    parser.add_argument('--company', '-c', required=True, help='企业名称')
    parser.add_argument('--vat-rate', type=float, help='增值税税负率(%%)')
    parser.add_argument('--input-growth', type=float, help='进项增长率(%%)')
    parser.add_argument('--revenue-growth', type=float, help='收入增长率(%%)')
    parser.add_argument('--red-invoice-ratio', type=float, help='红字发票占比(%%)')
    parser.add_argument('--profit-rate', type=float, help='利润率(%%)')
    parser.add_argument('--entertainment-rate', type=float, help='业务招待费占比(%%)')
    parser.add_argument('--ad-rate', type=float, help='广告费占比(%%)')
    parser.add_argument('--related-party-balance', type=float, help='关联方往来款(万元)')
    parser.add_argument('--avg-salary', type=float, help='员工平均月薪(元)')
    parser.add_argument('--staff-count', type=int, help='员工人数')
    parser.add_argument('--social-insurance-count', type=int, help='社保缴纳人数')
    parser.add_argument('--labor-service-unpaid', type=float, help='未申报劳务报酬(万元)')
    parser.add_argument('--output', '-o', help='输出文件路径')
    parser.add_argument('--wecom-webhook', help='企业微信机器人Webhook URL')
    
    args = parser.parse_args()
    
    # 创建检查器
    checker = TaxRiskChecker(args.company)
    required = ("vat_rate", "input_growth", "revenue_growth", "red_invoice_ratio", "profit_rate", "entertainment_rate", "ad_rate", "related_party_balance", "avg_salary", "staff_count", "social_insurance_count", "labor_service_unpaid")
    checker.input_coverage = sum(getattr(args, name) is not None for name in required) / len(required)
    
    # 执行各项检查
    checker.check_vat_rate(args.vat_rate)
    checker.check_input_growth(args.input_growth)
    checker.check_revenue_growth(args.revenue_growth)
    checker.check_red_invoice(args.red_invoice_ratio)
    checker.check_profit_rate(args.profit_rate)
    checker.check_entertainment(args.entertainment_rate)
    checker.check_ad_rate(args.ad_rate)
    checker.check_related_party(args.related_party_balance)
    checker.check_staff_salary(args.avg_salary, args.staff_count, args.social_insurance_count)
    checker.check_labor_service(args.labor_service_unpaid)
    
    # 生成报告
    report = checker.generate_report()
    
    # 输出报告
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(report)
        print(f"报告已保存至: {args.output}")
    else:
        print(report)
    
    # 发送企微通知（如配置）
    if args.wecom_webhook:
        try:
            import requests
            level_text, _ = checker.get_risk_level()
            summary = f"## 税务风险报告\n\n**{args.company}**\n综合评分：{checker.total_score}分 {level_text}\n\n高风险项：{len([r for r in checker.risks if r['severity']=='高'])}项"
            
            data = {
                "msgtype": "markdown",
                "markdown": {"content": summary}
            }
            r = requests.post(args.wecom_webhook, json=data, timeout=10)
            if r.json().get('errcode') == 0:
                print("\n✅ 已发送企业微信通知")
            else:
                print(f"\n⚠️ 企微通知发送失败: {r.text}")
        except ImportError:
            print("\n⚠️ 需安装 requests 库才能发送企微通知: pip install requests")
        except Exception as e:
            print(f"\n⚠️ 企微通知发送失败: {e}")
    
    return 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
