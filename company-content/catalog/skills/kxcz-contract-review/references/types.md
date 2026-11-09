# 类型路由（types）— 检索轴：合同类型 → 卡组组合 + 专属审查侧重

> **定位**：pipeline 的 `type_guess` 是关键词提示，本表负责「确认类型 → 组合卡组 → 专属要点」三连。卡片自包含（触发/风险/判定/法条原文/修改/谈判六字段），本表第三列给类型专属的审查侧重提示——是提示词不是外部依赖。

## 卡组组合速查

| 合同类型 | 必查卡组 | 类型专属审查侧重 |
|---|---|---|
| 买卖 | breach+payment+dispute+formal | 所有权转移时点/风险负担/检验期三段 |
| 服务/咨询 | payment+breach+ip+governance | 服务标准量化/验收/单方解除限制 |
| 软件开发/技术服务 | ip+payment+breach | 成果归属/验收标准/瀑布条款 |
| 租赁 | breach+dispute+formal+compliance | 买卖不破租赁/优先承租/装修残值 |
| 借款/融资 | payment+breach+compliance | LPR四倍/砍头息/转贷无效·致命9-11 |
| 股权转让 | capital+exit+compliance+payment | 88条受让承接/443条出质/优先购买程序 |
| NDA/保密 | ip+breach+dispute | 定义/例外情形/期限/违约赔偿四维计算 |
| 投融资/对赌 | capital+exit+payment+governance | 九民纪要对赌/SAFE/回购程序 |
| IP 许可 | ip+payment+compliance | 许可类型/地域/分许可/费用模式 |
| 特许经营/加盟 | compliance+ip+exit+payment | 两店一年/冷静期/备案·致命15-16 |
| 政府采购 | compliance+payment+dispute | 法定程序/履约保证金/变更限制 |
| 劳务派遣/劳动 | compliance+breach+ip | 派遣三性/试用期/竞业对价 |
| 商业地产 | payment+compliance+exit | 租户救济/装修/消防 |
| 品牌合作 | ip+exit+compliance | 品牌授权边界/退出过渡——EXT-007 主源 |
| 直播/MCN/KOL | ip+payment+compliance | 三重身份/广告法/分成结构 |
| AI 服务/数据 | ip+compliance+payment | 训练数据/生成物归属/DPA |
| IP 孵化 | ip+payment+exit | 全产业链分成/改编权 |
| 建设工程 | compliance+payment+breach | 转包分包禁止/工期/质保金·专属管辖DSP-004 |
| 保证担保 | breach+compliance | 保证期间/方式/机关法人无效·致命10/14 |
| 融资租赁/保理 | payment+compliance+breach | 租赁物登记/应收账款确权 |
| 中介居间 | payment+breach+dispute | 跳单/促成标准/报酬条件 |
| 股东协议 | capital+governance+exit+compliance | 公司法底盘·与合伙38划界 |
| 合伙/合作运营 | capital+governance+payment+exit+compliance | GP/LP二分/退伙结算/竞业法定 |
| 股权代持 | capital+exit+compliance | 显名程序/名义股东风险 |
| 医疗机构合作 | compliance+capital+exit+ip | 穿透三要件/牌照三链/广告四禁——CMP-001~005 主源 |
| 仓储/运输 | breach+payment+dispute | 赔偿限额/免责事由/留置 |
| 涉税纵深 | compliance+payment | 合同涉税审核-wuwen/（条款→税种映射/跨境/关联/发票） |

## 复合/无名合同定性：分解-判定-映射-调和四阶模型（对应卡组）

口腔门诊运营协议这类「合伙+股权+品牌+行业监管」混合形态按此定基调：

1. **分解**：拆给付结构——每项给付标注候选类型（≥2 组无法互相吸收的主给付=复合合同）
2. **判定主给付**：五要素辨析——①合同目的②标的特定性③人身属性④过程控制力⑤价款性质；主给付=不履行则合同目的落空的义务；名称不是定性依据（最高法民申7796号）
3. **映射**：逐条款适用其组成类型规则——跨类型条款按「该条款服务于哪个给付」分配
4. **调和**：冲突时——特别法优先（建工>承揽）；强制性规则不可约定排除（承揽787任意解除权）；「验收合格即视为全部合格」概括条款禁止；某一组成违法时的效力预判——部分无效为原则（民法典156条），但给付彼此依附不可分离时**整体无效**（佛山中院：租赁+资质出借依附不可分→整体无效）

**名实不符分流**（穿透识别法）：名称与内容不一致→合同解释问题（不拘泥名称）；主张的法律关系与实际权利义务不一致→通谋虚伪（民法典146条）无效。固定收益+不登记+不行权=名为合伙实为借贷。

## 审查取舍与客户沟通（对应卡组·对应卡组）

- 意见分级呈现三档（🔴必须改/🟡原则改/🟢可让步）+ 每条可让步项附七分法理由
- 客户沟通：先结论后依据；风险表述绑定商业后果（钱/时间/资格）而非法条堆砌；决策交还用户（按意见改/带残余风险签/不签）

## pipeline type_guess 与本表的对接

`type_guess` 关键词命中可能偏（如运营协议误中「股权转让」）——以四阶模型确认主给付后再定卡组组合；混合类型直接叠加 2-4 个卡组并行加载。