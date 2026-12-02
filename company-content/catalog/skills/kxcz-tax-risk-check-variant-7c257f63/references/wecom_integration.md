# 企业微信机器人集成说明

## 一、获取 Webhook URL

1. 在企业微信群聊中，点击右上角「...」
2. 选择「添加群机器人」
3. 点击「创建一个机器人」
4. 设置机器人名称和头像
5. 复制机器人 Webhook 地址（类似：`https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxx`）

**注意**：Webhook URL 只有创建者可见，请妥善保管，不要泄露到公开渠道。

---

## 二、消息格式

### 2.1 文本消息

```json
{
  "msgtype": "text",
  "text": {
    "content": "这是一条测试消息",
    "mentioned_list": ["wanglist", "zhangsan"],
    "mentioned_mobile_list": ["13800001111"]
  }
}
```

### 2.2 Markdown 消息

```json
{
  "msgtype": "markdown",
  "markdown": {
    "content": "## 风险报告\n\n> 综合评分：**75分**\n\n### 高风险项目\n\n1. 增值税税负率偏低\n2. 进项发票集中度过高\n\n[查看详情](https://example.com)"
  }
}
```

### 2.3 图文消息

```json
{
  "msgtype": "news",
  "news": {
    "articles": [
      {
        "title": "税务风险报告",
        "description": "综合评分：75分，较高风险",
        "url": "https://example.com/report",
        "picurl": "https://example.com/image.png"
      }
    ]
  }
}
```

### 2.4 文件消息

```json
{
  "msgtype": "file",
  "file": {
    "media_id": "xxxxx"
  }
}
```

> 文件需要先通过 `https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media?type=file&key=机器人key` 上传，获取 media_id 后再发送。

---

## 三、Python 发送示例

### 3.1 发送文本

```python
import requests

def send_text(webhook_url, content):
    data = {
        "msgtype": "text",
        "text": {"content": content}
    }
    requests.post(webhook_url, json=data)
```

### 3.2 发送 Markdown

```python
def send_markdown(webhook_url, content):
    data = {
        "msgtype": "markdown",
        "markdown": {"content": content}
    }
    requests.post(webhook_url, json=data)
```

### 3.3 发送文件

```python
import json

def upload_file(webhook_url, file_path):
    # 先上传文件
    url = webhook_url.replace("send", "upload_media") + "&type=file"
    with open(file_path, 'rb') as f:
        files = {'file': f}
        r = requests.post(url, files=files)
    media_id = r.json()['media_id']
    
    # 发送文件
    data = {"msgtype": "file", "file": {"media_id": media_id}}
    requests.post(webhook_url, json=data)
```

---

## 四、税务报告模板

### 4.1 精简摘要模板

```
## 📊 税务风险报告

**企业名称**：XXX公司  
**评估时间**：2024-XX-XX  
**综合评分**：XX分 【🟢低/🟡中/🟠较高/🔴高】

---

### 🔴 高风险项（需立即处理）

1. **增值税税负率偏低** - 当前X%，低于行业均值X%
2. **进项发票集中度过高** - X%来自单一供应商
3. ...

### 🟡 中等风险项

1. 业务招待费超标X万元
2. 关联交易定价待核实
3. ...

---

### 💡 整改建议

1. 补齐进项发票，降低税负异常
2. 完善费用报销凭证
3. 建议咨询专业税务顾问

---

> 本报告为自动化评估，仅供参考
```

### 4.2 报告推送时机

| 场景 | 推送内容 |
|------|----------|
| 定期巡检 | 月度/季度风险摘要 |
| 风险预警 | 异常指标即时通知 |
| 整改完成 | 整改进展报告 |
| 年度总结 | 年度税务健康报告 |

---

## 五、常见错误

1. **URL 过期** — 机器人删除重建
2. **频率限制** — 每分钟最多发送20条
3. **内容过长** — Markdown 建议控制在2000字内
4. **特殊字符** — `\` 需要转义

---

## 六、环境变量配置

```bash
# 推荐方式
export WECOM_WEBHOOK_URL="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxx"

# 或在脚本中指定
python3 script.py --wecom-webhook "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxx"
```
